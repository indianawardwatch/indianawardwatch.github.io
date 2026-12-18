"""Add general hospitals with a psychiatric unit to facilities.json, and fill in their profiles from public data.

Usage:
  python3 make_profiles.py [DATASET_DIR] --add-open-units     # add every Indiana general hospital whose psychiatric unit
                                                              # reports to CMS's psychiatric quality program (Care Compare)
  python3 make_profiles.py [DATASET_DIR] --add CCN [CCN ...]  # add these hospitals (general hospitals with a psychiatric
                                                              # unit, or psychiatric hospitals: CCN 154xxx)
  python3 make_profiles.py [DATASET_DIR]                      # refill data fields of units already in facilities.json
  python3 make_profiles.py --selftest

Data used (all in the dataset; run the fetch scripts first):
  _raw_data/cms_pos/*_IN_hospitals.json.gz                             CMS Provider of Services: address, unit beds/date
  11_Ownership_records/IN_general_hospital_psychiatric_units_CMS_POS_*.csv
  11_Ownership_records/IDOH_licensed_hospitals_list_*.csv              IDOH facility ID, map coordinates, county
  11_Ownership_records/CMS_Hospital_All_Owners_*.csv                     owner (newest file; fetch_cms_owners.py)
  _raw_data/cms_cost_reports/CMS_Hospital_Provider_Cost_Report_2011-2024/  latest cost report (whole hospital)
  16_CMS_psychiatric_quality_measures/IN_inpatient_psychiatric_facilities_CMS_quality_measures_*.csv
Fields this script fills: name (if new), city, address, lat, lon, coords_note, county, type, ccn, beds (psychiatric unit),
psych_unit, cms_cost_report, owner, ownership_category, idoh_facid, sources; police and clerk contacts are copied from
another facility in the same county when there is one. Hand edits to name, owner, ownership_category, local_police and
clerk are kept: those fields are only filled when empty. To keep any other field as you set it, list it in the facility's
"locked" list, or record a "corrections" entry (date, field, value, source), which sets and locks it (see held_fields).
"""
import csv, glob, gzip, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
FED = {"folder": "4_federal_CMS_records", "category": "4. Federal (CMS) records"}
STATE_REC = {"folder": "5_state_IDOH_records", "category": "5. State (IDOH) records"}
STATS = {"folder": "1_stats", "category": "1. Stats", "strip_numbers": True}
# Display names CMS spells differently from the public name.
NAMES = {"154008": "NeuroDiagnostic Institute and Advanced Treatment Center (Indianapolis)",
         "154035": "4C Health (Logansport)", "154021": "Grant-Blackford Mental Health (Marion)",
         "154018": "Richmond State Hospital", "154019": "Madison State Hospital", "154056": "Evansville State Hospital"}
# Community mental health centers with an inpatient unit (CMS numbers them like psychiatric hospitals).
CMHC = {"154021", "154035"}
# Psychiatric units that are not on the main campus (IDOH license site lists; hospital websites).
OFFSITE = {"150058": {"name": "Memorial Epworth Center (Memorial Hospital of South Bend)", "address": "420 N Niles Ave, South Bend, IN 46617"},
           "150015": {"name": "Franciscan Health Michigan City Behavioral Health Unit", "address": "301 W Homer St, Michigan City, IN 46360"}}
STATE_OWNER = "Indiana Family and Social Services Administration (Division of Mental Health and Addiction)"
CONTROL = {"1": "Nonprofit", "2": "Nonprofit", "3": "For-profit (individual)", "4": "For-profit (corporation)",
           "5": "For-profit (partnership)", "6": "For-profit (other)", "7": "Government (federal)", "8": "Government (city-county)",
           "9": "Government (county)", "10": "Government (state)", "11": "Government (hospital district)",
           "12": "Government (city)", "13": "Government (other)"}
SMALL = {"of", "and", "the", "at", "in"}


def title(s):
    words = re.sub(r"\s+", " ", s.strip()).lower().split(" ")
    out = []
    for i, w in enumerate(words):
        if w in ("iu", "ii", "llc", "inc"): out.append(w.upper() if w in ("iu", "ii") else w.capitalize())
        elif w == "st": out.append("St.")
        elif i and w in SMALL: out.append(w)
        else: out.append("-".join(p.capitalize() for p in w.split("-")))
    return " ".join(out)

