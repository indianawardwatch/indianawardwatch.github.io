"""Rebuild every chart in 07_Stats_charts from the CSVs published in the dataset.

Usage:  python3 make_charts.py [DATASET_DIR] [OUTPUT_DIR]
Defaults: DATASET_DIR = path in dataset_path.txt; OUTPUT_DIR = DATASET_DIR/07_Stats_charts
Inputs (all in the dataset):
  02_CMS_cost_reports/Indiana_psych_hospitals_cost_report_metrics_2011-2024.csv
  01_CMS_inspection_reports_2567/Indiana_psychiatric_hospitals_all/IN_psychiatric_hospitals_CMS_2567_deficiencies_2010-2026_from_QCOR.csv
  03_Court_statistics/*.csv
  15_Mortality_statistics/CDC_WONDER_Indiana_suicide_overdose_deaths_by_county_2011-2024.csv
  11_Ownership_records/IN_psychiatric_hospitals_Medicare_participation_dates_CMS_POS_2023-12.csv
  facilities.json (this repo) for each hospital's county
Charts show reported figures only; titles describe what is plotted, not conclusions.
Requires: pandas, matplotlib
"""
import json, os, re, sys
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
_p = os.path.join(HERE, "dataset_path.txt")
DATA = os.path.abspath(os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else open(_p).read().strip()))
OUT = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.join(DATA, "07_Stats_charts")
HILITE = "Sycamore Springs"; HILITE_CCN = "154059"; RB_CCN = "154005"; HOME = "Tippecanoe"

BLUE, ORANGE, GRAY, INK, MUTED, GRID = "#2780e3", "#e07b39", "#b8b8b8", "#222222", "#666666", "#e6e6e6"
SRC_COST = "Source: CMS Hospital Provider Cost Reports (Medicare), compiled by Indiana Ward Watch"
SRC_2567 = "Source: CMS QCOR Form 2567 deficiency data, compiled by Indiana Ward Watch"
SRC_COURT = "Source: Indiana Office of Court Services (ICOR trial court statistics; 2025 provisional), compiled by Indiana Ward Watch"
SRC_BOTH = "Sources: Indiana court statistics (ICOR) and CMS Hospital Provider Cost Reports, compiled by Indiana Ward Watch"
SRC_POP = "Sources: Indiana ICOR court statistics; U.S. Census county estimates. Compiled by Indiana Ward Watch"
SRC_MORT = "Sources: Indiana ICOR; Census; CDC WONDER (NCHS); CMS Provider of Services. Compiled by Indiana Ward Watch"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 12, "axes.edgecolor": "#bbbbbb",
                     "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED})

# ---------- load ----------
M = pd.read_csv(os.path.join(DATA, "02_CMS_cost_reports/Indiana_psych_hospitals_cost_report_metrics_2011-2024.csv"), dtype={"CCN": str})
M["cmhc"] = M["Community MH center (org-wide finances/staff)"].eq("yes")
M["partial"] = M["Days in report"] < 330   # first/last-year reports covering part of a year: counts are not comparable
D = pd.read_csv(os.path.join(DATA, "01_CMS_inspection_reports_2567/Indiana_psychiatric_hospitals_all/IN_psychiatric_hospitals_CMS_2567_deficiencies_2010-2026_from_QCOR.csv"),
                usecols=["CCN", "Survey Event ID", "Survey Date", "Survey Type", "Deficiency Tag Type"], dtype=str)
D["Year"] = D["Survey Date"].str[:4].astype(int)
EV = D.drop_duplicates("Survey Event ID")
COMPLAINTS = EV[EV["Survey Type"].str.contains("Complaint", na=False)].groupby(["CCN", "Year"]).size()
CONDITION = D[D["Deficiency Tag Type"].eq("Condition")].groupby(["CCN", "Year"]).size()
YEARS_2567 = list(range(2010, int(D["Year"].max()) + 1))
CT = os.path.join(DATA, "03_Court_statistics")
def county_table(name):
    t = pd.read_csv(os.path.join(CT, name)); t.columns = [re.sub(r"\D", "", c) or c for c in t.columns]
    return t.set_index("County")
FIL = county_table("MH_case_filings_by_county_2010-2025.csv")
P100K = county_table("MH_case_filings_per_100k_residents_by_county_2010-2025.csv")
TVI = pd.read_csv(os.path.join(CT, "MH_case_filings_Tippecanoe_vs_Indiana_2010-2025.csv")).set_index("Year")
COUNTY = {f["ccn"]: f["county"] for f in json.load(open(os.path.join(HERE, "facilities.json")))["facilities"] if f.get("ccn")}
SITE_NAME = {f["ccn"]: re.sub(r"\s*\(.*?\)", "", f["name"]) for f in json.load(open(os.path.join(HERE, "facilities.json")))["facilities"] if f.get("ccn")}
NAME = M.drop_duplicates("CCN", keep="last").set_index("CCN")["Facility"].to_dict()
YCOLS = [str(y) for y in range(2010, 2026)]
MORT = pd.read_csv(os.path.join(DATA, "15_Mortality_statistics/CDC_WONDER_Indiana_suicide_overdose_deaths_by_county_2011-2024.csv"), dtype={"fips": str})
MORT = MORT[MORT.level == "county"].assign(cty=lambda t: t.name.str.replace(" County", "", regex=False))
MORT["rate"] = pd.to_numeric(MORT.deaths, errors="coerce") / MORT.population * 1e5   # "Suppressed" (0-9 deaths) -> NaN, never drawn
POS = pd.read_csv(os.path.join(DATA, "11_Ownership_records/IN_psychiatric_hospitals_Medicare_participation_dates_CMS_POS_2023-12.csv"), dtype={"CCN": str})
OPENED = {r.CCN: int(r.Original_Medicare_participation_date[:4]) for r in POS.itertuples()}
def mort(county, measure):
    t = MORT[(MORT.cty == county) & (MORT.measure == measure)]
    return t.set_index("year")["rate"].sort_index()
