"""Yearly Medicare cost-report metrics for each hospital, from CMS's Hospital Provider Cost Report files.

Usage:
  python3 make_cost_reports.py [DATASET_DIR]            # write the metrics files (see below)
  python3 make_cost_reports.py [DATASET_DIR] --check    # recompute and compare with the files already there; write nothing
  python3 make_cost_reports.py --selftest               # offline test

Reads   DATASET_DIR/_raw_data/cms_cost_reports/CMS_Hospital_Provider_Cost_Report_2011-2024/<year>/CostReport_<year>_Final.csv
        (CMS "Hospital Provider Cost Report", one file per year, from data.cms.gov)
        facilities.json (this repo): which hospitals (CCN) and their display names
Writes  DATASET_DIR/02_CMS_cost_reports/
          Indiana_psych_hospitals_cost_report_metrics_2011-2024.csv      freestanding psychiatric hospitals
          IN_general_hospitals_with_psych_units_cost_report_metrics_2011-2024.csv
                                                                          general hospitals with a psychiatric unit:
                                                                          figures are for the WHOLE hospital
          by_hospital/CCN<ccn>_<Name>_Medicare_Cost_Report_Data_<first>-<last>.csv
Metrics: beds, patient days, bed days available, occupancy, discharges, Medicaid discharges and share, average
length of stay, net patient revenue (and per discharge), salaries (and as % of revenue), payroll FTE, FTE per
occupied bed, net income, operating margin. Where a hospital filed more than one report for a year, the one
covering the most days is used. Only the Python standard library is used.
"""
import csv, datetime, glob, io, json, os, re, sys

YEARS = range(2011, 2025)
HEADER = ["CCN", "Facility", "Year", "Fiscal year end", "Days in report", "Beds", "Patient days", "Bed days available",
          "Occupancy %", "Discharges", "Medicaid discharges", "Medicaid share of discharges %", "Average length of stay (days)",
          "Net patient revenue", "Net revenue per discharge", "Total salaries", "Salaries as % of net revenue", "Payroll FTE",
          "FTE per occupied bed", "Net income", "Operating margin % (net income / net revenue)",
          "Community MH center (org-wide finances/staff)"]
PSYCH_FILE = "Indiana_psych_hospitals_cost_report_metrics_2011-2024.csv"
GENERAL_FILE = "IN_general_hospitals_with_psych_units_cost_report_metrics_2011-2024.csv"


def num(s):
    s = (s or "").strip().replace(",", "")
    try: return float(s)
    except ValueError: return None

def fmt(x, nd=None):
    if x is None: return ""
    if nd is None: return repr(float(x)) if isinstance(x, float) else str(x)
    return str(round(x, nd)) if nd else str(int(round(x)))

def days_between(a, b):
    try:
        d1 = datetime.datetime.strptime(a, "%m/%d/%Y"); d2 = datetime.datetime.strptime(b, "%m/%d/%Y")
        return (d2 - d1).days + 1
    except ValueError: return None

def metrics(r, ccn, name, year, cmhc):
    days = days_between(r["Fiscal Year Begin Date"], r["Fiscal Year End Date"])
    beds, pdays, bdays = num(r["Number of Beds"]), num(r["Total Days (V + XVIII + XIX + Unknown)"]), num(r["Total Bed Days Available"])
    dis, mcd = num(r["Total Discharges (V + XVIII + XIX + Unknown)"]), num(r["Total Discharges Title XIX"])
    npr, sal, fte, ni = num(r["Net Patient Revenue"]), num(r["Total Salaries From Worksheet A"]), num(r["FTE - Employees on Payroll"]), num(r["Net Income"])
    div = lambda a, b: (a / b) if (a is not None and b) else None
    occ = div(pdays, bdays); share = div(mcd, dis); alos = div(pdays, dis); per = div(npr, dis)
    salp = div(sal, npr); fpb = div(fte, div(pdays, days)); margin = div(ni, npr)
    return [ccn, name, str(year), r["Fiscal Year End Date"], fmt(days), fmt(beds), fmt(pdays), fmt(bdays),
            fmt(occ * 100 if occ is not None else None, 1), fmt(dis), fmt(mcd), fmt(share * 100 if share is not None else None, 1),
            fmt(alos, 1), fmt(npr), fmt(per, 0), fmt(sal), fmt(salp * 100 if salp is not None else None, 1),
            fmt(fte), fmt(fpb, 2), fmt(ni), fmt(margin * 100 if margin is not None else None, 1), "yes" if cmhc else ""]

