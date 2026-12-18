"""Download CMS's Hospital Enrollments and Hospital All Owners files and keep the hospitals in facilities.json.

Usage:
  python3 fetch_cms_owners.py [DATASET_DIR]                 # download the latest releases from data.cms.gov
  python3 fetch_cms_owners.py [DATASET_DIR] --from-raw DIR  # rebuild from CSVs already downloaded (no network)
  python3 fetch_cms_owners.py --selftest                    # offline test

"Hospital All Owners" (from Medicare enrollment, PECOS) lists every owner, managing organization, officer and
director a hospital reports to Medicare, with ownership percentages and flags for private equity, holding
companies, investment firms and management companies. It is linked to hospitals (CCN) through "Hospital
Enrollments". CMS updates both monthly; the script finds the newest release in CMS's data catalog.

Writes DATASET_DIR/11_Ownership_records/:
  CMS_Hospital_Enrollments_Ward_Watch_hospitals_CMS-release-<date>.csv
  CMS_Hospital_All_Owners_Ward_Watch_hospitals_CMS-release-<date>.csv   (each owner row with the hospital's CCN,
                                                                        legal name, DBA and profit status)
  by_hospital/CCN<ccn>_<Organization>_CMS_Ownership_Records_<release>.csv  one file per hospital; older releases
                                                                        are moved to by_hospital/superseded/
  DATASET_DIR/_raw_data/cms_owners/<release>_<file>.csv.gz             the national files as downloaded
Only the Python standard library is used.
"""
import csv, datetime, glob, gzip, io, json, os, re, shutil, sys, urllib.request

CATALOG = "https://data.cms.gov/data.json"
TITLES = {"owners": "Hospital All Owners", "enrollments": "Hospital Enrollments"}
OUT_DIR = "11_Ownership_records"
PREFIX = ["CCN", "HOSPITAL LEGAL NAME", "HOSPITAL DBA", "PROPRIETARY NONPROFIT"]


def latest_csv_urls():
    cat = json.load(urllib.request.urlopen(CATALOG, timeout=300))
    out = {}
    for key, title in TITLES.items():
        best = None
        for d in cat["dataset"]:
            m = re.match(re.escape(title) + r"\s*:\s*(\d{4}-\d{2}-\d{2})$", d.get("title", ""))
            if not m: continue
            csvs = [x.get("downloadURL") for x in d.get("distribution", []) if x.get("mediaType") == "text/csv" and x.get("downloadURL")]
            if csvs and (best is None or m.group(1) > best[0]): best = (m.group(1), csvs[0])
        if not best: raise SystemExit(f"no '{title}' release found in CMS's data catalog")
        out[key] = best
    return out

def read_csv_text(text):
    rows = list(csv.reader(io.StringIO(text)))
    return rows[0], rows[1:]

def wanted_ccns(here):
    fac = json.load(open(os.path.join(here, "facilities.json")))["facilities"]
    return {f["ccn"]: f["name"] for f in fac if f.get("ccn")}

def select(enr_h, enr, own_h, own, ccns):
    """Enrollment rows for our CCNs, and owner rows (with hospital columns added) for those enrollments."""
    ci, ei = enr_h.index("CCN"), enr_h.index("ENROLLMENT ID")
    E = [r for r in enr if len(r) == len(enr_h) and r[ci].strip() in ccns]
    hosp = {r[ei]: [r[ci].strip(), r[enr_h.index("ORGANIZATION NAME")], r[enr_h.index("DOING BUSINESS AS NAME")],
                    r[enr_h.index("PROPRIETARY NONPROFIT")]] for r in E}
    oi = own_h.index("ENROLLMENT ID")
    O = [hosp[r[oi]] + r for r in own if len(r) == len(own_h) and r[oi] in hosp]
    return sorted(E, key=lambda r: r[ci]), sorted(O, key=lambda r: r[0]), PREFIX + own_h

def write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(header); w.writerows(rows)

def safe(name): return re.sub(r"[^A-Za-z0-9]+", "_", name.title()).strip("_")