DRUGM = pd.read_csv(os.path.join(DATA, "15_Mortality_statistics/CDC_WONDER_Indiana_overdose_deaths_by_psychiatric_drug_class_2011-2024.csv"), dtype={"fips": str})
DRUGM = DRUGM[(DRUGM.level == "county") & DRUGM.year_or_period.astype(str).str.fullmatch(r"\d{4}")].assign(
    cty=lambda t: t.name.str.replace(" County", "", regex=False), year=lambda t: t.year_or_period.astype(int))
DRUGM["rate"] = pd.to_numeric(DRUGM.deaths, errors="coerce").where(lambda d: d >= 10) / DRUGM.population * 1e5   # <10: never drawn
def psych_od(county):
    t = DRUGM[(DRUGM.cty == county) & (DRUGM.drug_class == "any_psychiatric_drug_class_above_excl_stimulants")]
    return t.set_index("year")["rate"].sort_index()
def filings_vs_deaths(county, parts):
    """Chart 12, two panels on one year axis. Top: county MH filings per 100k (filed in the patient's county).
    Bottom: suicide, drug overdose and psychiatric-drug overdose deaths per 100k (CDC WONDER; under 10 deaths never drawn)."""
    yrs = range(2010, 2025)
    fil = P100K.loc[county, YCOLS].astype(float).set_axis(range(2010, 2026)).loc[2010:2024]
    su, od, po = (s.loc[2010:2024] for s in (mort(county, "suicide"), mort(county, "drug_overdose"), psych_od(county)))
    if su.notna().sum() < 3 and od.notna().sum() < 3: return   # too few publishable years
    f = plt.figure(figsize=(9, 7.6), dpi=100)
    a1 = f.add_axes([0.09, 0.50, 0.86, 0.22]); a2 = f.add_axes([0.09, 0.12, 0.86, 0.31], sharex=a1)
    a1.plot(fil.index, fil.values, color=BLUE, lw=2.6, marker="o", ms=5, label="MH commitment filings")
    a2.plot(su.index, su.values, color="#555555", lw=2.2, marker="^", ms=5.5, label="Suicide")
    a2.plot(od.index, od.values, color=ORANGE, lw=2.2, marker="s", ms=5, label="Drug overdose (any intent)")
    if po.notna().sum(): a2.plot(po.index, po.values, color="#8e0b0b", lw=2.2, marker="v", ms=5.5, label="Overdose involving a psychiatric drug")
    for a, t in ((a1, "Filings per 100,000"), (a2, "Deaths per 100,000")):
        a.set_ylim(bottom=0); a.set_ylabel(t, color=MUTED); a.grid(True, color=GRID, lw=0.8); a.set_axisbelow(True)
        for sp in ("top", "right"): a.spines[sp].set_visible(False)
        a.legend(frameon=False, loc="upper left", fontsize=9.5, ncol=2)
    a2.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True)); a2.set_xlim(2009.5, 2024.5)
    opened = sorted({(OPENED[c], SITE_NAME.get(c) or NAME.get(c, c)) for c, k in COUNTY.items() if k == county and OPENED.get(c) and 2011 <= OPENED[c] <= 2024})
    for y in sorted({y for y, _ in opened}):
        for a in (a1, a2): a.axvline(y, color="#999999", ls="--", lw=1.1)
    import textwrap
    if opened:
        f.text(0.012, 0.795, "Dashed lines (Medicare certification): " + "; ".join(f"{n} ({y})" for y, n in opened),
               fontsize=8.8, color=MUTED, va="top", wrap=True)
    f.text(0.012, 0.965, f"{county} County: commitment filings vs. suicide and overdose deaths",
           fontsize=13.5, weight="bold", color=INK, va="top")
    sub = ("Top: new mental health (MH) commitment cases filed in the county. "
           "Bottom: deaths by county of residence (CDC WONDER); 'psychiatric drug' = antidepressants, antipsychotics, "
           "benzodiazepines or other sedatives on the death certificate. Years with fewer than 10 deaths are not drawn. "
           "Patients cross county lines; associations only.")
    f.text(0.012, 0.915, "\n".join(textwrap.wrap(sub, 112)), fontsize=9.6, color=MUTED, va="top")
    f.text(0.012, 0.02, SRC_MORT, fontsize=9, color="#888888")
    save(f, *parts)

# ---------- drawing helpers ----------
def fig(h=5.0, w=9.0):
    f = plt.figure(figsize=(w, h), dpi=100); return f, f.add_axes([0.07, 0.17, 0.91, 0.58])
def frame(f, ax, title, sub, src, wrap=95):
    import textwrap
    lines = textwrap.wrap(sub, wrap) if sub else []
    f.text(0.012, 0.93, title, fontsize=16 if len(title) <= 62 else 13.5, weight="bold", color=INK, va="top")
    f.text(0.012, 0.855, "\n".join(lines), fontsize=11.5, color=MUTED, va="top")
    f.text(0.012, 0.02, src, fontsize=9, color="#888888")
    ax.set_position([0.07, 0.17, 0.91, 0.62 - 0.045 * max(len(lines), 1)])
    for s in ("top", "right"): ax.spines[s].set_visible(False)
    ax.grid(True, color=GRID, lw=0.8); ax.set_axisbelow(True)
def save(f, *parts):
    p = os.path.join(OUT, *parts); os.makedirs(os.path.dirname(p), exist_ok=True)
    f.savefig(p, facecolor="white"); plt.close(f); made.append(os.path.relpath(p, OUT))
def fmt(v, kind):
    if kind == "$": return f"${v:,.0f}"
    if kind == "int": return f"{v:,.0f}"
    return f"{v:,.1f}" if abs(v) < 100 else f"{v:,.0f}"
def line(s, title, sub, src, kind="num", parts=(), extra=None, minpts=2):
    s = s.dropna()
    if len(s) < minpts: return
    f, ax = fig(); ax.plot(s.index, s.values, color=BLUE, lw=2.6, marker="o", ms=5.5, label=extra and extra[2])
    if extra is not None:
        e = extra[0].dropna(); ax.plot(e.index, e.values, color=ORANGE, lw=2.6, marker="o", ms=5.5, label=extra[1]); ax.legend(frameon=False, loc="upper left")
    ax.annotate(fmt(s.iloc[-1], kind), (s.index[-1], s.iloc[-1]), xytext=(8, 8), textcoords="offset points", fontsize=11, color=INK)
    ax.set_ylim(bottom=0); ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
    if kind == "$": ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"${v:,.0f}"))
    frame(f, ax, title, sub, src); save(f, *parts)