def read_year(path, ccns):
    best = {}
    with open(path, encoding="latin-1", newline="") as f:
        for r in csv.DictReader(f):
            c = r["Provider CCN"].strip().zfill(6)
            if c not in ccns: continue
            d = days_between(r["Fiscal Year Begin Date"], r["Fiscal Year End Date"]) or 0
            if c not in best or d > best[c][0]: best[c] = (d, r)
    return {c: r for c, (d, r) in best.items()}

def hospitals(repo):
    """(psychiatric: {ccn: (name, cmhc)}, general: {ccn: (name, False)}) from facilities.json."""
    fac = json.load(open(os.path.join(repo, "facilities.json")))["facilities"]
    psych, gen = {}, {}
    for f in fac:
        c = f.get("ccn")
        if not c or f.get("no_cost_report"): continue
        t = (f.get("type") or "").lower()
        name = f.get("cost_report_name") or f["name"]
        if c[2:3] == "4":                       # 154xxx: freestanding psychiatric hospital
            psych[c] = (name, "community mental health center" in t.lower())
        elif f.get("psych_unit"): gen[c] = (name, False)
    return psych, gen

def build(data, repo):
    psych, gen = hospitals(repo)
    want = {**psych, **gen}
    rows = {}
    for y in YEARS:
        p = os.path.join(data, "_raw_data", "cms_cost_reports", "CMS_Hospital_Provider_Cost_Report_2011-2024", str(y), f"CostReport_{y}_Final.csv")
        if not os.path.exists(p): continue
        for c, r in read_year(p, set(want)).items():
            name, cmhc = want[c]
            rows.setdefault(c, []).append(metrics(r, c, name, y, cmhc))
    return psych, gen, rows

def to_text(rows):
    b = io.StringIO(); w = csv.writer(b, lineterminator="\n"); w.writerow(HEADER); w.writerows(rows); return b.getvalue()

def safe(name): return re.sub(r"[^A-Za-z0-9]+", "_", re.sub(r"\s*\(.*?\)", "", name)).strip("_")

def selftest():
    r = {"Fiscal Year Begin Date": "01/01/2011", "Fiscal Year End Date": "12/31/2011", "Number of Beds": "16",
         "Total Days (V + XVIII + XIX + Unknown)": "4474", "Total Bed Days Available": "5600",
         "Total Discharges (V + XVIII + XIX + Unknown)": "726", "Total Discharges Title XIX": "170",
         "Net Patient Revenue": "1877842", "Total Salaries From Worksheet A": "452218", "FTE - Employees on Payroll": "24.02",
         "Net Income": "450587"}
    got = metrics(r, "154005", "River Bend Hospital", 2011, False)
    want = "154005,River Bend Hospital,2011,12/31/2011,365,16.0,4474.0,5600.0,79.9,726.0,170.0,23.4,6.2,1877842.0,2587,452218.0,24.1,24.02,1.96,450587.0,24.0,".split(",")
    assert got == want, list(zip(got, want))
    print("selftest passed")


if __name__ == "__main__":
    if "--selftest" in sys.argv: selftest(); sys.exit(0)
    here = os.path.dirname(os.path.abspath(__file__))
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    data = os.path.abspath(os.path.expanduser(args[0] if args else open(os.path.join(here, "dataset_path.txt")).read().strip()))
    out = os.path.join(data, "02_CMS_cost_reports")
    psych, gen, rows = build(data, here)
    ok = True
    for fn, group in ((PSYCH_FILE, psych), (GENERAL_FILE, gen)):
        R = [r for c in sorted(group) for r in rows.get(c, [])]
        text = to_text(R); path = os.path.join(out, fn)
        if "--check" in sys.argv:
            if os.path.exists(path):
                old = open(path).read().splitlines(); new = text.splitlines()
                diff = sorted(set(old) ^ set(new))
                print(f"{fn}: {len(new) - 1} rows; {len(diff)} lines differ from the existing file")
                for d in diff[:10]: print("   ", d)
                ok = ok and not diff
            else:
                print(f"{fn}: would be created with {len(R)} rows")
            continue
        open(path, "w", newline="").write(text); print(f"wrote {len(R)} rows to {path}")
        for c in sorted(group):
            rr = rows.get(c, [])
            if not rr: continue
            by = os.path.join(out, "by_hospital"); os.makedirs(by, exist_ok=True)
            p = os.path.join(by, f"CCN{c}_{safe(group[c][0])}_Medicare_Cost_Report_Data_{rr[0][2]}-{rr[-1][2]}.csv")
            open(p, "w", newline="").write(to_text(rr))
    sys.exit(0 if ok else 1)
