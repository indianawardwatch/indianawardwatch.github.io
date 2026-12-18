"""Download CMS's Inpatient Psychiatric Facility Quality Measure Data - by Facility (IPFQR program)
and keep the Indiana facilities: freestanding psychiatric hospitals and psychiatric units in general hospitals.

Usage:
  python3 fetch_cms_ipf.py [DATASET_DIR]                    # download the current release (skipped if already downloaded; --force)
  python3 fetch_cms_ipf.py [DATASET_DIR] --from-csv FILE    # use a CSV already downloaded from CMS (no network)
  python3 fetch_cms_ipf.py [DATASET_DIR] --from-json FILE   # use records saved from CMS's API in a browser (no network)
  python3 fetch_cms_ipf.py --selftest                       # offline test

This is the same data CMS shows for psychiatric facilities on Medicare Care Compare (medicare.gov), which is
built from CMS's Provider Data Catalog: restraint and seclusion hours (HBIPS-2, HBIPS-3), substance use and
tobacco screening, follow-up after hospitalization, readmissions, and the other IPFQR measures.

A psychiatric unit is listed under its parent hospital's CMS number (CCN), e.g. 150024 Eskenazi Health.
Freestanding psychiatric hospitals have CCNs 154xxx; critical access hospitals 1513xx.

Writes DATASET_DIR/16_CMS_psychiatric_quality_measures/:
  IN_inpatient_psychiatric_facilities_CMS_quality_measures_<CMS release date>.csv
      every Indiana row, all of CMS's columns, plus facility_type
  DATASET_DIR/_raw_data/cms_ipf/<CMS release date>_IPFQR_QualityMeasures_Facility.csv.gz
      the national file exactly as downloaded (kept off the website)
CMS replaces this file with each release (several times a year); re-run to add a new release.
Only the Python standard library is used.
"""
import csv, glob, gzip, io, json, os, re, sys, urllib.request

DATASET = "q9vs-r7wp"
META = f"https://data.cms.gov/provider-data/api/1/metastore/schemas/dataset/items/{DATASET}"
OUT_DIR = "16_CMS_psychiatric_quality_measures"


def norm(h):
    return re.sub(r"[^a-z0-9]+", "", h.lower())

def facility_type(ccn):
    ccn = str(ccn).strip()
    if ccn[2:3] == "4": return "psychiatric hospital"
    if ccn[2:4] == "13": return "psychiatric unit in a critical access hospital"
    return "psychiatric unit in a general hospital"

def indiana_rows(text):
    """(header, Indiana rows) from CMS's CSV, whatever its exact column names."""
    rd = csv.reader(io.StringIO(text))
    header = next(rd)
    n = [norm(h) for h in header]
    st = n.index("state")
    idc = next(i for i, h in enumerate(n) if h in ("facilityid", "providernumber", "ccn", "cmscertificationnumberccn"))
    rows = [r for r in rd if len(r) == len(header) and r[st].strip().upper() == "IN"]
    return header + ["facility_type"], sorted((r + [facility_type(r[idc])] for r in rows), key=lambda r: r[idc])

def from_api_records(records):
    """Browser-saved API records (snake_case keys) -> the same CSV text."""
    keys = list(records[0].keys())
    b = io.StringIO(); w = csv.writer(b, lineterminator="\n"); w.writerow(keys)
    for r in records: w.writerow([r.get(k, "") for k in keys])
    return b.getvalue()