def yearbars(s, title, sub, src, parts):
    s = s.reindex(YEARS_2567, fill_value=0)  # all-zero years are drawn too: "none found" is a finding
    f, ax = fig(); ax.bar([str(y) for y in s.index], s.values, color=BLUE, width=0.6)
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True)); ax.grid(axis="x", visible=False)
    plt.setp(ax.get_xticklabels(), rotation=45); frame(f, ax, title, sub, src); save(f, *parts)
def hbars(items, title, sub, src, parts, kind="num", wrap=95):
    """items: list of (label, value, highlight) sorted high->low."""
    n = len(items); h = 1.6 + 0.36 * n
    f = plt.figure(figsize=(10.5, h), dpi=100); top = 1 - 1.35 / h
    import textwrap
    nsub = len(textwrap.wrap(sub, wrap)); top = 1 - (1.05 + 0.2 * nsub) / h
    left = min(0.55, 0.03 + 0.0068 * max(len(l) for l, _, _ in items))
    ax = f.add_axes([left, 0.75 / h, 0.95 - left, top - 0.75 / h])
    labels = [l for l, _, _ in items][::-1]; vals = [v for _, v, _ in items][::-1]; hl = [x for _, _, x in items][::-1]
    ax.barh(range(n), vals, color=[BLUE if x else GRAY for x in hl], height=0.65)
    ax.set_yticks(range(n)); ax.set_yticklabels(labels, fontsize=10.5)
    for t, x in zip(ax.get_yticklabels(), hl):
        if x: t.set_weight("bold"); t.set_color(INK)
    for i, v in enumerate(vals): ax.text(v, i, " " + fmt(v, kind), va="center", fontsize=10.5, color=INK)
    ax.grid(axis="y", visible=False); ax.margins(x=0.08)
    import textwrap
    f.text(0.012, 1 - 0.3 / h, title, fontsize=16, weight="bold", color=INK, va="top")
    f.text(0.012, 1 - 0.68 / h, "\n".join(textwrap.wrap(sub, wrap)), fontsize=11.5, color=MUTED, va="top")
    f.text(0.012, 0.15 / h, src, fontsize=9, color="#888888")
    for s in ("top", "right"): ax.spines[s].set_visible(False)
    f.canvas.draw(); r = f.canvas.get_renderer()   # make room for the longest label
    lw = max(t.get_window_extent(r).width for t in ax.get_yticklabels()) / f.bbox.width
    pos = ax.get_position(); ax.set_position([lw + 0.03, pos.y0, 0.95 - lw - 0.03, pos.height])
    save(f, *parts)
def short(s, n=58): return s if len(s) <= n else s[:n - 1] + "…"

# ---------- derived series ----------
def series(ccn, col, full=False):
    t = M[(M.CCN == ccn) & ~(M.partial & full)]
    return t.set_index("Year")[col].astype(float)
def partial_note(ccn):
    t = M[(M.CCN == ccn) & M.partial]
    return "; ".join(f"{r.Year} report covers {r['Days in report']} days" for _, r in t.iterrows())
def county_discharges(county, year=None):
    """Combined discharges of the county's psychiatric hospitals. For a time series, only years in which
    every one of those hospitals filed a cost report are kept, so openings don't distort the trend."""
    ccns = [c for c, k in COUNTY.items() if k == county]
    g = M[M.CCN.isin(ccns) & ~M.partial].groupby("Year")["Discharges"]
    if year is not None: return g.sum().get(year)
    n = g.count(); return g.sum()[n == M[M.CCN.isin(ccns)].CCN.nunique()]
def filings(county):
    return FIL.loc[county, YCOLS].astype(float).set_axis(range(2010, 2026))
made = []

# ---------- 1. per-hospital charts ----------
for ccn in sorted(M.CCN.unique()):
    nm = NAME[ccn]; cmhc = M[M.CCN == ccn].cmhc.any(); county = COUNTY.get(ccn)
    d = f"CCN{ccn}_" + re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9]+", "_", nm)).strip("_")
    P = lambda fn: ("by_hospital", d, fn)
    line(series(ccn, "Discharges"), f"{nm}: discharges per year", ("As reported; " + partial_note(ccn)) if partial_note(ccn) else "", SRC_COST, "int", P("01_Discharges.png"), minpts=1)
    line(series(ccn, "Average length of stay (days)"), f"{nm}: average length of stay", "Patient days ÷ discharges", SRC_COST, "num", P("02_Average_Length_of_Stay.png"))
    line(series(ccn, "Occupancy %"), f"{nm}: occupancy", "Patient days ÷ available bed days (%)", SRC_COST, "num", P("03_Occupancy.png"))
    line(series(ccn, "Medicaid share of discharges %"), f"{nm}: Medicaid share of discharges", "Medicaid (Title XIX) discharges as % of all discharges", SRC_COST, "num", P("04_Medicaid_Share_of_Discharges.png"))
    if not cmhc:
        line(series(ccn, "Net revenue per discharge"), f"{nm}: net revenue per discharge", "Net patient revenue ÷ discharges (nominal dollars)", SRC_COST, "$", P("05_Net_Revenue_per_Discharge.png"))
        line(series(ccn, "FTE per occupied bed"), f"{nm}: payroll staff per occupied bed", "Payroll FTEs ÷ average daily census (excludes contract/agency staff)", SRC_COST, "num", P("06_Staff_per_Occupied_Bed.png"))
    yearbars(COMPLAINTS.get(ccn, pd.Series(dtype=int)), f"{nm}: complaint investigations", "Federal complaint survey events per year (CMS Form 2567 records with findings)", SRC_2567, P("07_Complaint_Investigations_by_Year.png"))
    yearbars(CONDITION.get(ccn, pd.Series(dtype=int)), f"{nm}: condition-level citations", "Condition-level deficiency citations per year (CMS Form 2567)", SRC_2567, P("08_Condition-Level_Citations_by_Year.png"))
    if county in FIL.index:
        line(filings(county), f"{county} County: mental health commitment filings", "New mental health (MH) cases filed per year; 2025 provisional", SRC_COURT, "int", P("09_County_MH_Commitment_Filings.png"))
        ratio = (filings(county) / county_discharges(county) * 100).dropna()
        if len(ratio) >= 3: line(ratio, f"{county} County: commitment filings per 100 psychiatric discharges",
             "County MH filings ÷ combined discharges of its psychiatric hospitals × 100. Filings also come from general-hospital EDs and other facilities, so this is a rough ratio, not a per-hospital rate.",
             SRC_BOTH, "num", P("10_County_Filings_per_100_Psychiatric_Discharges.png"))
        line(P100K.loc[county, YCOLS].astype(float).set_axis(range(2010, 2026)), f"{county} County: commitment filings per 100,000 residents",
             "New MH cases filed per 100,000 residents; 2025 provisional", SRC_POP, "num", P("11_County_MH_Commitment_Filings_per_100k_Residents.png"))
        filings_vs_deaths(county, P("12_County_Filings_vs_Suicide_and_Overdose_Deaths_per_100k.png"))

