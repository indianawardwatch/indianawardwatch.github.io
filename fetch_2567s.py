"""Download the official CMS-2567 Statement of Deficiencies PDFs from QCOR (qcor.cms.gov)
for every hospital inspection in the QCOR data. (This replaced make_2567_pdfs.py, which compiled
look-alike PDFs from the QCOR data; any PDF it finds made by ReportLab is treated as not official.)

Usage:  python3 fetch_2567s.py [DATASET_DIR] [--force]
        --force  re-download even if an official PDF is already in place
Default DATASET_DIR = path in dataset_path.txt.

Uses QCOR's "Statement of Deficiencies Report" link (HospitalCombinedReportObjectPDF), the same
source as the official Sycamore Springs PDFs. Waits ~1.5 s between requests. About 670 files,
so expect 20-30 minutes. Safe to stop and re-run: finished downloads are skipped.
Downloads use curl (built into macOS), since macOS's built-in Python can't negotiate QCOR's TLS.
"""
import csv, glob, json, os, re, shutil, ssl, subprocess, sys, time, urllib.parse, urllib.request
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
_args = [a for a in sys.argv[1:] if not a.startswith("--")]
DATA = os.path.abspath(os.path.expanduser(_args[0] if _args else open(os.path.join(HERE, "dataset_path.txt")).read().strip()))
FORCE = "--force" in sys.argv
BASE = os.path.join(DATA, "01_CMS_inspection_reports_2567")
OUT = os.path.join(BASE, "by_survey")
URL = "https://qcor.cms.gov/HospitalCombinedReportObjectPDF?"
TMP = os.path.join(HERE, "_to_delete", "qcor_downloads")   # git-ignored scratch for partial/bad downloads
os.makedirs(TMP, exist_ok=True)

try:
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()

fac = json.load(open(os.path.join(HERE, "facilities.json"), encoding="utf-8"))["facilities"]
by_ccn = {str(f["ccn"]): f for f in fac if f.get("ccn")}
camel = lambda fid: "".join(w.capitalize() for w in re.split(r"[^a-z0-9]+", fid) if w)
type_slug = lambda t: "-".join(sorted(w.strip().lower() for w in t.split(",") if w.strip())) or "survey"

rows = []
for f in [os.path.join(BASE, "Indiana_psychiatric_hospitals_all", "IN_psychiatric_hospitals_CMS_2567_deficiencies_2010-2026_from_QCOR.csv")] + \
         glob.glob(os.path.join(BASE, "IU_Health_Arnett_CCN150173", "*.csv")) + \
         glob.glob(os.path.join(BASE, "IN_general_hospitals_with_psychiatric_units", "*.csv")):   # from extract_qcor.py
    rows += list(csv.DictReader(open(f, encoding="utf-8", errors="replace")))
events = defaultdict(list)
for r in rows:
    if r["CCN"] in by_ccn:
        events[(r["CCN"], r["Survey Event ID"], r["Survey Date"], r["Survey Type"])].append(r)
# General hospitals with a psychiatric unit: keep only inspections with at least one psychiatric-related finding
events = {k: v for k, v in events.items() if "Psychiatric related" not in v[0] or any(x["Psychiatric related"] == "yes" for x in v)}

def is_official(path):
    """True if the PDF at path came from QCOR (official) rather than the retired make_2567_pdfs.py."""
    try:
        head = open(path, "rb").read(4096)
        return b"reportlab" not in head.lower()
    except OSError:
        return False

# Event IDs that already have an official PDF somewhere under 01_CMS_inspection_reports_2567 (e.g. the hospital's own
# folder for Sycamore Springs and River Bend), so they are not downloaded twice.
# Matched by event ID or, since those files are named by date (River Bend), by the hospital's CCN folder and date.
elsewhere, elsewhere_dates = set(), set()
for pdf in glob.glob(os.path.join(BASE, "**", "*.pdf"), recursive=True):
    if os.sep + "by_survey" + os.sep in pdf: continue
    elsewhere.update(re.findall(r"[A-Z0-9]{6}", os.path.basename(pdf)))
    m = re.search(r"_CCN(\d{6})" + re.escape(os.sep), pdf); d = re.search(r"\d{4}-\d{2}-\d{2}", os.path.basename(pdf))
    if m and d: elsewhere_dates.add((m.group(1), d.group(0)))

ok = skipped = failed = 0
todo = sorted(events.items())
for n, ((ccn, ev, date, typ), recs) in enumerate(todo, 1):
    name = camel(by_ccn[ccn]["id"])
    folder = os.path.join(OUT, f"CCN{ccn}_{name}")
    path = os.path.join(folder, f"{name}_{date}_{ev}_{type_slug(typ)}.pdf")
    if not os.path.exists(path) and (ev in elsewhere or (ccn, date) in elsewhere_dates):   # official PDF already in the hospital's own folder
        continue
    if os.path.exists(path) and is_official(path) and not FORCE:
        skipped += 1
        continue
    r0 = recs[0]
    y, m, d = date.split("-")
    q = {
        "cmsNumber": ccn, "facilityName": r0["Facility Name"], "address": r0["Street Address"],
        "city": r0["City"], "state": r0["State/Territory"], "surveyDate": date,
        "tag": ", ".join(sorted({x["Deficiency Tag"] for x in recs})),
        "formattedSurveyDate": f"{m}/{d}/{y}",
    }
    url = URL + urllib.parse.urlencode(q)
    try:
        tmp = os.path.join(TMP, os.path.basename(path) + ".part")
        # curl rather than urllib: macOS's built-in Python has an old SSL library that QCOR rejects
        res = subprocess.run(["curl", "-sSL", "--fail", "--max-time", "90", "-A", "Mozilla/5.0 (records research)",
                              "-o", tmp, url], capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or f"curl exit {res.returncode}")
        data = open(tmp, "rb").read()
        if not data.startswith(b"%PDF") or len(data) < 2000:
            os.replace(tmp, os.path.join(TMP, os.path.basename(path) + ".bad"))
            raise ValueError(f"not a PDF ({len(data)} bytes; saved in {TMP} for inspection)")
        os.makedirs(folder, exist_ok=True)
        shutil.move(tmp, path)   # works across volumes
        ok += 1
        print(f"[{n}/{len(todo)}] ok   {os.path.basename(path)}")
    except Exception as e:
        failed += 1
        print(f"[{n}/{len(todo)}] FAIL {os.path.basename(path)}: {e}")
    time.sleep(1.5)

print(f"\nDone: {ok} official PDFs downloaded, {skipped} already official, {failed} failed "
      f"(re-run to retry failures).")
