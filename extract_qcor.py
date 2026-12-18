"""Extract CMS inspection findings (CMS-2567, from the national QCOR file) for the general hospitals with
psychiatric units listed in facilities.json, and mark which findings concern psychiatric care.

Usage:
  python3 extract_qcor.py [DATASET_DIR] [--force]
  python3 extract_qcor.py --selftest

Reads   DATASET_DIR/_raw_data/cms_qcor/CMS_QCOR_Hospital_2567s_*.xlsx
        (QCOR's national hospital deficiency file, downloaded from qcor.cms.gov)
        facilities.json: general hospitals with a "psych_unit" entry
Writes  DATASET_DIR/01_CMS_inspection_reports_2567/IN_general_hospitals_with_psychiatric_units/
          IN_general_hospitals_with_psych_units_CMS_2567_deficiencies_from_QCOR.csv
        every finding for those hospitals, plus "Psychiatric related" (yes/no) and "Psychiatric match" (what matched).

A general hospital is inspected as a whole, so most of its findings are about other departments. A finding is
marked psychiatric-related if its tag is one of Medicare's restraint and seclusion standards (A0154-A0214), or
its text mentions psychiatric, behavioral or mental health care, restraint, seclusion, suicide, self-harm,
ligature risks, or emergency detention. fetch_2567s.py downloads only inspections with at least one such finding.
Skips the (slow) national file when the output is newer than it, unless --force.
Requires: openpyxl (pip3 install openpyxl)
"""
import csv, glob, json, os, re, sys

OUT_DIR = "IN_general_hospitals_with_psychiatric_units"
OUT_FILE = "IN_general_hospitals_with_psych_units_CMS_2567_deficiencies_from_QCOR.csv"
PSYCH_TEXT = re.compile(r"psychiatr|behavioral health|behavioural health|mental health|\bmental illness|restrain|seclusion|"
                        r"suicid|self[- ]harm|ligature|emergency detention|involuntar|\bpsych\b|\bBHU\b|geropsych", re.I)

def tag_is_restraint(tag):
    m = re.match(r"A0*(\d+)$", str(tag or "").strip())
    return bool(m) and 154 <= int(m.group(1)) <= 214

def classify(row, H):
    """(yes/no, what matched) for one finding."""
    tag = row[H.index("Deficiency Tag")]
    if tag_is_restraint(tag): return "yes", f"tag {tag} (restraint/seclusion standard)"
    text = " ".join(str(row[H.index(c)] or "") for c in H if c.startswith("Statement of Deficiency Text") or c == "Deficiency Description")
    m = PSYCH_TEXT.search(text)
    return ("yes", f'text: "{m.group(0)}"') if m else ("no", "")

def unit_hospitals(repo):
    fac = json.load(open(os.path.join(repo, "facilities.json")))["facilities"]
    return {f["ccn"]: f["name"] for f in fac if f.get("ccn") and (f.get("ccn") or "")[:3] != "154" and f.get("psych_unit")}

def selftest():
    H = ["CCN", "Deficiency Tag", "Deficiency Description", "Statement of Deficiency Text (Part 1)"]
    assert classify(["150024", "A0168", "Restraint or seclusion", ""], H)[0] == "yes"
    assert classify(["150024", "A0700", "Physical environment", "the behavioral health unit had ligature points"], H)[0] == "yes"
    assert classify(["150024", "A0700", "Physical environment", "the kitchen hood was greasy"], H)[0] == "no"
    assert not tag_is_restraint("A0115") and tag_is_restraint("A0214")
    print("selftest passed")


if __name__ == "__main__":
    if "--selftest" in sys.argv: selftest(); sys.exit(0)
    here = os.path.dirname(os.path.abspath(__file__))
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    data = os.path.abspath(os.path.expanduser(args[0] if args else open(os.path.join(here, "dataset_path.txt")).read().strip()))
    base = os.path.join(data, "01_CMS_inspection_reports_2567")
    src = sorted(glob.glob(os.path.join(data, "_raw_data", "cms_qcor", "CMS_QCOR_Hospital_2567s_*.xlsx")))
    if not src: sys.exit("national QCOR file not found in _raw_data/cms_qcor/")
    src = src[-1]
    want = unit_hospitals(here)
    out = os.path.join(base, OUT_DIR); os.makedirs(out, exist_ok=True); path = os.path.join(out, OUT_FILE)
    if os.path.exists(path) and os.path.getmtime(path) > os.path.getmtime(src) and "--force" not in sys.argv:
        have = {r["CCN"] for r in csv.DictReader(open(path, encoding="utf-8"))}
        if set(want) <= have:
            print(f"{OUT_FILE} is up to date for all {len(want)} hospitals (--force to rebuild)"); sys.exit(0)
    try:
        import openpyxl
    except ImportError:
        msg = "openpyxl is not installed (install: python3 -m pip install --user openpyxl)"
        if os.path.exists(path):
            print(f"WARNING: {msg}; keeping the existing {OUT_FILE}, which may not include hospitals added since it was made")
            sys.exit(0)
        sys.exit(msg)
    ws = openpyxl.load_workbook(src, read_only=True).worksheets[0]
    it = ws.iter_rows(values_only=True)
    H = [str(h) for h in next(it)]
    ci = H.index("CCN")
    rows = []
    for r in it:
        if r and str(r[ci]).strip().zfill(6) in want:
            r = ["" if v is None else str(v) for v in r]
            rows.append(r + list(classify(r, H)))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(H + ["Psychiatric related", "Psychiatric match"]); w.writerows(rows)
    found = {r[ci] for r in rows}
    ev = {(r[ci], r[H.index("Survey Event ID")]) for r in rows}
    pev = {(r[ci], r[H.index("Survey Event ID")]) for r in rows if r[-2] == "yes"}
    print(f"{len(rows)} findings in {len(ev)} inspections for {len(found)} of {len(want)} hospitals; "
          f"{len(pev)} inspections have a psychiatric-related finding -> {path}")
    for c in sorted(set(want) - found): print(f"  no findings in QCOR for {c} {want[c]}")