# ---------- 2. Indiana comparison ----------
L = M[M.Year >= 2022].sort_values("Year").drop_duplicates("CCN", keep="last")
def comp(col, title, sub, fn, kind="num", no_cmhc=False):
    t = L[~L.cmhc] if no_cmhc else L
    t = t.dropna(subset=[col]).sort_values(col, ascending=False)
    hbars([(f"{r.Facility} ({r.Year})", float(r[col]), r.CCN == HILITE_CCN) for _, r in t.iterrows()], title, sub, SRC_COST, ("Indiana_comparison", fn), kind)
comp("Occupancy %", "Occupancy, Indiana psychiatric hospitals", f"Latest cost-report year (2022–2024); {HILITE} highlighted", "01_Occupancy.png")
comp("Average length of stay (days)", "Average length of stay (days)", f"Latest cost-report year; {HILITE} highlighted", "02_Average_Length_of_Stay.png")
comp("Medicaid share of discharges %", "Medicaid share of discharges (%)", f"Latest cost-report year; {HILITE} highlighted", "03_Medicaid_Share_of_Discharges.png")
comp("Net revenue per discharge", "Net patient revenue per discharge", "Latest cost-report year; excludes community mental health centers (organization-wide finances)", "04_Net_Revenue_per_Discharge.png", "$", True)
comp("FTE per occupied bed", "Payroll staff per occupied bed", "Latest cost-report year; payroll FTEs only (no contract/agency staff); excludes community MH centers", "05_Staff_per_Occupied_Bed.png", "num", True)
since = lambda s: s[s.index.get_level_values("Year") >= 2016].groupby(level="CCN").sum()
ci, cc = since(COMPLAINTS), since(CONDITION)
rows = [(f"{r.Facility}", ci.get(r.CCN, 0) / r.Beds * 100, r.CCN == HILITE_CCN) for _, r in L.iterrows() if r.Beds and r.Beds > 0]
hbars(sorted(rows, key=lambda x: -x[1]), "Federal complaint investigations per 100 beds, 2016–2026",
      f"Complaint survey events with findings ÷ beds (latest cost report) × 100; {HILITE} highlighted", SRC_2567, ("Indiana_comparison", "06_Complaint_Investigations_per_100_Beds.png"))
rows = [(f"{r.Facility}", float(cc.get(r.CCN, 0)), r.CCN == HILITE_CCN) for _, r in L.iterrows()]
hbars(sorted(rows, key=lambda x: -x[1]), "Condition-level federal citations, 2016–2026",
      f"Count of condition-level deficiency rows; {HILITE} highlighted", SRC_2567, ("Indiana_comparison", "07_Condition-Level_Citations_2016-2026.png"), "int")
rows = []
for county in sorted(set(COUNTY.values())):
    dis = county_discharges(county, 2024)
    if county in FIL.index and dis:
        hosp = ", ".join(sorted(NAME[c] for c, k in COUNTY.items() if k == county and c in NAME and not M[(M.CCN == c) & (M.Year == 2024)].empty))
        rows.append((short(f"{county} ({hosp})"), float(FIL.loc[county, "2024"]) / dis * 100, county == HOME))
hbars(sorted(rows, key=lambda x: -x[1]), "Commitment filings per 100 psychiatric discharges, by county (2024)",
      f"County MH filings ÷ combined 2024 discharges of the county's psychiatric hospitals × 100; {HOME} highlighted. Rough ratio: filings also come from general-hospital EDs and other facilities.",
      SRC_BOTH, ("Indiana_comparison", "08_County_Commitment_Filings_per_100_Psychiatric_Discharges_2024.png"), "int")
c24 = FIL.drop(index="INDIANA TOTAL")["2024"].astype(float).sort_values(ascending=False)
hbars([(c, v, c == HOME) for c, v in c24.head(20).items()], "Mental health commitment filings, top 20 counties (2024)",
      f"New MH cases filed per county; {HOME} highlighted", SRC_COURT, ("Indiana_comparison", "09_County_MH_Commitment_Filings_Top_20_2024.png"), "int")
k24 = P100K.drop(index="INDIANA TOTAL")["2024"].astype(float).sort_values(ascending=False)
hbars([(c, v, c == HOME) for c, v in k24.head(25).items()], "Commitment filings per 100,000 residents, top 25 counties (2024)",
      f"New mental health (MH) cases filed per 100,000 residents. Indiana: {P100K.loc['INDIANA TOTAL','2024']:.0f}. {HOME} highlighted.", SRC_POP,
      ("Indiana_comparison", "10_County_MH_Commitment_Filings_per_100k_Residents_Top_25_2024.png"), "int")