def slug(s): return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
def camel(fid): return "".join(w.capitalize() for w in re.split(r"[^a-z0-9]+", fid) if w)
def canon(s): return re.sub(r"[^a-z]", "", re.sub(r"\s+County$", "", str(s)).lower())
def newest(pattern):
    f = sorted(glob.glob(pattern)); return f[-1] if f else None
def ymd(s): return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s and len(s) == 8 else (s or "")

def load(data):
    o = os.path.join(data, "11_Ownership_records")
    pos = {}
    p = newest(os.path.join(data, "_raw_data", "cms_pos", "*_IN_hospitals.json.gz"))
    if p: pos = {r["PRVDR_NUM"]: r for r in json.load(gzip.open(p, "rt"))}
    units = {r["CCN"]: r for r in csv.DictReader(open(newest(os.path.join(o, "IN_general_hospital_psychiatric_units_CMS_POS_*.csv"))))}
    idoh = list(csv.DictReader(open(newest(os.path.join(o, "IDOH_licensed_hospitals_list_*.csv")), encoding="utf-8-sig")))
    owners = []
    for f in sorted(glob.glob(os.path.join(o, "CMS_Hospital_All_Owners_*.csv")), key=lambda f: f[-14:]):
        owners += list(csv.DictReader(open(f, encoding="utf-8")))   # newest retrieval last, so it wins below
    q = newest(os.path.join(data, "16_CMS_psychiatric_quality_measures", "IN_inpatient_psychiatric_facilities_CMS_quality_measures_*.csv"))
    ipf = list(csv.DictReader(open(q, encoding="utf-8"))) if q else []
    sr = {}
    srf = newest(os.path.join(o, "IDOH_hospital_service_reports_psychiatric_lines_*.csv"))
    if srf:
        for r in csv.DictReader(open(srf, encoding="utf-8")):
            if r.get("ccn_checked") == "yes": sr.setdefault(r["ccn"], []).append(r)
    return pos, units, idoh, owners, ipf, sr

def link_standard_sources(fac, data):
    """Every facility with a CMS number (hand-built profiles too) links its per-hospital Care Compare and IDOH
    service-report files when they exist, unless the profile already links that folder."""
    std = [(dict(FED, path="16_CMS_psychiatric_quality_measures/by_hospital"), None),
           (dict(STATE_REC, path="11_Ownership_records/IDOH_hospital_service_reports_by_hospital"),
            [["IDOH_Hospital_Service_Reports_psychiatric_lines", "Psychiatric beds, discharges and patient days reported to IDOH, by year"]])]
    arch = os.path.join(data, "05_Reports", "IDOH_Hospital_Consumer_Reports", "IDOH_consumer_reports_as_published")
    if os.path.isdir(arch):
        afiles = os.listdir(arch)
        for f in fac:
            fid = str(f.get("idoh_facid") or "").zfill(6)
            mine = [fn for fn in afiles if fn.startswith(f"IDOH_{fid}_")] if f.get("idoh_facid") else []
            if not mine: continue
            rel = "05_Reports/IDOH_Hospital_Consumer_Reports/IDOH_consumer_reports_as_published"
            covered = any(rel.startswith(x.get("path", "\0")) and (not x.get("match") or
                          any(m.lower() in mine[0].lower() for m in ([x["match"]] if isinstance(x["match"], str) else x["match"])))
                          for x in f.get("sources", []))
            if not covered:
                f.setdefault("sources", []).append(dict(STATE_REC, path=rel, match=f"IDOH_{fid}_"))
    for f in fac:
        c = f.get("ccn")
        if not c: continue
        for src, titles in std:
            d = os.path.join(data, src["path"])
            if not os.path.isdir(d) or not any(fn.startswith(f"CCN{c}_") for fn in os.listdir(d)): continue
            if any(x.get("path") == src["path"] and x.get("match") == f"CCN{c}_" for x in f.get("sources", [])): continue
            new = dict(src, match=f"CCN{c}_")
            if titles: new["titles"] = titles
            f.setdefault("sources", []).append(new)

