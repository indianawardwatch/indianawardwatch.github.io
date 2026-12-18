"""Download Medicare certification dates for the psychiatric hospitals in facilities.json from the
CMS Provider of Services (POS) file, Hospital & Non-Hospital Facilities.

Usage:
  python3 fetch_cms_pos.py [DATASET_DIR]                      # fetch from data.cms.gov and write the CSV
  python3 fetch_cms_pos.py [DATASET_DIR] --from-json FILE     # build the CSV from a saved API response instead
  python3 fetch_cms_pos.py --selftest                         # offline test against tests/fixtures

Writes DATASET_DIR/11_Ownership_records/:
  IN_psychiatric_hospitals_Medicare_participation_dates_CMS_POS_<release>.csv
      the hospitals in facilities.json
  IN_general_hospital_psychiatric_units_CMS_POS_<release>.csv
      every Indiana general hospital that has or had a Medicare-certified psychiatric unit: unit beds,
      unit effective (certification) date, unit termination code and date, county
  DATASET_DIR/_raw_data/cms_pos/<release>_IN_hospitals.json.gz
      the API response exactly as received (kept off the website)
"Original_Medicare_participation_date" is the closest public stand-in for an opening date: the date the
hospital was first certified for Medicare (a hospital may admit patients shortly before that).
Hospitals certified after the POS release (for example Mission Behavioral Health, CCN 154072) are absent;
update POS_DATASET to a newer release from https://data.cms.gov when one is published.
Only the Python standard library is used.
"""
import re, csv, gzip, json, os, sys, urllib.request

POS_DATASET = "0208c2b3-d3c4-4009-a085-e91575e46ced"   # POS Hospital & Non-Hospital Facilities, 2023-12-31 release
POS_RELEASE = "2023-12"
API = f"https://data.cms.gov/data-api/v1/dataset/{POS_DATASET}/data?filter[STATE_CD]=IN&filter[PRVDR_CTGRY_CD]=01&size=5000"
FIELDS = [("CCN", "PRVDR_NUM"), ("Facility_name_in_POS", "FAC_NAME"), ("City", "CITY_NAME"),
          ("Original_Medicare_participation_date", "ORGNL_PRTCPTN_DT"), ("Last_certification_date", "CRTFCTN_DT"),
          ("Change_of_ownership_date", "CHOW_DT"), ("Termination_code", "PGM_TRMNTN_CD"),
          ("Termination_or_expiration_date", "TRMNTN_EXPRTN_DT"), ("Beds", "BED_CNT")]

UNIT_FIELDS = [("CCN", "PRVDR_NUM"), ("Hospital_name_in_POS", "FAC_NAME"), ("City", "CITY_NAME"), ("County", "FIPS_CNTY_CD"),
               ("Psych_unit_beds", "PSYCH_UNIT_BED_CNT"), ("Psych_unit_effective_date", "PSYCH_UNIT_EFCTV_DT"),
               ("Psych_unit_termination_code", "PSYCH_UNIT_TRMNTN_CD"), ("Psych_unit_termination_date", "PSYCH_UNIT_TRMNTN_DT"),
               ("Hospital_termination_code", "PGM_TRMNTN_CD"), ("Hospital_termination_date", "TRMNTN_EXPRTN_DT")]

def county_name(fips3):
    from fetch_cdc_wonder import COUNTIES
    return COUNTIES.get("18" + str(fips3).zfill(3), "")

def build_units(records):
    """General hospitals (not psychiatric hospitals, CCN 154xxx) with a psychiatric unit now or in the past."""
    rows = []
    for r in records:
        ccn = r.get("PRVDR_NUM", "")
        if r.get("PRVDR_CTGRY_CD") != "01" or ccn[2:3] == "4": continue
        if r.get("PSYCH_UNIT_SW") != "Y" and not (r.get("PSYCH_UNIT_EFCTV_DT") or "").strip(): continue
        rows.append([county_name(r.get(src, "")) if src == "FIPS_CNTY_CD" else
                     ymd(r.get(src, "")) if src.endswith("_DT") else (r.get(src) or "").strip() for _, src in UNIT_FIELDS])
    return sorted(rows)

def ymd(s): return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 and s.isdigit() else (s or "")