# ---------- 3. Tippecanoe / Sycamore Springs / River Bend ----------
S, R = (lambda col: series(HILITE_CCN, col)), (lambda col: series(RB_CCN, col))
SF, RF = (lambda col: series(HILITE_CCN, col, True)), (lambda col: series(RB_CCN, col, True))  # full-year reports only
tf = TVI["Tippecanoe_MH_filings"].astype(float)
idx = lambda s, base=2018: (s / s.get(base) * 100) if s.get(base) else s * float("nan")
def bars(s, title, sub, src, fn, kind="int"):
    s = s.dropna(); f, ax = fig(); ax.bar([str(y) for y in s.index], s.values, color=BLUE, width=0.65)
    for i, v in enumerate(s.values): ax.text(i, v, fmt(v, kind), ha="center", va="bottom", fontsize=10, color=INK)
    ax.grid(axis="x", visible=False); plt.setp(ax.get_xticklabels(), rotation=45); frame(f, ax, title, sub, src); save(f, fn)
SRC_S = f"Source: CMS Hospital Provider Cost Reports (CCN {HILITE_CCN})"; SRC_SR = f"Source: CMS Hospital Provider Cost Reports (CCN {HILITE_CCN}, {RB_CCN})"
SRC_TC = "Source: Indiana Office of Judicial Administration, trial court statistics (2025 provisional)"
bars(tf, "Mental health court filings, Tippecanoe County", "New MH (mental health) cases filed per year, 2010–2025", SRC_TC, "01_Tippecanoe_MH_filings_2010-2025.png")
line(TVI["Tippecanoe_index_2018eq100"].astype(float), "MH case filings indexed to 2018: Tippecanoe vs. Indiana", "2018 = 100", SRC_TC, "int", ("02_Indexed_Tippecanoe_vs_Indiana.png",),
     extra=(TVI["Indiana_index_2018eq100"].astype(float), "Indiana", "Tippecanoe"))
line(TVI["Tippecanoe_share_pct"].astype(float), "Tippecanoe's share of all Indiana MH filings", "Percent of statewide mental health case filings", SRC_TC, "num", ("03_Tippecanoe_share_of_Indiana_MH_filings.png",))
bars((tf / SF("Discharges") * 100).dropna(), f"County MH filings per 100 {HILITE} discharges", f"Tippecanoe MH case filings ÷ {HILITE} discharges × 100; full-year cost reports only", SRC_S + "; Indiana trial court statistics. County filings include all facilities.", "04_MH_filings_per_100_Sycamore_discharges.png")
line(SF("Discharges"), f"{HILITE} discharges vs. Tippecanoe MH court filings", "Annual counts; full-year cost reports only", SRC_S + "; Indiana trial court statistics", "int", ("05_Sycamore_discharges_vs_MH_filings.png",), extra=(tf.loc[2011:2024], "County MH filings", f"{HILITE} discharges"))
bars(SF("Medicaid discharges"), f"{HILITE} Medicaid discharges", "Medicaid (Title XIX) discharges per year, full-year cost reports; Title XIX may exclude Medicaid managed care", SRC_S, "06_Sycamore_Medicaid_discharges.png")
line(S("Average length of stay (days)"), f"{HILITE} average length of stay", "Days per discharge, as reported", SRC_S, "num", ("07_Sycamore_average_length_of_stay.png",))
line(idx(S("Net patient revenue")), f"{HILITE}: net patient revenue and discharges, indexed", "Indexed to 2018 = 100", SRC_S, "int", ("08_Sycamore_revenue_vs_discharges_indexed.png",), extra=(idx(S("Discharges")), "Discharges", "Net patient revenue"))
line(S("Occupancy %"), f"Occupancy: {HILITE} vs. River Bend", "Patient days ÷ available bed days (%), as reported", SRC_SR, "num", ("09_Occupancy_Sycamore_vs_RiverBend.png",), extra=(R("Occupancy %"), "River Bend", HILITE))
comb = SF("Discharges").add(RF("Discharges")).dropna()
line(idx(comb), "Tippecanoe psychiatric discharges vs. county MH filings, indexed", f"Indexed to 2018 = 100; {HILITE} and River Bend discharges combined", SRC_SR + "; Indiana trial court statistics", "int", ("10_Combined_discharges_vs_MH_filings_indexed.png",), extra=(idx(tf.loc[2011:2024]), "County MH filings", "Combined discharges"))
line(S("Medicaid share of discharges %"), f"Medicaid share of discharges: {HILITE} vs. River Bend", "Medicaid (Title XIX) discharges as % of all discharges; managed care may be excluded", SRC_SR, "num", ("11_Medicaid_share_Sycamore_vs_RiverBend.png",), extra=(R("Medicaid share of discharges %"), "River Bend", HILITE))
line(S("Net revenue per discharge"), "Net patient revenue per discharge", "Nominal dollars, not inflation-adjusted. River Bend is part of a nonprofit system; accounting may differ.", SRC_SR, "$", ("12_Revenue_per_discharge_Sycamore_vs_RiverBend.png",), extra=(R("Net revenue per discharge"), "River Bend", HILITE))
line(idx(S("Net patient revenue")), "Total net patient revenue, indexed to 2018", "2018 = 100", SRC_SR, "int", ("13_Net_revenue_indexed_Sycamore_vs_RiverBend.png",), extra=(idx(R("Net patient revenue")), "River Bend", HILITE))
line(S("Average length of stay (days)"), "Average length of stay (days)", "Patient days ÷ discharges, as reported", SRC_SR, "num", ("14_Length_of_stay_Sycamore_vs_RiverBend.png",), extra=(R("Average length of stay (days)"), "River Bend", HILITE))
cs, cr = COMPLAINTS.get(HILITE_CCN, pd.Series(dtype=int)).reindex(YEARS_2567, fill_value=0), COMPLAINTS.get(RB_CCN, pd.Series(dtype=int)).reindex(YEARS_2567, fill_value=0)
f, ax = fig(); x = range(len(YEARS_2567))
ax.bar([i - 0.2 for i in x], cs.values, 0.4, color=BLUE, label=HILITE); ax.bar([i + 0.2 for i in x], cr.values, 0.4, color=ORANGE, label="River Bend")
ax.set_xticks(list(x)); ax.set_xticklabels([str(y) for y in YEARS_2567], rotation=45); ax.legend(frameon=False); ax.grid(axis="x", visible=False)
ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
frame(f, ax, "Federal complaint investigations (CMS-2567), by year", "On-site complaint surveys with findings; excludes complaints closed without a federal survey", f"Source: CMS QCOR Hospital 2567s (CCN {HILITE_CCN}, {RB_CCN})"); save(f, "15_CMS_complaint_investigations_Sycamore_vs_RiverBend.png")
line(idx(S("Net patient revenue")), f"{HILITE}: net patient revenue and total salaries, indexed", "Indexed to 2018 = 100 (nominal dollars)", SRC_S, "int", ("16_Sycamore_payroll_vs_revenue.png",), extra=(idx(S("Total salaries")), "Total salaries", "Net patient revenue"))
line(S("FTE per occupied bed"), f"{HILITE} staff per occupied bed", "Payroll FTEs ÷ average daily census, as reported; excludes contract/agency staff", SRC_S, "num", ("17_Sycamore_staff_per_occupied_bed.png",))