def write(header, rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(header); w.writerows(rows)

def selftest():
    text = ("Facility ID,Facility Name,City/Town,State,County/Parish,HBIPS-2 Overall Rate Per 1000\n"
            "150024,ESKENAZI HEALTH,INDIANAPOLIS,IN,MARION,9.09\n"
            "154059,SYCAMORE SPRINGS,LAFAYETTE,IN,TIPPECANOE,0.02\n"
            "151325,ASCENSION ST VINCENT WARRICK,BOONVILLE,IN,WARRICK,0.65\n"
            "140001,SOMEWHERE,CHICAGO,IL,COOK,1.00\n")
    h, rows = indiana_rows(text)
    assert len(rows) == 3 and h[-1] == "facility_type"
    t = {r[0]: r[-1] for r in rows}
    assert t["154059"] == "psychiatric hospital" and t["150024"] == "psychiatric unit in a general hospital"
    assert t["151325"] == "psychiatric unit in a critical access hospital"
    h2, rows2 = indiana_rows(from_api_records([{"facility_id": "154059", "facility_name": "SYCAMORE SPRINGS", "state": "IN"},
                                               {"facility_id": "140001", "facility_name": "X", "state": "IL"}]))
    assert len(rows2) == 1 and rows2[0][-1] == "psychiatric hospital"
    print("selftest passed")


if __name__ == "__main__":
    if "--selftest" in sys.argv: selftest(); sys.exit(0)
    here = os.path.dirname(os.path.abspath(__file__))
    opt = lambda k: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else None
    src_csv, src_json = opt("--from-csv"), opt("--from-json")
    args = [a for a in sys.argv[1:] if not a.startswith("--") and a not in (src_csv, src_json)]
    data = os.path.abspath(os.path.expanduser(args[0] if args else open(os.path.join(here, "dataset_path.txt")).read().strip()))
    out = os.path.join(data, OUT_DIR); os.makedirs(out, exist_ok=True)
    if src_json:
        B = json.load(open(src_json))
        text, release = from_api_records(B["ipfqr"]["records"]), B["ipfqr"].get("modified", "unknown")
    elif src_csv:
        text = (gzip.open(src_csv, "rt", encoding="utf-8-sig") if src_csv.endswith(".gz") else open(src_csv, encoding="utf-8-sig")).read()
        m = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(src_csv)); release = m.group(1) if m else "unknown"
    else:
        raw = os.path.join(data, "_raw_data", "cms_ipf"); os.makedirs(raw, exist_ok=True)
        print("asking CMS for the current release...", flush=True)
        try:
            meta = json.load(urllib.request.urlopen(META, timeout=30))
            url, release = meta["distribution"][0]["downloadURL"], meta.get("modified", "unknown")
        except Exception as e:   # CMS unreachable or slow: fall back to the newest release already downloaded
            have = sorted(glob.glob(os.path.join(raw, "*_IPFQR_QualityMeasures_Facility.csv.gz")))
            if not have: raise
            url, release = None, os.path.basename(have[-1])[:10]
            print(f"could not reach CMS ({e}); using the newest saved release, {release}")
        rp = os.path.join(raw, f"{release}_IPFQR_QualityMeasures_Facility.csv.gz")
        if os.path.exists(rp) and ("--force" not in sys.argv or url is None):
            print(f"release {release} already downloaded; using {rp} (--force to download again)")
            raw_bytes = gzip.open(rp, "rb").read()
        else:
            raw_bytes = urllib.request.urlopen(url, timeout=300).read()
            with gzip.open(rp, "wb") as f: f.write(raw_bytes)
            print(f"downloaded {url}")
        text = raw_bytes.decode("utf-8-sig")
    header, rows = indiana_rows(text)
    path = os.path.join(out, f"IN_inpatient_psychiatric_facilities_CMS_quality_measures_{release}.csv")
    write(header, rows, path)
    # one file per facility in facilities.json, kept for every release (a growing history)
    fac = {f["ccn"]: f["name"] for f in json.load(open(os.path.join(here, "facilities.json")))["facilities"] if f.get("ccn")}
    idc = next(i for i, h in enumerate(header) if norm(h) in ("facilityid", "providernumber", "ccn", "cmscertificationnumberccn"))
    by = os.path.join(out, "by_hospital"); os.makedirs(by, exist_ok=True); n = 0
    for r in rows:
        c = r[idc].strip()
        if c in fac:
            nm = re.sub(r"[^A-Za-z0-9]+", "_", re.sub(r"\s*\(.*?\)", "", fac[c])).strip("_")
            write(header, [r], os.path.join(by, f"CCN{c}_{nm}_CMS_Care_Compare_psychiatric_measures_{release}.csv")); n += 1
    print(f"  {n} per-facility files in {by}")
    kinds = {}
    for r in rows: kinds[r[-1]] = kinds.get(r[-1], 0) + 1
    print(f"wrote {len(rows)} Indiana facilities ({', '.join(f'{v} {k}' for k, v in sorted(kinds.items()))}) to {path}")