def build(records, ccns):
    rows = []
    for r in records:
        if r.get("PRVDR_NUM") in ccns:
            rows.append([ymd(r.get(src, "")) if "DT" in src else (r.get(src) or "") for _, src in FIELDS])
    return sorted(rows)

def write(rows, path, fields=FIELDS):
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow([k for k, _ in fields]); w.writerows(rows)

def records_from(src):
    """A saved API response: a list of records, or a browser bundle {"pos": {"records": [...]}}."""
    d = json.load(gzip.open(src, "rt") if src.endswith(".gz") else open(src))
    return d["pos"]["records"] if isinstance(d, dict) else d

def wanted_ccns(here):
    """Hospitals for the participation-date file: everything in facilities.json except general hospitals listed
    for their psychiatric unit (their units' dates are in the unit file; a general hospital's own Medicare date
    is not a psychiatric opening)."""
    fac = json.load(open(os.path.join(here, "facilities.json")))["facilities"]
    return {c for f in fac for c in (f.get("ccn"), f.get("former_ccn"))          # former numbers keep their history (dates)
            if c and not (c[:3] != "154" and f.get("psych_unit"))}

def selftest(here):
    fx = os.path.join(here, "tests", "fixtures", "cms_pos_IN_hospitals.json")
    rows = build(json.load(open(fx)), wanted_ccns(here))
    d = {r[0]: r for r in rows}
    assert d["154059"][3] == "2012-06-12", d.get("154059")      # Sycamore Springs
    assert d["154065"][3] == "2018-10-23", d.get("154065")      # NeuroBehavioral Hospital, Crown Point
    assert d["154005"][5] == "2010-01-15", d.get("154005")      # River Bend change of ownership
    fx2 = os.path.join(here, "tests", "fixtures", "cms_pos_IN_psych_units.json")
    if os.path.exists(fx2):
        u = {r[0]: r for r in build_units(json.load(open(fx2)))}
        assert u["150002"][5] == "2012-01-01" and u["150002"][3] == "Lake", u.get("150002")     # Methodist Hospitals, Gary
        assert u["150058"][7] == "2020-04-26" and u["150058"][3] == "St. Joseph", u.get("150058")  # Memorial South Bend, closed
        assert "154059" not in u
        print(f"units: ok ({len(u)} general hospitals with a psychiatric unit, now or before)")
    print(f"selftest passed ({len(rows)} hospitals)")

if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    if "--selftest" in sys.argv: selftest(here); sys.exit(0)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = sys.argv[sys.argv.index("--from-json") + 1] if "--from-json" in sys.argv else None
    if src: args = [a for a in args if a != src]
    data = os.path.abspath(os.path.expanduser(args[0] if args else open(os.path.join(here, "dataset_path.txt")).read().strip()))
    out = os.path.join(data, "11_Ownership_records")
    rawf = os.path.join(data, "_raw_data", "cms_pos", f"{POS_RELEASE}_IN_hospitals.json.gz")
    if src: records = records_from(src)
    elif os.path.exists(rawf) and "--force" not in sys.argv:
        print(f"POS release {POS_RELEASE} already downloaded; using {rawf} (--force to download again)")
        records = records_from(rawf)
    else:
        records, off = [], 0
        while True:   # the API returns at most 5000 records per call
            page = json.load(urllib.request.urlopen(urllib.request.Request(API + f"&offset={off}"), timeout=120))
            records += page; off += 5000
            if len(page) < 5000: break
        raw = os.path.join(data, "_raw_data", "cms_pos"); os.makedirs(raw, exist_ok=True)
        with gzip.open(os.path.join(raw, f"{POS_RELEASE}_IN_hospitals.json.gz"), "wt") as f: json.dump(records, f)
    rows = build(records, wanted_ccns(here))
    p1 = os.path.join(out, f"IN_psychiatric_hospitals_Medicare_participation_dates_CMS_POS_{POS_RELEASE}.csv")
    write(rows, p1); print(f"wrote {len(rows)} hospitals to {p1}")
    units = build_units(records)
    p2 = os.path.join(out, f"IN_general_hospital_psychiatric_units_CMS_POS_{POS_RELEASE}.csv")
    write(units, p2, UNIT_FIELDS); print(f"wrote {len(units)} general-hospital psychiatric units to {p2}")