# ---------- 4. Statewide (17_Statewide_analysis/Statewide_charts; published under Statewide overview) ----------
SW = os.path.join(DATA, "17_Statewide_analysis", "Statewide_charts")
SRC_SW = "Sources: Indiana ICOR trial court statistics; CDC WONDER (NCHS); U.S. Census. Compiled by Indiana Ward Watch. Associations only."
def save_sw(f, fn):
    os.makedirs(SW, exist_ok=True); p = os.path.join(SW, fn)
    f.savefig(p, facecolor="white"); plt.close(f); made.append(os.path.relpath(p, DATA))
_st = pd.read_csv(os.path.join(DATA, "15_Mortality_statistics/CDC_WONDER_Indiana_suicide_overdose_deaths_by_county_2011-2024.csv"), dtype={"fips": str})
_st = _st[_st.level == "state"].assign(year=lambda t: t.year.astype(int), deaths=lambda t: pd.to_numeric(t.deaths, errors="coerce"))
ST_POP = _st[_st.measure == "suicide"].set_index("year").population.astype(float)
ST = _st.pivot_table(index="year", columns="measure", values="deaths", aggfunc="first")
ST_FIL = TVI["Indiana_MH_filings"].astype(float)
OI = {"blue": "#0072B2", "vermillion": "#D55E00", "black": "#000000", "sky": "#56B4E9", "green": "#009E73", "orange": "#E69F00", "purple": "#CC79A7"}   # Okabe-Ito, colorblind-safe

BEDS_CSV = os.path.join(DATA, "17_Statewide_analysis/Hospital_openings_analysis/capacity_rule/psychiatric_beds_by_hospital_and_year.csv")
def statewide_beds(yrs, min_coverage=0.95):
    """Indiana inpatient psychiatric beds per year (state hospitals excluded), from the capacity analysis's
    hospital-year table (IDOH service reports; CMS for freestanding hospitals that do not file; 2011-2013 back-cast).
    Short gaps inside a hospital's reporting are interpolated. A year is left blank when hospitals with at least
    5% of the previous year's beds have not reported yet (e.g. the newest year, before all reports are posted)."""
    if not os.path.exists(BEDS_CSV): return pd.Series(float("nan"), index=list(yrs))
    h = pd.read_csv(BEDS_CSV, dtype={"ccn": str})
    p = h.pivot_table(index="ccn", columns="year", values="beds", aggfunc="first").interpolate(axis=1, limit_area="inside")
    out = {}
    for y in yrs:
        if y not in p.columns: out[y] = float("nan"); continue
        prev = p.get(y - 1)
        if prev is not None:
            had = prev.fillna(0); cov = had[p[y].notna()].sum() / had.sum() if had.sum() else 1
            if cov < min_coverage: out[y] = float("nan"); continue
        out[y] = p[y].sum()
    return pd.Series(out)

def statewide_growth(base=2011, last=2024):
    """Indiana rates per 100,000, each indexed to base year = 100."""
    yrs = range(base, last + 1)
    BEDS = statewide_beds(yrs)
    ser = {"MH commitment filings": (ST_FIL / ST_POP * 1e5, OI["blue"], "o", "-"),
           "Psychiatric beds": (BEDS / ST_POP * 1e5, OI["sky"], "D", "--"),
           "Drug overdose deaths": (ST.drug_overdose / ST_POP * 1e5, OI["vermillion"], "s", "-"),
           "Suicide deaths": (ST.suicide / ST_POP * 1e5, OI["black"], "^", "-")}
    f, ax = fig(5.4)
    for lab, (r, c, mk, ls) in ser.items():
        r = r.reindex(yrs); i = r / r.loc[base] * 100
        if i.notna().sum() < 2: continue
        ax.plot(i.index, i.values, color=c, lw=2.6, ls=ls, marker=mk, ms=5.5, label=lab)
        ly = i.last_valid_index()
        ax.annotate(f"{i.loc[ly]:.0f}  ({r.loc[base]:.0f}→{r.loc[ly]:.0f} per 100k{'' if ly == last else f', {ly}'})",
                    (ly, i.loc[ly]), xytext=(6, -4), textcoords="offset points", fontsize=9.5, color=c)
    ax.axhline(100, color="#999999", lw=1, ls=":")
    ax.set_xlim(base - 0.5, last + 4.2); ax.set_ylim(bottom=0); ax.legend(frameon=False, loc="upper left")
    ax.set_xticks(range(base + 1, last + 1, 2)); ax.spines["bottom"].set_bounds(base - 0.5, last + 0.5)
    lb = BEDS.last_valid_index()
    frame(f, ax, f"Indiana: commitment filings and psychiatric beds vs. suicide and overdose deaths, {base}–{last}",
          f"Rates per 100,000 residents, indexed to {base} = 100. Labels show the actual rates. Psychiatric beds exclude state hospitals; "
          f"2011–2013 are estimated from CMS start dates{'' if lb is None or lb == last else f'; {lb + 1}–{last} not shown until all hospitals have reported'}.",
          SRC_SW.replace("U.S. Census.", "U.S. Census; IDOH hospital service reports; CMS Provider of Services."))
    save_sw(f, f"01_Indiana_growth_filings_vs_deaths_indexed_{base}-{last}.png")
    # data behind the chart (also read by the Statewide overview key figures panel)
    t = pd.DataFrame({"Year": list(yrs), "Population": ST_POP.reindex(yrs).astype(int).values,
                      "MH_filings": ST_FIL.reindex(yrs).astype(int).values,
                      "Suicide_deaths": ST.suicide.reindex(yrs).astype(int).values,
                      "Drug_overdose_deaths": ST.drug_overdose.reindex(yrs).astype(int).values})
    t["Psychiatric_beds"] = BEDS.reindex(yrs).round().values
    for c in ("MH_filings", "Suicide_deaths", "Drug_overdose_deaths", "Psychiatric_beds"):
        t[c + "_per_100k"] = (t[c] / t.Population * 1e5).round(1)
    t["Psychiatric_beds"] = t["Psychiatric_beds"].astype("Int64")
    t.to_csv(os.path.join(SW, f"Indiana_filings_suicide_overdose_per_100k_{base}-{last}.csv"), index=False)