def apply_accreditation(fac, data):
    """Accreditation and deemed status from IDOH consumer reports (fetch_idoh_consumer_reports.py), for every
    facility with an IDOH license number. Accredited and deemed are recorded separately."""
    p = os.path.join(data, "11_Ownership_records", "IDOH_hospital_accreditation_and_deemed_status.csv")
    if not os.path.exists(p): return
    by = {}
    for r in csv.DictReader(open(p, encoding="utf-8")):
        by.setdefault(r["idoh_facid"].zfill(6), []).append(r)
    for f in fac:
        rs = by.get(str(f.get("idoh_facid") or "").zfill(6))
        if not rs: continue
        acc = [{"organization": r["accrediting_organization"], "effective": r["accreditation_effective"],
                "expires": r["accreditation_expires"], "deemed": r["deemed"]} for r in rs if r["accrediting_organization"]]
        f["accreditation"] = {"accreditors": acc, "deemed": any(a["deemed"] == "Yes" for a in acc),
                              "source": f"IDOH hospital consumer report (posted {rs[0]['idoh_page_posted']})", "url": rs[0]["source_url"]}
        codes = [r["accreditor_code"] for r in rs if r["accreditor_code"]]
        if codes: f["accreditors"] = sorted(set(f.get("accreditors") or []) | set(codes))