def selftest():
    enr_h = ["ENROLLMENT ID", "CCN", "ORGANIZATION NAME", "DOING BUSINESS AS NAME", "PROPRIETARY NONPROFIT"]
    enr = [["E1", "154059", "SYCAMORE SPRINGS, LLC", "SYCAMORE SPRINGS", "P"], ["E2", "999999", "X", "", "N"]]
    own_h = ["ENROLLMENT ID", "ROLE CODE - OWNER", "ORGANIZATION NAME - OWNER"]
    own = [["E1", "35", "LIFEPOINT BEHAVIORAL HEALTH, LLC"], ["E2", "34", "Y"]]
    E, O, H = select(enr_h, enr, own_h, own, {"154059"})
    assert len(E) == 1 and len(O) == 1 and O[0][:4] == ["154059", "SYCAMORE SPRINGS, LLC", "SYCAMORE SPRINGS", "P"], O
    assert H[:5] == PREFIX + ["ENROLLMENT ID"]
    assert safe("SYCAMORE SPRINGS, LLC") == "Sycamore_Springs_Llc"
    print("selftest passed")


if __name__ == "__main__":
    if "--selftest" in sys.argv: selftest(); sys.exit(0)
    here = os.path.dirname(os.path.abspath(__file__))
    src = sys.argv[sys.argv.index("--from-raw") + 1] if "--from-raw" in sys.argv else None
    args = [a for a in sys.argv[1:] if not a.startswith("--") and a != src]
    data = os.path.abspath(os.path.expanduser(args[0] if args else open(os.path.join(here, "dataset_path.txt")).read().strip()))
    out = os.path.join(data, OUT_DIR); raw = os.path.join(data, "_raw_data", "cms_owners"); os.makedirs(raw, exist_ok=True)
    texts, release = {}, None
    if src:
        for key in TITLES:
            f = sorted(glob.glob(os.path.join(src, f"*_{key}.csv*")))[-1]
            if key == "owners": release = os.path.basename(f)[:10]
            texts[key] = (gzip.open(f, "rt", encoding="utf-8-sig") if f.endswith(".gz") else open(f, encoding="utf-8-sig")).read()
    else:
        for key, (rel, url) in latest_csv_urls().items():
            if key == "owners": release = rel
            rp = os.path.join(raw, f"{rel}_{key}.csv.gz")
            if os.path.exists(rp) and "--force" not in sys.argv:
                b = gzip.open(rp, "rb").read(); print(f"{TITLES[key]} release {rel} already downloaded; using it")
            else:
                b = urllib.request.urlopen(url, timeout=600).read()
                with gzip.open(rp, "wb") as f: f.write(b)
                print(f"downloaded {TITLES[key]} release {rel}")
            texts[key] = b.decode("utf-8-sig")
    ccns = wanted_ccns(here)
    (eh, er), (oh, orr) = read_csv_text(texts["enrollments"]), read_csv_text(texts["owners"])
    E, O, H = select(eh, er, oh, orr, set(ccns))
    for old in glob.glob(os.path.join(out, "CMS_Hospital_*.csv")):      # earlier releases: kept, not published
        if not old.endswith(f"_{release}.csv"):
            os.makedirs(os.path.join(out, "superseded"), exist_ok=True); shutil.move(old, os.path.join(out, "superseded", os.path.basename(old)))
    write(os.path.join(out, f"CMS_Hospital_Enrollments_Ward_Watch_hospitals_CMS-release-{release}.csv"), eh, E)
    write(os.path.join(out, f"CMS_Hospital_All_Owners_Ward_Watch_hospitals_CMS-release-{release}.csv"), H, O)
    by = os.path.join(out, "by_hospital"); sup = os.path.join(by, "superseded"); os.makedirs(sup, exist_ok=True)
    found = sorted({r[0] for r in O})
    for c in found:
        for old in glob.glob(os.path.join(by, f"CCN{c}_*_CMS_Ownership_Records_*.csv")):
            if not old.endswith(f"_{release}.csv"): shutil.move(old, os.path.join(sup, os.path.basename(old)))
        rows = [r for r in O if r[0] == c]
        write(os.path.join(by, f"CCN{c}_{safe(rows[0][1])}_CMS_Ownership_Records_{release}.csv"), H, rows)
    missing = sorted(set(ccns) - {r[eh.index('CCN')].strip() for r in E})
    print(f"{len(E)} enrollments, {len(O)} owner rows for {len(found)} hospitals")
    if missing: print("not in CMS's enrollment file:", ", ".join(f"{c} {ccns[c]}" for c in missing))