def _betacf(a, b, x):
    import math
    qab, qap, qam, c, d = a + b, a + 1, a - 1, 1.0, 1 - (a + b) * x / (a + 1)
    d = 1 / (d if abs(d) > 1e-30 else 1e-30); h = d
    for m in range(1, 300):
        m2 = 2 * m; aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > 1e-30 else 1e-30); c = 1 + aa / c if abs(1 + aa / c) > 1e-30 else 1e-30; h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d; d = 1 / (d if abs(d) > 1e-30 else 1e-30); c = 1 + aa / c if abs(1 + aa / c) > 1e-30 else 1e-30; de = d * c; h *= de
        if abs(de - 1) < 1e-12: break
    return h
def t_p(t, df):
    """Two-sided p-value of Student's t (regularized incomplete beta)."""
    import math
    x = df / (df + t * t); a, b = df / 2, 0.5
    lb = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x) if 0 < x < 1 else None
    if lb is None: return 1.0 if t == 0 else 0.0
    bt = math.exp(lb)
    return bt * _betacf(a, b, x) / a if x < (a + 1) / (a + b + 2) else 1 - bt * _betacf(b, a, 1 - x) / b
def t_crit(df, alpha=0.05):
    lo, hi = 0.0, 50.0
    for _ in range(100):
        mid = (lo + hi) / 2; lo, hi = (mid, hi) if t_p(mid, df) > alpha else (lo, mid)
    return (lo + hi) / 2
def ols(x, y):
    """Simple linear regression y = a + b x: n, r, r2, slope, 95% CI of slope, p (t test), intercept."""
    import numpy as np, math
    x, y = np.asarray(x, float), np.asarray(y, float); n = len(x)
    b, a = np.polyfit(x, y, 1); res = y - (a + b * x)
    se = math.sqrt((res ** 2).sum() / (n - 2) / ((x - x.mean()) ** 2).sum()); r = float(np.corrcoef(x, y)[0, 1]); tc = t_crit(n - 2)
    return {"n": n, "r": r, "r2": r * r, "slope": b, "slope_lo95": b - tc * se, "slope_hi95": b + tc * se, "p": t_p(b / se, n - 2), "intercept": a}