def apply_license(fac, data, today=None):
    """IDOH license status (fetch_idoh_consumer_reports.py -> IDOH_hospital_license_status.csv).
    Freestanding psychiatric hospitals are licensed by DMHA, not IDOH: "N/A (licensed by DMHA)"."""
    import datetime
    p = os.path.join(data, "11_Ownership_records", "IDOH_hospital_license_status.csv")
    by = {r["idoh_facid"].zfill(6): r for r in csv.DictReader(open(p, encoding="utf-8"))} if os.path.exists(p) else {}
    today = today or datetime.date.today()
    for f in fac:
        if f.get("closed"): f.pop("idoh_license_status", None); continue
        r = by.get(str(f.get("idoh_facid") or "").zfill(6))
        num, exp = (r["license_number"], r["license_expires"]) if r else ("", "")
        if num:
            m = re.match(r"(\d+)/(\d+)/(\d{4})$", exp or "")
            d = datetime.date(int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else None
            st = ("Active" if d >= today else "Expired") if d else "Licensed (no expiration date listed)"
            f["idoh_license_status"] = st
            f["idoh_license"] = {"number": num, "expires": exp, "source": f"IDOH hospital consumer report (posted {r['idoh_page_posted']})", "url": r["source_url"]}
        elif f.get("dmha_status") or (f.get("ccn") or "")[2:3] == "4":
            f["idoh_license_status"] = "N/A (licensed by DMHA)"; f.pop("idoh_license", None)
        else:
            f.pop("idoh_license_status", None); f.pop("idoh_license", None)

def county_name(c):
    """IDOH spellings ('ST.JOSEPH', 'LA PORTE', 'DE KALB') -> the names used elsewhere on the site."""
    t = title(re.sub(r"\.(?=\S)", ". ", c))
    return {"De Kalb": "DeKalb", "La Porte": "LaPorte", "La Grange": "LaGrange", "St Joseph": "St. Joseph"}.get(t, t)

def state_report(rows):
    """Latest IDOH Hospital Service Report psychiatric line: {year, beds, discharges, patient_days}."""
    n = lambda v: int(float(v)) if str(v).replace(".", "").isdigit() else 0
    rows = sorted(rows, key=lambda r: (str(r.get("year")), n(r.get("psychiatric_patient_days"))))
    if not rows: return None
    r = rows[-1]
    beds = n(r.get("psychiatric_beds")) or round(n(r.get("psychiatric_patient_days")) / 365)
    return {"year": int(r["year"]), "beds": beds, "discharges": n(r.get("psychiatric_discharges")),
            "patient_days": n(r.get("psychiatric_patient_days")), "source": "IDOH Hospital Service Report (State Form 49476)"}

def latest_cost_report(data, ccn):
    base = os.path.join(data, "_raw_data", "cms_cost_reports", "CMS_Hospital_Provider_Cost_Report_2011-2024")
    for y in range(2030, 2010, -1):
        p = os.path.join(base, str(y), f"CostReport_{y}_Final.csv")
        if not os.path.exists(p): continue
        best = None
        for r in csv.DictReader(open(p, encoding="latin-1", newline="")):
            if r["Provider CCN"].strip().zfill(6) == ccn and (best is None or r["Fiscal Year End Date"] > best["Fiscal Year End Date"]): best = r
        if best:
            n = lambda k: int(round(float(best[k]))) if (best.get(k) or "").strip() else None
            return {"year": y, "fiscal_year_end": best["Fiscal Year End Date"], "ownership": CONTROL.get(best["Type of Control"].strip(), ""),
                    "beds": n("Number of Beds"), "discharges": n("Total Discharges (V + XVIII + XIX + Unknown)"),
                    "fte": n("FTE - Employees on Payroll"), "name_on_report": best["Hospital Name"].strip(),
                    "note": "whole hospital, not just the psychiatric unit"}
    return None

def match_idoh(idoh, name, addr, zipc):
    toks = set(re.findall(r"[a-z]{3,}", name.lower())) - {"hospital", "health", "the", "inc", "llc", "center", "medical"}
    best, score = None, 0
    for r in idoh:
        if (r.get("ZipCode") or "")[:5] != (zipc or "")[:5]: continue
        s = len(toks & set(re.findall(r"[a-z]{3,}", (r["Name"] or "").lower())))
        if (r.get("Address") or "").split(" ")[:1] == (addr or "").split(" ")[:1]: s += 2
        if s > score: best, score = r, s
    return best

def owner_of(owners, ccn, legal):
    rows = [r for r in owners if r["CCN"] == ccn]
    if not rows: return None, None
    orgs = [r for r in rows if (r.get("ORGANIZATION NAME - OWNER") or "").strip() and r.get("ROLE CODE - OWNER") in ("34", "35")]
    ind = [r for r in orgs if r["ROLE CODE - OWNER"] == "35"] or orgs
    top = max(ind, key=lambda r: float(r.get("PERCENTAGE OWNERSHIP") or 0), default=None)
    name = re.sub(r",?\s+(Inc|Llc|Corp|Corporation)\.?$", "", title(top["ORGANIZATION NAME - OWNER"] if top else legal))
    pe = any(r.get("PRIVATE EQUITY COMPANY - OWNER") == "Y" for r in rows)
    return name, {"pe": pe, "parent": bool(top), "profit": rows[0].get("PROPRIETARY NONPROFIT", "")}

def category(control, own):
    if control.startswith("Government"): return "Public hospital"
    if own is None: return ""
    if own["pe"]: return "Private equity–owned chain"
    if control.startswith("Nonprofit"): return "Nonprofit health system" if own["parent"] else "Local nonprofit"
    return "For-profit chain" if own["parent"] else "Independent for-profit"

def contacts(fac, county):
    for f in fac:
        if canon(f.get("county", "")) == canon(county) and (f.get("local_police") or f.get("clerk")):
            sheriff = [p for p in f.get("local_police", []) if "sheriff" in p.get("name", "").lower()]
            return sheriff, f.get("clerk")
    return [], None

def sources(ccn, fid, name=None):
    psych = ccn[2:3] == "4"
    stats = [dict(STATS, path="07_Stats_charts/by_hospital/CCN" + ccn + "_" +
                  re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9]+", "_", re.sub(r"\s*\(.*?\)", "", name or ""))).strip("_"))] if psych and name else []
    return stats + [dict(FED, path=f"01_CMS_inspection_reports_2567/by_survey/CCN{ccn}_{camel(fid)}"),
            dict(FED, path="16_CMS_psychiatric_quality_measures/by_hospital", match=f"CCN{ccn}_"),
            dict(FED, path="11_Ownership_records/by_hospital", match=f"CCN{ccn}_"),
            dict(STATE_REC, path="11_Ownership_records/IDOH_hospital_service_reports_by_hospital", match=f"CCN{ccn}_",
                 titles=[["IDOH_Hospital_Service_Reports_psychiatric_lines", "Psychiatric beds, discharges and patient days reported to IDOH, by year"]]),
            dict(FED, path="02_CMS_cost_reports/by_hospital", match=f"CCN{ccn}_",
                 titles=[] if psych else [["Medicare_Cost_Report", "Medicare cost report data, 2011-2024 (whole hospital)"]])]

def fill(f, data, D, fac, new):
    pos, units, idoh, owners, ipf, sr = D
    c = f["ccn"]; p = pos.get(c, {}); u = units.get(c, {})
    q = next((r for r in ipf if (r.get("facility_id") or r.get("Facility ID") or "").strip() == c), {})
    legal = p.get("FAC_NAME") or q.get("facility_name") or f.get("name", c)
    addr, city, zipc = title(p.get("ST_ADR", "")), title(p.get("CITY_NAME", "")), (p.get("ZIP_CD") or "")[:5]
    i = match_idoh(idoh, legal, (p.get("ST_ADR") or "").upper(), zipc)
    cr = latest_cost_report(data, c)
    control = (cr or {}).get("ownership", "")
    cah = c[2:4] == "13"
    off = OFFSITE.get(c, {})
    if new or not f.get("name"): f["name"] = off.get("name") or NAMES.get(c) or re.sub(r",?\s+(Llc|Inc)\.?$", "", title(legal))
    f["id"] = f.get("id") or slug(f["name"])
    f["city"] = f"{city}, IN" if city else f.get("city", "")
    if addr: f["address"] = off.get("address") or f"{addr}, {city}, IN {zipc}"
    if i:
        f["lat"], f["lon"] = round(float(i["lat"]), 5), round(float(i["lon"]), 5)
        f["coords_note"] = "IDOH licensed-hospital map (geocoded address), Dec 2026" + (
            "; pin is at the main hospital campus, the unit itself is at the address shown" if off else "")
        f["idoh_facid"] = i["FacId"]; f["county"] = f.get("county") or county_name(i["County"])
    psych = c[2:3] == "4"
    state = control == "Government (state)"
    lead = "Public" if control.startswith("Government") else ("For-profit" if control.startswith("For-profit") else "Nonprofit")
    if psych:
        f["type"] = ("State psychiatric hospital" if state else
                     f"{lead} Community Mental Health Center" if c in CMHC else f"{lead} psychiatric hospital")
        if p.get("BED_CNT"): f["beds"] = int(p["BED_CNT"])
        if state:
            f["exclude_from_openings"] = ("State hospital: statewide catchment, and CMS certification dates reflect re-certifications "
                                          "and replacements (e.g. Evansville's new CMS number in 2012), not new local capacity.")
    else:
        kind = "critical access hospital" if cah else "general hospital"
        st = state_report(sr.get(c, []))
        cms_active = bool(u.get("Psych_unit_beds")) and not u.get("Psych_unit_termination_date")
        state_open = bool(st and (st["beds"] or st["discharges"]))
        closed = "" if (cms_active or state_open or not u.get("Psych_unit_termination_date")) else f" (unit closed {u['Psych_unit_termination_date'][:7]})"
        f["type"] = f"{lead} {kind}"
        unit_closed_note = (f"CMS lists this hospital's psychiatric unit as closed ({u['Psych_unit_termination_date'][:7]}).") if closed else ""
        f["psych_unit"] = {"beds": int(u["Psych_unit_beds"]) if u.get("Psych_unit_beds") else None,
                           "medicare_certified": u.get("Psych_unit_effective_date", ""), "closed": u.get("Psych_unit_termination_date", ""),
                           "source": "CMS Provider of Services file, Dec 2023"}
        if st: f["psych_unit"]["state_report"] = st
        f["beds"] = (st["beds"] if st and st["beds"] else None) or (int(u["Psych_unit_beds"]) if u.get("Psych_unit_beds") else f.get("beds"))
        if f.get("closed") and st:
            f["data_notes"] = [f"Hospital closed. Its last report to the Indiana Department of Health ({st['year']}) listed "
                               f"{st['beds']} psychiatric beds and {st['discharges']:,} psychiatric discharges."]
        elif not cms_active and state_open:
            ended = u.get("Psych_unit_termination_date", "")
            f["cms_untracked"] = True
            f["data_notes"] = [("CMS does not list an active psychiatric unit at this hospital" +
                                (f" (its CMS record shows the unit ending {ended[:7]})" if ended else "") +
                                f", so CMS psychiatric quality data and psychiatric-unit counts leave it out. The hospital's own "
                                f"{st['year']} report to the Indiana Department of Health lists {st['beds']} psychiatric beds and "
                                f"{st['discharges']:,} psychiatric discharges.")]
        else:
            f.pop("cms_untracked", None); f.pop("data_notes", None)
            if unit_closed_note: f["data_notes"] = [unit_closed_note]
    if f.get("type_override"): f["type"] = f["type_override"]      # set by hand in facilities.json (e.g. "Nonprofit health system")
    if cr: f["cms_cost_report"] = cr
    name, own = owner_of(owners, c, legal)
    if state: name = STATE_OWNER
    if name and not f.get("owner"): f["owner"] = name
    if not f.get("ownership_category"): f["ownership_category"] = "State-operated" if state else category(control, own)
    f["auto_profile"] = True
    if not f.get("local_police") and not f.get("clerk"):
        lp, cl = contacts(fac, f.get("county", ""))
        f["local_police"] = lp
        if cl: f["clerk"] = cl
    f["sources"] = [x for x in (f.get("sources") or sources(c, f["id"], f["name"]))      # only folders with files for it
                    if os.path.isdir(os.path.join(data, x["path"])) and
                    (not x.get("match") or any(fn.startswith(x["match"]) for fn in os.listdir(os.path.join(data, x["path"]))))]
    return f

def held_fields(f):
    """Fields this script must not change: everything named in the facility's "locked" list, and every field with a
    "corrections" entry (a correction sets the field to its value and locks it). Example, in facilities.json:
      "locked": ["address"],
      "corrections": [{"date": "2026-12-17", "field": "beds", "value": 24, "source": "hospital email, 2026-12-10"}]
    The profile page shows each correction with its date and source."""
    held = {k: f[k] for k in f.get("locked", []) if k in f}
    for c in f.get("corrections", []):
        if c.get("field") and "value" in c: held[c["field"]] = c["value"]
    return held

def selftest():
    h = held_fields({"beds": 30, "address": "x", "locked": ["address"], "corrections": [{"field": "beds", "value": 24, "date": "2026-12-17", "source": "s"}]})
    assert h == {"address": "x", "beds": 24}, h
    assert title("ASCENSION ST VINCENT HOSPITAL") == "Ascension St. Vincent Hospital"
    assert title("INDIANA UNIVERSITY HEALTH") == "Indiana University Health"
    assert category("Nonprofit", {"pe": False, "parent": True, "profit": "N"}) == "Nonprofit health system"
    assert category("Government (county)", None) == "Public hospital"
    assert camel("eskenazi-health") == "EskenaziHealth"
    s = sources("150024", "eskenazi-health")
    assert s[0]["path"].endswith("CCN150024_EskenaziHealth") and s[1]["match"] == "CCN150024_"
    st = state_report([{"year": "2022", "psychiatric_beds": "0", "psychiatric_discharges": "900", "psychiatric_patient_days": "7300"},
                       {"year": "2024", "psychiatric_beds": "88", "psychiatric_discharges": "3000", "psychiatric_patient_days": "21000"}])
    assert st["year"] == 2024 and st["beds"] == 88 and state_report([{"year": "2023", "psychiatric_beds": "0", "psychiatric_patient_days": "7300"}])["beds"] == 20
    print("selftest passed")


if __name__ == "__main__":
    if "--selftest" in sys.argv: selftest(); sys.exit(0)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    adds = []
    if "--add" in sys.argv:
        i = sys.argv.index("--add"); adds = [a for a in sys.argv[i + 1:] if re.fullmatch(r"\d{6}", a)]
        args = [a for a in args if a not in adds]
    data = os.path.abspath(os.path.expanduser(args[0] if args else open(os.path.join(HERE, "dataset_path.txt")).read().strip()))
    D = load(data)
    if "--add-open-units" in sys.argv:
        adds += [(r.get("facility_id") or r.get("Facility ID")).strip() for r in D[4] if (r.get("facility_type") or "").startswith("psychiatric unit")]
    path = os.path.join(HERE, "facilities.json")
    cfg = json.load(open(path, encoding="utf-8")); fac = cfg["facilities"]
    have = {f.get("ccn"): f for f in fac}
    added = []
    for c in dict.fromkeys(adds):
        if c in have: continue
        f = fill({"ccn": c}, data, D, fac, True); fac.append(f); have[c] = f; added.append(f)
    keep = [held_fields(f) for f in fac]                   # hand corrections and locked fields, restored below
    for f in fac:
        if f not in added and (f.get("auto_profile") or (f.get("ccn") or "")[:3] != "154" and f.get("psych_unit")): fill(f, data, D, fac, False)
    apply_accreditation(fac, data)
    apply_license(fac, data)
    link_standard_sources(fac, data)
    for f, held in zip(fac, keep): f.update(held)
    text = json.dumps(cfg, indent=2, ensure_ascii=True) + "\n"
    if text != open(path, encoding="utf-8").read():
        open(path, "w", encoding="utf-8").write(text); print("facilities.json updated")
    else:
        print("facilities.json unchanged")
    for f in added: print(f"added {f['ccn']} {f['name']} ({f.get('county', '?')} County)")
    todo = [f for f in fac if f.get("auto_profile")]
    for f in todo:
        miss = [k for k in ("lat", "idoh_facid", "owner", "local_police", "clerk", "cms_cost_report") if not f.get(k)]
        if miss: print(f"  {f['name']}: still missing {', '.join(miss)}")