def county_scatter(y0=2018, y1=2024, label=("Tippecanoe", "Vigo", "Marion", "Lake", "Wayne", "Delaware", "St. Joseph")):
    """One dot per county: average filings per 100k vs. deaths per 100k (deaths pooled over the years).
    Only counties with every year at 10+ deaths are drawn (CDC suppresses 0-9; suppressed cells are never filled in)."""
    yrs = [str(y) for y in range(y0, y1 + 1)]; n = len(yrs)
    fil = P100K.drop(index="INDIANA TOTAL", errors="ignore")[yrs].astype(float).mean(axis=1)
    m = MORT[MORT.year.astype(int).between(y0, y1)].assign(d=lambda t: pd.to_numeric(t.deaths, errors="coerce"))
    f = plt.figure(figsize=(11, 6), dpi=100); keep = {}; regs = []
    for k, (meas, lab, c) in enumerate((("suicide", "Suicide deaths per 100,000", OI["black"]),
                                        ("drug_overdose", "Drug overdose deaths per 100,000", OI["vermillion"]))):
        g = m[m.measure == meas].groupby("cty").agg(d=("d", "sum"), ok=("d", "count"), pop=("population", "sum"))
        g = g[g.ok == n]; g["rate"] = g.d / g["pop"] * 1e5
        j = g.join(fil.rename("fil"), how="inner").dropna(subset=["rate", "fil"])
        keep[meas] = j.rate
        fit = ols(j.fil, j.rate); r = fit["r"]
        regs.append({"Deaths": meas, "Counties": "all shown", **fit})
        jv = j.drop(index="Vigo", errors="ignore")
        if len(jv) < len(j): regs.append({"Deaths": meas, "Counties": "excluding Vigo", **ols(jv.fil, jv.rate)})
        ax = f.add_axes([0.07 + 0.49 * k, 0.12, 0.42, 0.64])
        xs = [0, j.fil.max() * 1.03]; ax.plot(xs, [fit["intercept"] + fit["slope"] * v for v in xs], color=c, lw=1.4, ls="--", alpha=0.8)
        ax.scatter(j.fil, j.rate, s=46, color=c, alpha=0.6, edgecolor="white", lw=0.8, marker="^" if meas == "suicide" else "s")
        if HOME in j.index: ax.scatter([j.fil[HOME]], [j.rate[HOME]], s=90, facecolor="none", edgecolor=OI["blue"], lw=2)
        st = ST.loc[y0:y1, meas].sum() / ST_POP.loc[y0:y1].sum() * 1e5; sf = (ST_FIL.loc[y0:y1] / ST_POP.loc[y0:y1] * 1e5).mean()
        ax.axhline(st, color="#999999", ls=":", lw=1); ax.axvline(sf, color="#999999", ls=":", lw=1)
        for cty, row in j.iterrows():
            if cty in label:
                ax.annotate(cty, (row.fil, row.rate), xytext=(5, 4), textcoords="offset points", fontsize=9,
                            color=OI["blue"] if cty == HOME else INK, weight="bold" if cty == HOME else "normal")
        ax.set_xlabel("MH commitment filings per 100,000 (yearly average)", fontsize=10.5); ax.set_ylabel(lab, fontsize=10.5)
        ax.set_xlim(left=0); ax.set_ylim(bottom=0)
        pv = f"{fit['p']:.2f}" if fit["p"] >= 0.01 else "<0.01"
        ax.set_title(f"{'Suicide' if meas == 'suicide' else 'Drug overdose'}: r = {r:+.2f}, r² = {fit['r2']:.2f}, p = {pv} ({len(j)} counties)", fontsize=10.5, color=INK, loc="left")
        for sp in ("top", "right"): ax.spines[sp].set_visible(False)
        ax.grid(True, color=GRID, lw=0.8); ax.set_axisbelow(True)
    import textwrap
    f.text(0.012, 0.965, f"Indiana counties: commitment filing rates vs. death rates, {y0}–{y1}", fontsize=15, weight="bold", color=INK, va="top")
    sub = (f"Each dot is a county ({y0}–{y1} averages). Dashed line: linear regression. r = correlation; r² = share of the "
           "difference between counties explained; p = chance of a slope this large if there were none. Dotted lines: Indiana. "
           "Counties with too few deaths for CDC to report are not shown.")
    f.text(0.012, 0.905, "\n".join(textwrap.wrap(sub, 135)), fontsize=10, color=MUTED, va="top")
    f.text(0.012, 0.02, SRC_SW, fontsize=9, color="#888888")
    save_sw(f, f"02_County_filings_vs_suicide_and_overdose_rates_{y0}-{y1}.png")
    # data behind the chart: counties with every year reportable for at least one death measure (blank = not shown for that measure)
    t = pd.DataFrame({"MH_filings_per_100k_avg": fil.round(2)}).join(pd.DataFrame({
        "Suicide_deaths_per_100k": keep["suicide"], "Drug_overdose_deaths_per_100k": keep["drug_overdose"]}).round(2), how="inner")
    t.index.name = "County"; t.sort_index().to_csv(os.path.join(SW, f"County_filings_vs_death_rates_{y0}-{y1}.csv"))
    R = pd.DataFrame(regs).rename(columns={"n": "N_counties"})
    R["Deaths"] = R.Deaths.map({"suicide": "Suicide", "drug_overdose": "Drug overdose"})
    R = R.rename(columns={"slope": "Slope_deaths_per_100k_per_100_more_filings_per_100k", "slope_lo95": "Slope_lo95", "slope_hi95": "Slope_hi95"})
    for k in ("Slope_deaths_per_100k_per_100_more_filings_per_100k", "Slope_lo95", "Slope_hi95"): R[k] = R[k] * 100
    R = R.drop(columns="intercept").round({"r": 3, "r2": 3, "p": 3, "Slope_deaths_per_100k_per_100_more_filings_per_100k": 2, "Slope_lo95": 2, "Slope_hi95": 2})
    R.to_csv(os.path.join(SW, f"County_filings_vs_death_rates_regression_{y0}-{y1}.csv"), index=False)

def psych_drug_classes():
    d = pd.read_csv(os.path.join(DATA, "15_Mortality_statistics/CDC_WONDER_Indiana_overdose_deaths_by_psychiatric_drug_class_2011-2024.csv"), dtype={"fips": str})
    d = d[(d.level == "state") & d.year_or_period.astype(str).str.fullmatch(r"\d{4}")].assign(year=lambda t: t.year_or_period.astype(int))
    d["deaths"] = pd.to_numeric(d.deaths, errors="coerce").where(lambda v: v >= 10)   # suppressed / <10 never drawn
    t = d.pivot_table(index="year", columns="drug_class", values="deaths", aggfunc="first")
    f, ax = fig(5.8)
    for col, lab, c, lw, mk, ls in (("any_psychiatric_drug_class_above_excl_stimulants", "Any of these psychiatric drugs (total)", OI["black"], 2.8, "o", "-"),
                            ("benzodiazepines", "Benzodiazepines", OI["vermillion"], 2.2, "s", "-"),
                            ("other_sedative_hypnotics", "Other sedatives / hypnotics", OI["purple"], 2.2, "D", "--"),
                            ("antidepressants", "Antidepressants", OI["blue"], 2.2, "^", "-"),
                            ("antipsychotics", "Antipsychotics", OI["green"], 2.2, "v", "--")):
        s = t[col]; ax.plot(s.index, s.values, color=c, lw=lw, ls=ls, marker=mk, ms=5, label=lab)
        ax.annotate(f"{s.iloc[-1]:.0f}", (s.index[-1], s.iloc[-1]), xytext=(6, -4), textcoords="offset points", fontsize=9.5, color=c)
    ax.set_ylim(bottom=0); ax.set_xlim(2010.5, 2024.9); ax.legend(frameon=False, loc="upper left", fontsize=10)
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
    stim = t["psychostimulants_incl_methamphetamine"]
    frame(f, ax, "Indiana overdose deaths involving psychiatric drugs, by drug class, 2011–2024",
          "Deaths per year with the drug class anywhere on the death certificate. A death can count in more than one class. "
          f"Not shown: stimulants, mostly methamphetamine ({stim.loc[2011]:.0f} in 2011, {stim.max():.0f} in {int(stim.idxmax())}, {stim.loc[2024]:.0f} in 2024).",
          "Source: CDC WONDER (NCHS) multiple cause of death. Compiled by Indiana Ward Watch.", wrap=105)
    save_sw(f, "03_Indiana_psychiatric_drug_overdose_deaths_by_class_2011-2024.png")

statewide_growth(); county_scatter(); psych_drug_classes()

print(f"{len(made)} charts written to {OUT} (statewide charts: {SW})")
