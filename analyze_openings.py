"""Did new psychiatric hospitals change county outcomes?  Event study and interrupted time series.

Usage:
  python3 analyze_openings.py [DATASET_DIR] --outcome filings                 # MH commitment filings (no suppression)
  python3 analyze_openings.py [DATASET_DIR] --outcome suicide --plan-approved # death outcomes: only after the analysis plan is signed off
  python3 analyze_openings.py [DATASET_DIR] --outcome drug_overdose --plan-approved
  python3 analyze_openings.py --selftest                                       # simulated data with a known effect; no files read

Writes DATASET_DIR/17_Statewide_analysis/Hospital_openings_analysis/<variant>/ (kept off the site until the plan is
approved and results are released; then published on the Statewide overview page, see HANDOFF.md):
  event_study_<outcome>.csv / .png   stacked event study, all opening cohorts
  event_study_<outcome>_county_trends.*   same, allowing each county its own linear trend (use when pre-trends fail)
  its_<outcome>.csv                   interrupted time series vs. rest of Indiana, for each treated county
  filings_or_hospital_<outcome>.csv   death outcomes only: commitment filings (lagged) and a new hospital in one model
  filings_surge_counties.csv          counties without a new hospital whose filings surged (rule in surge_years)
  surge_study_<outcome>*.csv / .png   death outcomes only: event study around those surges
  vs_pooled_controls_<outcome>_*.csv  death outcomes only, PRIMARY: each treated county vs. the pooled total of the
                                      82 counties with no new psychiatric hospital (no suppression), plus pooled estimate

Design (see the analysis plan):
  Treatment   a county's first new psychiatric hospital certified by Medicare in 2012-2023
              (CMS Provider of Services file; county from facilities.json).
  Controls    counties with no new psychiatric hospital in 2011-2024 (existing hospitals allowed; --strict-controls
              keeps only counties that never had one).
  Event study "stacked" difference-in-differences: one sub-panel per opening year (that cohort + controls,
              years -4..+5 around opening), county-by-stack and year-by-stack fixed effects, Poisson with a
              log-population offset, event-time dummies (reference year -1), standard errors clustered by county.
              Leads (-4..-2) test for pre-existing divergence; the post effect is the mean of years 0..+5.
  ITS         one treated county vs. the rest of Indiana: group-specific level and trend, plus a level change
              and a trend change at opening for the treated county only (Poisson, log-population offset).
  Suppression CDC WONDER hides counts of 0-9. County-years with a suppressed outcome are dropped, so death
              outcomes rely mostly on larger counties. The rest-of-Indiana series is the state total minus the
              treated county (a large aggregate, never a single suppressed cell). Nothing here publishes a count under 10.
Only numpy, pandas and matplotlib are needed.
"""
import glob, json, math, os, re, sys, warnings
# numpy on macOS (Accelerate BLAS) prints spurious "divide by zero/overflow/invalid value encountered in matmul" warnings;
# results are identical on other platforms (checked Dec 16, 2026), so only those messages are silenced.
warnings.filterwarnings("ignore", message=r".*encountered in matmul", category=RuntimeWarning)
import numpy as np
import pandas as pd

WINDOW = (-4, 5)
FIRST, LAST = 2011, 2024
DEATH_FIRST = 2007      # CDC deaths go back further than court filings (2010): the pooled death models use 2007 on, so
                        # counties whose capacity rose in 2012 have the plan's four years before the opening
OPEN_FROM, OPEN_TO = 2012, 2023
DEATHS = ("suicide", "drug_overdose")


# ---------------- Poisson regression with cluster-robust errors (numpy only) ----------------
def poisson_fit(y, X, offset, clusters, iters=100, tol=1e-10):
    """Poisson GLM by iteratively reweighted least squares. Returns (beta, cluster-robust covariance)."""
    y, X, offset = np.asarray(y, float), np.asarray(X, float), np.asarray(offset, float)
    beta = np.zeros(X.shape[1]); beta[0] = np.log(max(y.sum(), 1) / np.exp(offset).sum())
    for _ in range(iters):
        eta = X @ beta + offset; mu = np.exp(eta)
        z = eta - offset + (y - mu) / mu
        W = mu
        XtW = X.T * W
        new = np.linalg.lstsq(XtW @ X, XtW @ z, rcond=None)[0]
        if np.max(np.abs(new - beta)) < tol: beta = new; break
        beta = new
    mu = np.exp(X @ beta + offset)
    bread = np.linalg.pinv((X.T * mu) @ X)
    meat = np.zeros((X.shape[1], X.shape[1]))
    cl = pd.factorize(np.asarray(clusters))[0]; G = cl.max() + 1
    for g in range(G):
        idx = cl == g; s = X[idx].T @ (y[idx] - mu[idx]); meat += np.outer(s, s)
    k = X.shape[1]; n = len(y)
    adj = G / (G - 1) * (n - 1) / max(n - k, 1)   # small-sample correction (as in Stata)
    return beta, adj * bread @ meat @ bread

def dummies(values, prefix, drop_first=True):
    d = pd.get_dummies(pd.Series(values).astype(str), prefix=prefix, drop_first=drop_first, dtype=float)
    return d.reset_index(drop=True)


# ---------------- data ----------------
def county_key(s): return re.sub(r"\s+County$", "", str(s)).strip()

def canon(s):
    """Name-spelling-proof key: 'LaPorte' = 'La Porte County' = 'laporte'; 'DeKalb' = 'De Kalb'."""
    return re.sub(r"[^a-z]", "", county_key(s).lower())

def load(data, repo):
    """Long panel: county, year, outcome columns (filings, suicide, drug_overdose), population; plus treatment years."""
    ct = os.path.join(data, "03_Court_statistics")
    fil = pd.read_csv(os.path.join(ct, "MH_case_filings_by_county_2010-2025.csv")).set_index("County")
    fil.columns = [re.sub(r"\D", "", c) for c in fil.columns]
    pop = pd.read_csv(os.path.join(ct, "County_population_estimates_2010-2025_Census.csv")).set_index("County")
    pop.columns = [re.sub(r"\D", "", c) for c in pop.columns]
    rows = []
    for c in fil.index:
        if c not in pop.index or re.search(r"total|indiana", str(c), re.I): continue   # state total row is not a county
        for y in range(FIRST, LAST + 1):
            rows.append({"county": c, "year": y, "filings": float(fil.loc[c, str(y)]), "population": float(pop.loc[c, str(y)])})
    P = pd.DataFrame(rows)
    m = pd.read_csv(os.path.join(data, "15_Mortality_statistics/CDC_WONDER_Indiana_suicide_overdose_deaths_by_county_2011-2024.csv"), dtype={"fips": str})
    m["deaths"] = pd.to_numeric(m["deaths"], errors="coerce")
    names = {canon(c): c for c in P.county.unique()}
    cty = m[m.level == "county"].assign(county=lambda t: t.name.map(lambda n: names.get(canon(n), county_key(n))))
    for meas in DEATHS:
        P = P.merge(cty[cty.measure == meas][["county", "year", "deaths"]].rename(columns={"deaths": meas}), on=["county", "year"], how="left")
    state = m[m.level == "state"].pivot(index="year", columns="measure", values="deaths")
    state_pop = m[(m.level == "state") & (m.measure == "suicide")].set_index("year")["population"].astype(float)
    return P, state, state_pop, treatment_years(data, repo, names, units=not FREESTANDING_ONLY)

UNITS_CSV = "11_Ownership_records/IN_general_hospital_psychiatric_units_CMS_POS_2023-12.csv"
FREESTANDING_ONLY = "--freestanding-only" in sys.argv          # sensitivity: original definition (hospitals only)
NO_CLOSURE_CONTROLS = "--exclude-unit-closure-controls" in sys.argv   # sensitivity: drop controls whose units closed

def unit_closure_counties(data, names):
    """Counties where a general-hospital psychiatric unit closed in FIRST..LAST (CMS POS)."""
    u = pd.read_csv(os.path.join(data, UNITS_CSV), dtype=str).fillna("")
    yrs = u.Psych_unit_termination_date.str[:4]
    return {names.get(canon(c), c) for c, y in zip(u.County, yrs) if y and FIRST <= int(y) <= LAST}

def treatment_years(data, repo, names=None, units=True):
    """county -> (first year of new psychiatric capacity in OPEN_FROM..OPEN_TO, list of hospitals/units with years).
    New capacity (the analysis plan, amended Dec 15, 2026): a new freestanding psychiatric hospital (Medicare
    certification) or, unless units=False, a new general-hospital psychiatric unit (CMS POS unit effective date)."""
    names = names or {}
    fac = json.load(open(os.path.join(repo, "facilities.json")))["facilities"]
    county = {c: names.get(canon(f["county"]), f["county"]) for f in fac for c in (f.get("ccn"), f.get("former_ccn"))
              if c and f.get("county") and not f.get("exclude_from_openings")}   # state hospitals: see facilities.json
    name = {f["ccn"]: f.get("name", f["ccn"]) for f in fac if f.get("ccn")}
    pos = pd.read_csv(os.path.join(data, "11_Ownership_records/IN_psychiatric_hospitals_Medicare_participation_dates_CMS_POS_2023-12.csv"), dtype={"CCN": str})
    out = {}
    for r in pos.itertuples():
        if r.CCN == "150173": continue   # IU Health Arnett is a general hospital (ED), not a psychiatric hospital
        c = county.get(r.CCN); y = int(str(r.Original_Medicare_participation_date)[:4])
        if not c: continue
        out.setdefault(c, {"first_new": None, "hospitals": [], "ever": True})
        out[c]["hospitals"].append((name.get(r.CCN, r.CCN), y))
        if OPEN_FROM <= y <= OPEN_TO and (out[c]["first_new"] is None or y < out[c]["first_new"]):
            out[c]["first_new"] = y
    if units and os.path.exists(os.path.join(data, UNITS_CSV)):
        u = pd.read_csv(os.path.join(data, UNITS_CSV), dtype=str).fillna("")
        for r in u.itertuples():
            if not r.Psych_unit_effective_date: continue
            c = names.get(canon(r.County), r.County); y = int(r.Psych_unit_effective_date[:4])
            out.setdefault(c, {"first_new": None, "hospitals": [], "ever": True})
            out[c]["hospitals"].append((r.Hospital_name_in_POS + " (psychiatric unit)", y))
            if OPEN_FROM <= y <= OPEN_TO and (out[c]["first_new"] is None or y < out[c]["first_new"]):
                out[c]["first_new"] = y
    return out


# ---------------- capacity rule (the analysis plan, "Psychiatric inpatient capacity", draft Dec 16, 2026) ----------------
CAPACITY_RULE = "--capacity-rule" in sys.argv                 # treatment from yearly psychiatric beds, not CMS dates
NO_LOSS_CONTROLS = "--exclude-capacity-loss-controls" in sys.argv
MIN_BEDS = 10            # a rise (or loss) counts if >= MIN_BEDS over the year before, still >= MIN_BEDS the year after
SERVICE_GLOB = "11_Ownership_records/IDOH_hospital_service_reports_psychiatric_lines_*.csv"
FIRST_SR = 2014          # first year IDOH posts service reports


def hospital_beds(sr):
    """One row per (ccn, year): psychiatric beds from the IDOH service report. A one-year value that differs by
    MIN_BEDS or more from both neighbours, when the neighbours agree, is treated as a reporting error.
    Beds = set-up beds; if 0 but psychiatric patient days > 0, average daily census (patient days / 365).
    Gaps: a missing report, or a 0 between two non-zero years, is a reporting gap, filled from the year before
    when the years on both sides agree within MIN_BEDS, otherwise left missing (flag 'gap')."""
    num = lambda c: pd.to_numeric(sr.get(c), errors="coerce").fillna(0)
    t = sr.assign(year=pd.to_numeric(sr["year"], errors="coerce").fillna(pd.to_numeric(sr["report_page_year"], errors="coerce")).astype(int),
                  beds=num("psychiatric_beds"), days=num("psychiatric_patient_days"))
    t["beds_used"] = np.where(t.beds > 0, t.beds, np.round(t.days / 365))
    if "blank_report" in t:                                   # a form with every line 0 says nothing about beds
        t.loc[t.blank_report.fillna("").astype(str).str.lower() == "yes", "beds_used"] = np.nan
    t = t.sort_values("days").groupby(["ccn", "year"], as_index=False).last()          # duplicate filings: keep the fuller one
    rows = []
    for ccn, g in t.groupby("ccn"):
        v = g.set_index("year")["beds_used"]
        years = range(int(v.index.min()), int(v.index.max()) + 1)
        for y in years:
            b, flag = v.get(y, np.nan), ""
            prev, nxt = v.get(y - 1, np.nan), v.get(y + 1, np.nan)
            if (np.isnan(b) or b == 0) and prev > 0 and nxt > 0:
                b, flag = (prev, "gap filled") if abs(prev - nxt) < MIN_BEDS else (np.nan, "gap")
            elif not np.isnan(b) and prev == prev and nxt == nxt and abs(prev - nxt) < MIN_BEDS and min(abs(b - prev), abs(b - nxt)) >= MIN_BEDS:
                b, flag = prev, "one-year blip replaced"          # e.g. 11, 1, 11 beds: a typo, not a closure and reopening
            rows.append({"ccn": ccn, "year": y, "beds": b, "flag": flag, "hospital": g.hospital.iloc[-1], "county": g.county.iloc[-1]})
    return pd.DataFrame(rows)


def capacity_panel(data, repo, names):
    """County-year psychiatric beds, FIRST..LAST, and the hospital-year table it is built from.
    Sources: IDOH service reports (every hospital that files them, 2014 on); CMS POS for psychiatric hospitals that
    do not file (beds from certification year to termination year); state hospitals excluded (statewide catchment).
    Before 2014: the 2014 level minus anything CMS dates as starting after that year (unit effective dates,
    hospital certification), i.e. CMS dates back-cast the first years."""
    fs = sorted(glob.glob(os.path.join(data, SERVICE_GLOB)))
    if not fs: sys.exit("No IDOH service report file yet: run fetch_idoh_service_reports.py")
    sr = pd.read_csv(fs[-1], dtype={"ccn": str}).fillna({"county": ""})
    fac = json.load(open(os.path.join(repo, "facilities.json")))["facilities"]
    state = {f["ccn"] for f in fac if f.get("ccn") and f.get("exclude_from_openings")}
    fcounty = {c: f["county"] for f in fac for c in (f.get("ccn"), f.get("former_ccn")) if c and f.get("county")}
    import gzip
    posf = os.path.join(data, "_raw_data", "cms_pos", "2023-12_IN_hospitals.json.gz")
    if os.path.exists(posf):          # county from CMS (FIPS), not the free-text county typed into the report
        m = pd.read_csv(os.path.join(data, "15_Mortality_statistics/CDC_WONDER_Indiana_suicide_overdose_deaths_by_county_2011-2024.csv"), dtype={"fips": str})
        fips = dict(zip(m[m.level == "county"].fips.str[-3:], m[m.level == "county"].name))
        cc = {r["PRVDR_NUM"]: fips.get(str(r.get("FIPS_CNTY_CD", "")).zfill(3), "") for r in json.load(gzip.open(posf))}
        sr["county"] = [cc.get(c) or t for c, t in zip(sr.ccn, sr.county)]
    H = hospital_beds(sr[~sr.ccn.isin(state)])
    H["source"] = "IDOH service report"
    pos = pd.read_csv(os.path.join(data, "11_Ownership_records/IN_psychiatric_hospitals_Medicare_participation_dates_CMS_POS_2023-12.csv"), dtype={"CCN": str})
    extra = []
    for r in pos.itertuples():
        if r.CCN in state or r.CCN == "150173" or r.CCN in set(H.ccn) or r.CCN not in fcounty: continue
        y0 = int(str(r.Original_Medicare_participation_date)[:4])
        y1 = int(str(r.Termination_or_expiration_date)[:4]) if str(r.Termination_or_expiration_date)[:4].isdigit() else LAST + 1
        for y in range(max(y0, FIRST), min(y1, LAST + 1)):
            extra.append({"ccn": r.CCN, "year": y, "beds": float(r.Beds or 0), "flag": "", "hospital": r.Facility_name_in_POS,
                          "county": fcounty[r.CCN], "source": "CMS POS (no service report)"})
    H = pd.concat([H, pd.DataFrame(extra)], ignore_index=True)
    H["county"] = H.county.map(lambda c: names.get(canon(c), county_key(c)) if c else "")
    # back-cast 2011-2013 from the 2014 level using CMS start dates
    starts = {}
    for r in pos.itertuples():
        starts[r.CCN] = int(str(r.Original_Medicare_participation_date)[:4])
    if os.path.exists(os.path.join(data, UNITS_CSV)):
        for r in pd.read_csv(os.path.join(data, UNITS_CSV), dtype=str).fillna("").itertuples():
            if r.Psych_unit_effective_date: starts[r.CCN] = int(r.Psych_unit_effective_date[:4])
    back = []
    for r in H[(H.year == FIRST_SR) & (H.source == "IDOH service report")].itertuples():
        for y in range(FIRST, FIRST_SR):
            back.append({**r._asdict(), "year": y, "beds": r.beds if starts.get(r.ccn, 0) <= y else 0.0,
                         "flag": "back-cast from 2014 + CMS start date", "source": "IDOH service report (back-cast)"})
    H = pd.concat([H, pd.DataFrame(back).drop(columns=["Index"], errors="ignore")], ignore_index=True)
    H = H[(H.year >= FIRST) & (H.year <= LAST) & (H.county != "")]
    C = H.groupby(["county", "year"], as_index=False).agg(beds=("beds", lambda b: b.sum(min_count=1)),
                                                           missing=("beds", lambda b: int(b.isna().sum())))
    return C, H


def capacity_events(C, min_beds=MIN_BEDS):
    """county -> (first rise year, first loss year). Rise: beds up >= min_beds over the year before and still up the
    year after. Loss: down >= min_beds from a level held two years, and still down the year after.
    Years with missing data never count."""
    out = {}
    for c, g in C.groupby("county"):
        b = g.set_index("year")["beds"].where(g.set_index("year")["missing"] == 0)
        rise = loss = None
        for y in range(OPEN_FROM, OPEN_TO + 1):
            p, now, nxt = b.get(y - 1, np.nan), b.get(y, np.nan), b.get(y + 1, np.nan)
            if np.isnan(p) or np.isnan(now) or np.isnan(nxt): continue
            if rise is None and now - p >= min_beds and nxt - p >= min_beds: rise = y
            p2 = b.get(y - 2, p)                     # a loss needs the higher level held 2 years (a one-year spike is not capacity)
            if loss is None and p - now >= min_beds and p - nxt >= min_beds and (np.isnan(p2) or p2 - now >= min_beds): loss = y
        out[c] = (rise, loss)
    return out


def capacity_treatment(data, repo, names, out_dir=None):
    """Same shape as treatment_years(): county -> {first_new, hospitals, ever}; plus the set of capacity-loss counties."""
    C, H = capacity_panel(data, repo, names)
    if out_dir:
        C.to_csv(os.path.join(out_dir, "psychiatric_beds_by_county_and_year.csv"), index=False)
        H.sort_values(["county", "ccn", "year"]).to_csv(os.path.join(out_dir, "psychiatric_beds_by_hospital_and_year.csv"), index=False)
    ev = capacity_events(C)
    treat = {}
    for c, (rise, loss) in ev.items():
        hosp = sorted({(str(h), int(y)) for h, y, b in zip(H[H.county == c].hospital, H[H.county == c].year, H[H.county == c].beds) if b and y == (rise or 0)})
        treat[c] = {"first_new": rise, "hospitals": hosp, "ever": bool((C[C.county == c].beds > 0).any())}
    return treat, {c for c, (r, l) in ev.items() if l and not r}


def selftest_capacity():
    C = pd.DataFrame([{"county": c, "year": y, "beds": b, "missing": 0} for c, seq in {
        "Rise": [0, 0, 0, 20, 22, 22], "Blip": [10, 10, 25, 10, 10, 10], "Loss": [30, 30, 30, 5, 5, 5], "Small": [10, 15, 18, 18, 18, 18]
    }.items() for y, b in zip(range(2011, 2017), seq)])
    ev = capacity_events(C)
    assert ev["Rise"] == (2014, None) and ev["Blip"] == (None, None) and ev["Loss"] == (None, 2014) and ev["Small"] == (None, None), ev
    sr = pd.DataFrame({"ccn": ["150001"] * 5, "year": [2014, 2015, 2016, 2017, 2018], "report_page_year": [2014] * 5,
                       "psychiatric_beds": [20, 0, 20, 0, 0], "psychiatric_patient_days": [7000, 0, 7000, 3650, 0],
                       "hospital": ["H"] * 5, "county": ["X"] * 5})
    b = hospital_beds(sr).set_index("year")["beds"]
    assert b[2015] == 20 and b[2017] == 10 and b[2018] == 0, b      # gap filled; patient days used when beds are 0
    sr2 = sr.assign(psychiatric_beds=[11, 1, 11, 11, 11], psychiatric_patient_days=[1] * 5)
    assert hospital_beds(sr2).set_index("year")["beds"][2015] == 11       # one-year blip
    print("capacity rule: rise, blip, loss, small change, gap filling and patient-day fallback ok")

# ---------------- stacked event study ----------------
def stack(P, outcome, treat, strict=False, exclude=()):
    """One sub-panel per cohort: treated counties of that cohort + clean controls, years in the window."""
    cohorts = sorted({v["first_new"] for v in treat.values() if v["first_new"]})
    never = [c for c in P.county.unique() if not (treat.get(c, {}).get("first_new")) and c not in exclude]
    if strict: never = [c for c in never if c not in treat]
    parts = []
    for g in cohorts:
        lo, hi = g + WINDOW[0], g + WINDOW[1]
        if lo < FIRST or hi > LAST:   # trim the window to the data rather than dropping the cohort
            lo, hi = max(lo, FIRST), min(hi, LAST)
        tc = [c for c, v in treat.items() if v["first_new"] == g]
        sub = P[P.county.isin(tc + never) & P.year.between(lo, hi)].copy()
        sub["treated"] = sub.county.isin(tc).astype(int); sub["rel"] = np.where(sub.treated == 1, sub.year - g, np.nan)
        sub["cohort"] = g
        # drop counties with any missing (suppressed) outcome in this window: keeps each county's series complete
        bad = sub[sub[outcome].isna()].county.unique(); sub = sub[~sub.county.isin(bad)]
        if sub.treated.sum() == 0: continue
        parts.append(sub)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

def event_study(S, outcome, county_trends=False):
    rels = list(range(WINDOW[0], WINDOW[1] + 1)); rels.remove(-1)
    S = S.reset_index(drop=True)
    E = pd.DataFrame({f"e{r}": ((S.treated == 1) & (S.rel == r)).astype(float) for r in rels})
    FE = pd.concat([dummies(S["cohort"].astype(str) + "_" + S.county, "cs"), dummies(S["cohort"].astype(str) + "_" + S.year.astype(str), "ys")], axis=1)
    parts = [pd.Series(1.0, index=S.index, name="const"), E, FE]
    if county_trends:   # each county gets its own linear trend, estimated mostly from pre-opening years
        cs = S["cohort"].astype(str) + "_" + S.county; tt = (S.year - S["cohort"]).astype(float)
        parts.append(dummies(cs, "tr", drop_first=False).mul(tt.values, axis=0).add_prefix("t_"))
    X = pd.concat(parts, axis=1)
    keep = X.columns[(X != 0).any()]; X = X[keep]
    beta, V = poisson_fit(S[outcome], X.values, np.log(S.population), S.county)
    cols = list(X.columns); out = []
    for r in rels:
        k = f"e{r}"
        if k in cols:
            i = cols.index(k); b, se = beta[i], np.sqrt(V[i, i])
            out.append({"event_year": r, "coef": b, "se": se, "irr": np.exp(b), "lo95": np.exp(b - 1.96 * se), "hi95": np.exp(b + 1.96 * se)})
    res = pd.DataFrame(out)
    # pre-trend Wald test (leads -4..-2) and average post effect (0..+5)
    lead = [cols.index(f"e{r}") for r in rels if r < -1 and f"e{r}" in cols]
    post = [cols.index(f"e{r}") for r in rels if r >= 0 and f"e{r}" in cols]
    from math import erf, sqrt
    pre_chi2 = float(beta[lead] @ np.linalg.pinv(V[np.ix_(lead, lead)]) @ beta[lead]) if lead else np.nan
    pre_p = chi2_sf(pre_chi2, len(lead)) if lead else np.nan
    w = np.zeros(len(beta)); w[post] = 1 / len(post)
    pb, pse = w @ beta, np.sqrt(w @ V @ w)
    pz = pb / pse; post_p = 2 * (1 - 0.5 * (1 + erf(abs(pz) / sqrt(2))))
    summary = {"outcome": outcome, "county_trends": county_trends, "n_obs": len(S), "n_treated_counties": S[S.treated == 1].county.nunique(),
               "n_control_counties": S[S.treated == 0].county.nunique(), "cohorts": sorted(S["cohort"].unique().tolist()),
               "pretrend_chi2": pre_chi2, "pretrend_df": len(lead), "pretrend_p": pre_p,
               "post_avg_irr": np.exp(pb), "post_lo95": np.exp(pb - 1.96 * pse), "post_hi95": np.exp(pb + 1.96 * pse), "post_p": post_p}
    return res, summary

def chi2_sf(x, k):
    """Survival function of chi-square(k), via the regularized upper incomplete gamma (series/continued fraction)."""
    from math import lgamma, exp, log
    a, x = k / 2.0, x / 2.0
    if x <= 0: return 1.0
    if x < a + 1:
        s, t, n = 1.0 / a, 1.0 / a, a
        while abs(t) > 1e-14 * abs(s): n += 1; t *= x / n; s += t
        return 1 - s * exp(-x + a * log(x) - lgamma(a))
    b, c, d = x + 1 - a, 1e300, 1 / (x + 1 - a); h = d
    for i in range(1, 500):
        an = -i * (i - a); b += 2; d = an * d + b; d = 1 / d if abs(d) > 1e-300 else 1e300
        c = b + an / c; c = c if abs(c) > 1e-300 else 1e-300; delta = d * c; h *= delta
        if abs(delta - 1) < 1e-14: break
    return exp(-x + a * log(x) - lgamma(a)) * h


# ---------------- interrupted time series vs. rest of Indiana ----------------
def its(P, state, state_pop, county, outcome, t0):
    t = P[P.county == county].set_index("year")
    if outcome in DEATHS:
        rest_y = state[outcome] - t[outcome]; rest_p = state_pop - t.population
    else:
        tot = P.groupby("year")[outcome].sum(); rest_y = tot - t[outcome]; rest_p = P.groupby("year").population.sum() - t.population
    rows = [{"g": 1, "year": y, "y": t.loc[y, outcome], "pop": t.loc[y, "population"]} for y in t.index] + \
           [{"g": 0, "year": y, "y": rest_y.loc[y], "pop": rest_p.loc[y]} for y in t.index]
    D = pd.DataFrame(rows).dropna()
    if D[D.g == 1].shape[0] < 6: return None
    tt = D.year - t0; post = (D.year >= t0).astype(float)
    X = np.column_stack([np.ones(len(D)), D.g, tt, D.g * tt, D.g * post, D.g * post * tt])
    beta, V = poisson_fit(D.y, X, np.log(D["pop"]), D.year)   # cluster by year (both series share year shocks)
    se = np.sqrt(np.diag(V))
    f = lambda i: (np.exp(beta[i]), np.exp(beta[i] - 1.96 * se[i]), np.exp(beta[i] + 1.96 * se[i]))
    lv, sl = f(4), f(5)
    return {"county": county, "outcome": outcome, "opening_year": t0, "years_used": int((D.g == 1).sum()),
            "level_change_irr": lv[0], "level_lo95": lv[1], "level_hi95": lv[2],
            "trend_change_irr_per_year": sl[0], "trend_lo95": sl[1], "trend_hi95": sl[2]}


# ---------------- filings surges without a new hospital ----------------
SURGE_FACTOR, SURGE_MIN_FILINGS = 2.0, 20
def surge_years(P, treat):
    """Counties with no new psychiatric hospital in 2011-2024 whose commitment filings surged.
    Surge year = first year from 2014 on in which the filing rate per 100k is at least SURGE_FACTOR x its 2011-2013
    average, with at least SURGE_MIN_FILINGS filings, in that year and the next (sustained, not a one-year blip).
    Rule fixed in the analysis plan before death outcomes were examined."""
    out = []
    for c, t in P.groupby("county"):
        if treat.get(c, {}).get("first_new"): continue
        t = t.set_index("year"); rate = t.filings / t.population * 1e5
        base = rate.loc[2011:2013].mean()
        if not base > 0: continue
        hit = [(y, rate[y], t.filings[y]) for y in rate.index if y >= 2014 and rate[y] >= SURGE_FACTOR * base and t.filings[y] >= SURGE_MIN_FILINGS]
        hy = {y for y, _, _ in hit}
        for y, r, f in hit:
            if (y + 1 in hy) or y == rate.index.max():
                out.append({"county": c, "surge_year": y, "baseline_rate_2011_13": round(base, 1), "rate_at_surge": round(r, 1),
                            "filings_at_surge": int(f), "had_older_psych_hospital": c in treat}); break
    return pd.DataFrame(out)

def surge_study(P, outcome, treat, county_trends=False):
    """Event study around filing surges, among counties without a new hospital. Controls: counties with neither a
    new hospital nor a surge. If deaths rise after surges here too, filings (not hospitals) are the likelier driver."""
    sv = surge_years(P, treat)
    opened = {c for c, v in treat.items() if v.get("first_new")}
    Q = P[~P.county.isin(opened)]
    pseudo = {r.county: {"first_new": int(r.surge_year)} for r in sv.itertuples()}
    S = stack(Q, outcome, pseudo)
    if S.empty or S.treated.sum() == 0: return sv, None, None
    res, summ = event_study(S, outcome, county_trends=county_trends); summ["design"] = "filings surge, no new hospital"
    return sv, res, summ


# ---------------- EXPLORATORY: psychiatric discharge surges (the analysis plan, added Dec 16, 2026 before any run) ----------------
DISCHARGE_SURGE = "--discharge-surge" in sys.argv
DIS_BASE = (2014, 2016)                 # first years with both sources (service reports start 2014)
DIS_FACTOR, DIS_MIN_EXTRA = 1.5, 100    # surge: rate >= 1.5x baseline and >= 100 discharges above it, that year and the next


def discharge_panel(data, repo, names):
    """County-year psychiatric discharges, 2014-2024: the public county_discharges.py (repo root), shared with make_charts.py."""
    sys.path.insert(0, repo)
    from county_discharges import county_psych_discharges
    return county_psych_discharges(data, repo, names)


def discharge_surge_years(C, P, treat):
    """Counties without a capacity rise whose psychiatric discharges surged (rule in the module constants)."""
    pop = P.set_index(["county", "year"]).population
    out = []
    for c, g in C.groupby("county"):
        if treat.get(c, {}).get("first_new"): continue
        d = g.set_index("year").discharges
        rate = pd.Series({y: d[y] / pop.get((c, y), np.nan) * 1e5 for y in d.index})
        base_n = d.loc[DIS_BASE[0]:DIS_BASE[1]]; base = rate.loc[DIS_BASE[0]:DIS_BASE[1]]
        if base_n.isna().any() or len(base_n) < 3 or not base.mean() > 0: continue
        hit = {y for y in rate.index if y >= DIS_BASE[1] + 1 and rate[y] >= DIS_FACTOR * base.mean() and d[y] - base_n.mean() >= DIS_MIN_EXTRA}
        for y in sorted(hit):
            if y + 1 in hit or y == LAST:
                out.append({"county": c, "surge_year": y, "baseline_discharges_2014_16": round(base_n.mean()),
                            "discharges_at_surge": round(d[y]), "baseline_per_100k": round(base.mean(), 1), "per_100k_at_surge": round(rate[y], 1)}); break
    return pd.DataFrame(out, columns=["county", "surge_year", "baseline_discharges_2014_16", "discharges_at_surge", "baseline_per_100k", "per_100k_at_surge"])


def discharge_surge_study(P, outcome, treat, sv, county_trends=False):
    """Exploratory event study around discharge surges, among counties without a capacity rise; controls: counties with
    neither a capacity rise nor a discharge surge."""
    opened = {c for c, v in treat.items() if v.get("first_new")}
    Q = P[~P.county.isin(opened)]
    pseudo = {r.county: {"first_new": int(r.surge_year)} for r in sv.itertuples()}
    S = stack(Q, outcome, pseudo)
    if S.empty or S.treated.sum() == 0: return None, None
    res, summ = event_study(S, outcome, county_trends=county_trends); summ["design"] = "EXPLORATORY: psychiatric discharge surge, no capacity rise"
    return res, summ


# ---------------- EXPLORATORY: need vs. capacity as drivers of filings (the analysis plan, Dec 16, 2026) ----------------
NEED_VS_CAPACITY = "--need-vs-capacity" in sys.argv


def need_vs_capacity(P, m, C):
    """Filings ~ beds per 100k (per 10) + prior-year deaths per 100k (per 10) + county FE + year FE, Poisson with
    population offset and county-clustered SEs. Returns a table of rate ratios for several specifications."""
    beds = C.set_index(["county", "year"]).beds
    dm = m.pivot_table(index=["county", "year"], columns="measure", values="deaths", aggfunc="first")
    dp = m.drop_duplicates(["county", "year"]).set_index(["county", "year"]).population
    T = P[["county", "year", "filings", "population"]].copy()
    k = list(zip(T.county, T.year)); kl = list(zip(T.county, T.year - 1))
    T["beds100k"] = [beds.get(x, np.nan) for x in k] / T.population * 1e5
    T["beds100k_lag"] = [beds.get(x, np.nan) for x in kl] / T.population * 1e5
    for meas in ("suicide", "drug_overdose"):
        col = dm[meas] if meas in dm else pd.Series(dtype=float)
        T[f"{meas}_lag100k"] = [col.get(x, np.nan) / dp.get(x, np.nan) * 1e5 for x in kl]
    T["need_lag100k"] = T.suicide_lag100k + T.drug_overdose_lag100k
    specs = [("A: beds + prior suicide+overdose", ["beds100k", "need_lag100k"]),
             ("B: beds + prior suicide, prior overdose", ["beds100k", "suicide_lag100k", "drug_overdose_lag100k"]),
             ("C: beds only, same counties as A", ["beds100k"]),
             ("D: prior need only, same counties as A", ["need_lag100k"]),
             ("E: beds the year before + prior suicide+overdose", ["beds100k_lag", "need_lag100k"]),
             ("F: beds only, all counties", ["beds100k"])]
    rows = []
    base_cols = ["beds100k", "need_lag100k"]
    for name, xs in specs:
        need = base_cols if name.startswith(("C", "D")) else xs
        d = T.dropna(subset=list(dict.fromkeys(need + xs + ["filings"]))).copy()
        d = d[d.groupby("county").year.transform("count") >= 4]          # counties with at least 4 usable years
        d = d.reset_index(drop=True)
        X = pd.concat([pd.Series(1.0, index=d.index, name="const")] + [(d[x] / 10).rename(x) for x in xs] +
                      [dummies(d.county, "c"), dummies(d.year, "y")], axis=1)
        b, V = poisson_fit(d.filings.values, X.values, np.log(d.population.values), d.county.values)
        for x in xs:
            i = list(X.columns).index(x); se = np.sqrt(V[i, i])
            rows.append({"model": name, "term": x + " (per 10 per 100k)", "rate_ratio": np.exp(b[i]),
                         "lo95": np.exp(b[i] - 1.96 * se), "hi95": np.exp(b[i] + 1.96 * se),
                         "p": 2 * (1 - 0.5 * (1 + math.erf(abs(b[i] / se) / np.sqrt(2)))) if se > 0 else np.nan,
                         "n_county_years": len(d), "n_counties": d.county.nunique()})
    return pd.DataFrame(rows), T


# ---------------- filings or hospital? ----------------
def filings_or_hospital(P, outcome, treat):
    """Which goes with the outcome: commitment filings or having a newly opened hospital?
    Poisson panel, county and year fixed effects, county-clustered errors:
        outcome ~ new_hospital_open + log(filings per 100k, previous year)
    Both terms in one model: each coefficient is the association holding the other fixed. Filings are lagged one
    year so this year's deaths cannot cause the filings measure. Associations, not proof of cause."""
    D = P.sort_values(["county", "year"]).copy()
    D["fil_rate_lag"] = D.groupby("county").filings.shift(1) / D.groupby("county").population.shift(1) * 1e5
    D["new_hospital_open"] = [1.0 if (treat.get(c, {}).get("first_new") and y >= treat[c]["first_new"]) else 0.0 for c, y in zip(D.county, D.year)]
    D = D.dropna(subset=[outcome, "fil_rate_lag"]); D = D[D.fil_rate_lag > 0]
    bad = D.groupby("county")[outcome].size(); D = D[D.county.isin(bad[bad >= 6].index)].reset_index(drop=True)
    X = pd.concat([pd.Series(1.0, index=D.index, name="const"), D[["new_hospital_open"]].reset_index(drop=True),
                   np.log(D.fil_rate_lag).rename("log_filings_rate_lag").reset_index(drop=True),
                   dummies(D.county, "c"), dummies(D.year, "y")], axis=1)
    beta, V = poisson_fit(D[outcome], X.values, np.log(D.population), D.county)
    se = np.sqrt(np.diag(V)); cols = list(X.columns); out = {"outcome": outcome, "n_obs": len(D), "n_counties": D.county.nunique()}
    for k, lab in (("new_hospital_open", "hospital_irr"), ("log_filings_rate_lag", "filings_doubling_irr")):
        i = cols.index(k); scale = np.log(2) if k.startswith("log") else 1.0   # filings: effect of doubling the rate
        out[lab] = np.exp(beta[i] * scale); out[lab + "_lo95"] = np.exp((beta[i] - 1.96 * se[i]) * scale); out[lab + "_hi95"] = np.exp((beta[i] + 1.96 * se[i]) * scale)
    return out


# ---------------- charts ----------------
# ---------------- deaths: each treated county vs. the pooled no-new-hospital counties ----------------
CONTROL_GROUP = ("no_capacity_rise_no_capacity_loss" if CAPACITY_RULE and NO_LOSS_CONTROLS else
                 "no_capacity_rise" if CAPACITY_RULE else
                 "no_new_psychiatric_hospital" if FREESTANDING_ONLY else
                 "no_new_capacity_no_unit_closure" if NO_CLOSURE_CONTROLS else "no_new_psychiatric_capacity")

def load_pooled(data, names=None):
    """(county deaths with CDC populations, pooled group series) from the CDC WONDER files."""
    names = names or {}
    d = os.path.join(data, "15_Mortality_statistics")
    m = pd.read_csv(os.path.join(d, "CDC_WONDER_Indiana_suicide_overdose_deaths_by_county_2011-2024.csv"), dtype={"fips": str})
    m = m[m.level == "county"].assign(county=lambda t: t.name.map(lambda n: names.get(canon(n), county_key(n))))
    m["deaths"] = pd.to_numeric(m["deaths"], errors="coerce"); m["population"] = pd.to_numeric(m["population"], errors="coerce")
    gp = os.path.join(d, "CDC_WONDER_Indiana_pooled_county_groups_2011-2024.csv")
    g = pd.read_csv(gp) if os.path.exists(gp) else None
    if g is not None:
        g["deaths"] = pd.to_numeric(g["deaths"], errors="coerce"); g["population"] = pd.to_numeric(g["population"], errors="coerce")
    return m, g

def two_series(cy, gy, t0):
    """One treated county vs. the pooled control, years t0-4..t0+5 (trimmed to the data).
    Poisson, log-population offset, series and year effects.
      post:  one indicator for treated years 0..+5 -> rate ratio, quasi-Poisson 95% CI (Pearson dispersion, >= 1)
      leads: indicators for treated years -4..-2 -> joint test of pre-existing divergence
      event: one indicator per treated year (reference -1), model-based Poisson CIs, for description."""
    lo, hi = max(t0 + WINDOW[0], DEATH_FIRST), min(t0 + WINDOW[1], LAST)
    yrs = list(range(lo, hi + 1))
    D = pd.concat([cy.assign(tr=1.0), gy.assign(tr=0.0)]).query("year >= @lo and year <= @hi").sort_values(["tr", "year"]).reset_index(drop=True)
    if D.deaths.isna().any() or len(D) != 2 * len(yrs): return None
    D["e"] = D.year - t0
    base = pd.concat([pd.Series(1.0, index=D.index, name="const"), D.tr.rename("treated"), dummies(D.year, "y")], axis=1)
    off = np.log(D.population.values); y = D.deaths.values
    def fit(X):
        b, _ = poisson_fit(y, X.values, off, np.arange(len(D)))
        mu = np.exp(X.values @ b + off)
        cov = np.linalg.pinv((X.values.T * mu) @ X.values)
        df = len(D) - X.shape[1]
        disp = max(1.0, float(((y - mu) ** 2 / mu).sum() / df)) if df > 0 else 1.0
        return b, cov, disp
    post = (D.tr * D.e.between(0, WINDOW[1])).rename("post")
    lead_cols = [(D.tr * (D.e == k)).rename(f"lead{k}") for k in range(WINDOW[0], -1) if (t0 + k) >= DEATH_FIRST]
    leads = pd.concat(lead_cols, axis=1) if lead_cols else pd.DataFrame(index=D.index)   # opening in 2012: no year before
    # the reference year (-1 = 2011), so the pre-trend test is not possible; reported as not testable (NaN)
    X1 = pd.concat([base, post, leads], axis=1)
    b, cov, disp = fit(X1); i = list(X1.columns).index("post"); se = np.sqrt(cov[i, i] * disp)
    li = [list(X1.columns).index(c) for c in leads.columns]
    if li:
        bl = b[li]; Vl = cov[np.ix_(li, li)] * disp
        w = float(bl @ np.linalg.pinv(Vl) @ bl); pre_p = chi2_sf(w, len(li))
    else:
        pre_p = float("nan")
    ev = pd.concat([(D.tr * (D.e == k)).rename(f"e{k}") for k in sorted(D.e.unique()) if k != -1], axis=1)
    X2 = pd.concat([base, ev], axis=1)
    b2, cov2, _ = fit(X2)
    event = []
    for c in ev.columns:
        j = list(X2.columns).index(c); s2 = np.sqrt(cov2[j, j])
        event.append({"event_year": int(c[1:]), "irr": float(np.exp(b2[j])), "lo95": float(np.exp(b2[j] - 1.96 * s2)), "hi95": float(np.exp(b2[j] + 1.96 * s2))})
    event.append({"event_year": -1, "irr": 1.0, "lo95": 1.0, "hi95": 1.0})
    return {"log_irr": float(b[i]), "se": float(se), "dispersion": disp, "pretrend_p": pre_p, "years": f"{lo}-{hi}",
            "pre_years": int((D[D.tr == 1].e < -1).sum()), "event": sorted(event, key=lambda r: r["event_year"])}

def pooled_control_study(m, g, outcome, treat):
    """Primary death analysis (the analysis plan, amended Dec 15, 2026). Returns (per-county table, event table, summary)."""
    if g is None: return None, None, None
    gy = g[(g.county_group == CONTROL_GROUP) & (g.measure == outcome)][["year", "deaths", "population"]]
    rows, ev = [], []
    for c, v in sorted(treat.items()):
        t0 = v.get("first_new")
        if not t0: continue
        cy = m[(m.county == c) & (m.measure == outcome)][["year", "deaths", "population"]]
        r = two_series(cy, gy, t0)
        if r is None:
            rows.append({"county": c, "opening_year": t0, "used": False, "note": "missing or suppressed years in window"}); continue
        rows.append({"county": c, "opening_year": t0, "used": True, "years": r["years"], "post_irr": np.exp(r["log_irr"]),
                     "post_lo95": np.exp(r["log_irr"] - 1.96 * r["se"]), "post_hi95": np.exp(r["log_irr"] + 1.96 * r["se"]),
                     "dispersion": r["dispersion"], "pretrend_p": r["pretrend_p"], "years_before_reference": r["pre_years"],
                     "_b": r["log_irr"], "_se": r["se"]})
        ev += [dict(county=c, opening_year=t0, **e) for e in r["event"]]
    T = pd.DataFrame(rows); U = T[T.used] if len(T) else T
    summary = {"outcome": outcome, "comparison": CONTROL_GROUP, "counties_used": int(len(U)),
               "counties_excluded": ", ".join(T[~T.used].county) if len(T) else ""}
    if len(U):
        w = 1 / U._se ** 2; b = float((w * U._b).sum() / w.sum()); se = float(np.sqrt(1 / w.sum()))
        q = float((w * (U._b - b) ** 2).sum())
        summary.update({"pooled_post_irr": float(np.exp(b)), "pooled_lo95": float(np.exp(b - 1.96 * se)), "pooled_hi95": float(np.exp(b + 1.96 * se)),
                        "heterogeneity_Q": q, "heterogeneity_p": chi2_sf(q, len(U) - 1) if len(U) > 1 else float("nan"),
                        "counties_failing_pretrend_p_lt_0.10": int((U.pretrend_p < 0.10).sum())})
    return T.drop(columns=[c for c in ("_b", "_se") if c in T]), pd.DataFrame(ev), summary


def plot_event(res, summary, path, label, event=None):
    """event: what year 0 is (default: this run's treatment definition)."""
    event = event or ("a capacity rise (county psychiatric beds up 10+, sustained)" if CAPACITY_RULE else
                      "the county's first new psychiatric hospital (Medicare certification)")
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    f, ax = plt.subplots(figsize=(9, 5.2), dpi=100)
    ax.axhline(1, color="#999", lw=1); ax.axvline(-0.5, color="#bbb", ls="--", lw=1)
    ax.errorbar(res.event_year, res.irr, yerr=[res.irr - res.lo95, res.hi95 - res.irr], fmt="o", color="#2780e3", capsize=4, lw=2)
    ax.scatter([-1], [1], color="#2780e3", facecolors="white", zorder=3)
    ax.set_xlabel(f"Years relative to {event}")
    ax.set_ylabel("Rate ratio vs. control counties (1 = no change)")
    ax.set_title(f"{label}: event study", loc="left", fontsize=13, weight="bold")
    note = (f"{summary['n_treated_counties']} treated counties, {summary['n_control_counties']} controls; "
            f"pre-trend test p = {summary['pretrend_p']:.2f}; average years 0-5: x{summary['post_avg_irr']:.2f} "
            f"(95% CI {summary['post_lo95']:.2f}-{summary['post_hi95']:.2f})")
    f.text(0.01, 0.01, note + "\nStacked difference-in-differences, Poisson with population offset, county-clustered 95% CIs. Associations only.", fontsize=8.5, color="#666")
    for s in ("top", "right"): ax.spines[s].set_visible(False)
    f.subplots_adjust(bottom=0.2); f.savefig(path, facecolor="white"); plt.close(f)


# ---------------- self-test on simulated data ----------------
def selftest(seed=1):
    rng = np.random.default_rng(seed)
    counties = [f"C{i:02d}" for i in range(60)]
    treat = {c: {"first_new": int(rng.choice([2014, 2016, 2018])), "hospitals": [], "ever": True} for c in counties[:15]}
    rows = []
    county_fe = {c: rng.normal(0, 0.3) for c in counties}; year_fe = {y: 0.03 * (y - FIRST) for y in range(FIRST, LAST + 1)}
    true = 1.30
    for c in counties:
        pop = rng.uniform(5e4, 5e5)
        for y in range(FIRST, LAST + 1):
            g = treat.get(c, {}).get("first_new"); eff = np.log(true) if g and y >= g else 0.0
            mu = pop / 1e5 * 40 * np.exp(county_fe[c] + year_fe[y] + eff)
            rows.append({"county": c, "year": y, "population": pop, "filings": rng.poisson(mu)})
    P = pd.DataFrame(rows)
    res, s = event_study(stack(P, "filings", treat), "filings")
    assert s["post_lo95"] <= true <= s["post_hi95"], s
    assert abs(s["post_avg_irr"] - true) < 0.08, s
    assert s["pretrend_p"] > 0.01, s
    # null effect: no spurious finding
    P0 = P.copy(); P0["filings"] = [rng.poisson(r.population / 1e5 * 40 * np.exp(county_fe[r.county] + year_fe[r.year])) for r in P0.itertuples()]
    _, s0 = event_study(stack(P0, "filings", treat), "filings")
    assert s0["post_lo95"] <= 1.0 <= s0["post_hi95"], s0
    # ITS recovers a level change for one county
    c = counties[0]; g = treat[c]["first_new"]
    r = its(P, None, None, c, "filings", g)
    assert r["level_lo95"] <= true <= r["level_hi95"] or abs(r["level_change_irr"] - true) < 0.15, r
    print(f"event study: true x{true:.2f}, estimated x{s['post_avg_irr']:.3f} (95% CI {s['post_lo95']:.3f}-{s['post_hi95']:.3f}); "
          f"pre-trend p={s['pretrend_p']:.2f}")
    print(f"null data:   estimated x{s0['post_avg_irr']:.3f} (95% CI {s0['post_lo95']:.3f}-{s0['post_hi95']:.3f})")
    print(f"ITS {c}:     level change x{r['level_change_irr']:.3f} (95% CI {r['level_lo95']:.3f}-{r['level_hi95']:.3f})")
    # county trends: a pre-existing trend in treated counties alone must not show up as an effect
    P2 = P0.copy(); P2["filings"] = [rng.poisson(r.population / 1e5 * 40 * np.exp(county_fe[r.county] + year_fe[r.year] + (0.06 * (r.year - FIRST) if r.county in treat else 0))) for r in P0.itertuples()]
    _, s2 = event_study(stack(P2, "filings", treat), "filings")
    _, s3 = event_study(stack(P2, "filings", treat), "filings", county_trends=True)
    assert s2["pretrend_p"] < 0.05 and s3["post_lo95"] <= 1.0 <= s3["post_hi95"], (s2, s3)
    print(f"trend only:  no trends x{s2['post_avg_irr']:.3f} (pre-trend p={s2['pretrend_p']:.3f}); with county trends x{s3['post_avg_irr']:.3f} (95% CI {s3['post_lo95']:.3f}-{s3['post_hi95']:.3f})")
    # filings vs. hospital: deaths driven by filings only
    P3 = P.copy(); fr = P3.groupby("county").filings.shift(1) / P3.population * 1e5
    P3["suicide"] = [rng.poisson(r.population / 1e5 * 15 * np.exp(county_fe[r.county] * 0.2 + 0.4 * np.log(max(f, 1) / 40))) if f == f else np.nan for r, f in zip(P3.itertuples(), fr)]
    fh = filings_or_hospital(P3, "suicide", treat)
    assert fh["filings_doubling_irr_lo95"] > 1.0 and fh["hospital_irr_lo95"] <= 1.0 <= fh["hospital_irr_hi95"], fh
    print(f"filings vs hospital: doubling filings x{fh['filings_doubling_irr']:.2f} (true x{2**0.4:.2f}); hospital x{fh['hospital_irr']:.2f} (true x1.00)")
    # surge design: deaths that follow filings rise after surges in counties without hospitals
    P4 = P.copy()
    for c in counties[15:25]:   # ten non-hospital counties get a sustained tripling of filings from 2017
        m = (P4.county == c) & (P4.year >= 2017); P4.loc[m, "filings"] = P4.loc[m, "filings"] * 3
    fr4 = P4.groupby("county").filings.shift(1) / P4.population * 1e5
    P4["suicide"] = [rng.poisson(r.population / 1e5 * 15 * np.exp(0.4 * np.log(max(f, 1) / 40))) if f == f else np.nan for r, f in zip(P4.itertuples(), fr4)]
    sv, _, ss = surge_study(P4, "suicide", treat)
    assert set(sv.county) >= set(counties[15:25]) and ss["post_lo95"] > 1.0, (sv, ss)
    print(f"surge design: {len(sv)} surge counties found (10 planted); deaths after surge x{ss['post_avg_irr']:.2f} (95% CI {ss['post_lo95']:.2f}-{ss['post_hi95']:.2f})")
    # pooled-control design: known effect x1.25 in 5 treated counties, control series large
    yrs = list(range(FIRST, LAST + 1)); rows = []
    tr = {f"T{i}": {"first_new": 2015 + i} for i in range(5)}
    for c, v in tr.items():
        for y in yrs:
            lam = 2e5 / 1e5 * 20 * 1.03 ** (y - FIRST) * (1.25 if y >= v["first_new"] else 1.0)
            rows.append({"county": c, "measure": "suicide", "year": y, "deaths": rng.poisson(lam), "population": 2e5})
    mm = pd.DataFrame(rows)
    gg = pd.DataFrame([{"county_group": CONTROL_GROUP, "measure": "suicide", "year": y,
                        "deaths": rng.poisson(3.8e6 / 1e5 * 20 * 1.03 ** (y - FIRST)), "population": 3.8e6} for y in yrs])
    T5, E5, S5 = pooled_control_study(mm, gg, "suicide", tr)
    assert S5["counties_used"] == 5 and S5["pooled_lo95"] < 1.25 < S5["pooled_hi95"] and S5["pooled_lo95"] > 1.0, S5
    gg0 = gg.copy(); mm0 = mm.copy()
    mm0["deaths"] = [rng.poisson(2e5 / 1e5 * 20 * 1.03 ** (y - FIRST)) for y in mm0.year]
    _, _, S0 = pooled_control_study(mm0, gg0, "suicide", tr)
    assert S0["pooled_lo95"] < 1.0 < S0["pooled_hi95"], S0
    mm1 = mm.copy(); mm1.loc[(mm1.county == "T0") & (mm1.year == 2013), "deaths"] = np.nan
    T1, _, S1 = pooled_control_study(mm1, gg, "suicide", tr)
    assert S1["counties_used"] == 4 and "T0" in S1["counties_excluded"], S1
    print(f"pooled controls: effect x{S5['pooled_post_irr']:.2f} (true x1.25, 95% CI {S5['pooled_lo95']:.2f}-{S5['pooled_hi95']:.2f}); "
          f"null x{S0['pooled_post_irr']:.2f}; suppressed county dropped")
    selftest_capacity()
    print("selftest passed")


if __name__ == "__main__":
    if "--selftest" in sys.argv: selftest(); sys.exit(0)
    repo = os.path.dirname(os.path.abspath(__file__))
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    outcome = sys.argv[sys.argv.index("--outcome") + 1] if "--outcome" in sys.argv else "filings"
    args = [a for a in args if a != outcome]
    if outcome in DEATHS and "--plan-approved" not in sys.argv:
        sys.exit("Death outcomes run only after the analysis plan is signed off. Add --plan-approved once it is.")
    data = os.path.abspath(os.path.expanduser(args[0] if args else open(os.path.join(repo, "dataset_path.txt")).read().strip()))
    variant = (("capacity_rule_no_loss_controls" if NO_LOSS_CONTROLS else "capacity_rule") if CAPACITY_RULE else
               "freestanding_hospitals_only" if FREESTANDING_ONLY else ("new_capacity_no_unit_closure_controls" if NO_CLOSURE_CONTROLS else "new_capacity"))
    out = os.path.join(data, "17_Statewide_analysis", "Hospital_openings_analysis", variant); os.makedirs(out, exist_ok=True)
    P, state, state_pop, treat = load(data, repo)
    names = {canon(c): c for c in P.county.unique()}
    excl = unit_closure_counties(data, names) if NO_CLOSURE_CONTROLS else set()
    if CAPACITY_RULE:
        treat, losses = capacity_treatment(data, repo, names, out)
        excl = losses if NO_LOSS_CONTROLS else set()
    print(f"variant: {variant}; treated counties:", ", ".join(f"{c} {v['first_new']}" for c, v in sorted(treat.items()) if v["first_new"]))
    if excl: print("controls excluded (unit closures or capacity losses):", ", ".join(sorted(excl - {c for c, v in treat.items() if v['first_new']})))
    label = {"filings": "MH commitment filings", "suicide": "Suicide deaths", "drug_overdose": "Drug overdose deaths"}[outcome]
    if NEED_VS_CAPACITY:                                  # EXPLORATORY run: its own folder, then stop
        if not CAPACITY_RULE: sys.exit("--need-vs-capacity uses the capacity-rule bed table: add --capacity-rule")
        nout = os.path.join(data, "17_Statewide_analysis", "Hospital_openings_analysis", "exploratory_need_vs_capacity"); os.makedirs(nout, exist_ok=True)
        Cb, _ = capacity_panel(data, repo, names)
        mm, _g = load_pooled(data, names)
        R, T = need_vs_capacity(P, mm, Cb)
        R.to_csv(os.path.join(nout, "need_vs_capacity_models.csv"), index=False); T.to_csv(os.path.join(nout, "need_vs_capacity_panel.csv"), index=False)
        pd.set_option("display.width", 200)
        print("EXPLORATORY: filings vs. psychiatric beds and prior-year deaths (rate ratios per 10 per 100k)")
        print(R.round(3).to_string(index=False))
        sres = os.path.join(out, "surge_study_{}.csv")
        for o in ("suicide", "drug_overdose"):
            f_ = sres.format(o)
            if os.path.exists(f_):
                e = pd.read_csv(f_); pre = e[e.event_year < 0]
                print(f"timing: {o} deaths in the years before filing surges (no capacity rise), rate ratio vs. year -1:",
                      ", ".join(f"{int(r.event_year)}: {r.irr:.2f} ({r.lo95:.2f}-{r.hi95:.2f})" for r in pre.itertuples()))
                pre.to_csv(os.path.join(nout, f"deaths_before_filing_surges_{o}.csv"), index=False)
        print(f"wrote results to {nout}"); sys.exit(0)
    if DISCHARGE_SURGE:                                   # EXPLORATORY run: its own folder, then stop
        if not CAPACITY_RULE: sys.exit("--discharge-surge uses the capacity rule for 'no capacity rise': add --capacity-rule")
        dout = os.path.join(data, "17_Statewide_analysis", "Hospital_openings_analysis", "exploratory_discharge_surge"); os.makedirs(dout, exist_ok=True)
        DC, DH = discharge_panel(data, repo, names)
        DC.to_csv(os.path.join(dout, "psychiatric_discharges_by_county_and_year.csv"), index=False)
        DH.sort_values(["county", "ccn", "year"]).to_csv(os.path.join(dout, "psychiatric_discharges_by_hospital_and_year.csv"), index=False)
        dsv = discharge_surge_years(DC, P, treat); dsv.to_csv(os.path.join(dout, "discharge_surge_counties.csv"), index=False)
        print("EXPLORATORY discharge surges (no capacity rise):", ", ".join(f"{r.county} {r.surge_year}" for r in dsv.itertuples()) or "none")
        for trends in (False, True):
            dres, dsum = discharge_surge_study(P, outcome, treat, dsv, county_trends=trends)
            if dres is None: print("no treated county with complete data"); break
            sfx = "_county_trends" if trends else ""
            dres.to_csv(os.path.join(dout, f"discharge_surge_study_{outcome}{sfx}.csv"), index=False)
            pd.DataFrame([dsum]).to_csv(os.path.join(dout, f"discharge_surge_study_{outcome}{sfx}_summary.csv"), index=False)
            plot_event(dres, dsum, os.path.join(dout, f"discharge_surge_study_{outcome}{sfx}.png"), label + " around discharge surges (exploratory)" + (" (county trends)" if trends else ""), event="a psychiatric discharge surge")
            print("discharge surge study:", json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in dsum.items()}))
        print(f"wrote results to {dout}"); sys.exit(0)
    S = stack(P, outcome, treat, strict="--strict-controls" in sys.argv, exclude=excl)
    res, summary = event_study(S, outcome)
    res_t, summary_t = event_study(S, outcome, county_trends=True)
    res_t.to_csv(os.path.join(out, f"event_study_{outcome}_county_trends.csv"), index=False)
    plot_event(res_t, summary_t, os.path.join(out, f"event_study_{outcome}_county_trends.png"), label + " (county trends)")
    res.to_csv(os.path.join(out, f"event_study_{outcome}.csv"), index=False)
    pd.DataFrame([summary, summary_t]).to_csv(os.path.join(out, f"event_study_{outcome}_summary.csv"), index=False)
    plot_event(res, summary, os.path.join(out, f"event_study_{outcome}.png"), label)
    for sm in (summary, summary_t):
        print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in sm.items() if k != "cohorts"}))
    sv = surge_years(P, treat); sv.to_csv(os.path.join(out, "filings_surge_counties.csv"), index=False)
    print(f"filing surges without a new hospital: {len(sv)} counties ->", ", ".join(f"{r.county} {r.surge_year}" for r in sv.itertuples()))
    if outcome in DEATHS:
        for trends in (False, True):
            _, sres, ssum = surge_study(P, outcome, treat, county_trends=trends)
            if ssum:
                tag = "_county_trends" if trends else ""
                sres.to_csv(os.path.join(out, f"surge_study_{outcome}{tag}.csv"), index=False)
                pd.DataFrame([ssum]).to_csv(os.path.join(out, f"surge_study_{outcome}{tag}_summary.csv"), index=False)
                plot_event(sres, ssum, os.path.join(out, f"surge_study_{outcome}{tag}.png"), label + " after filing surges (no new hospital)" + (" (county trends)" if trends else ""), event="a filing surge")
                print("surge study:", json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in ssum.items() if k != "cohorts"}))
        m, g = load_pooled(data, names)
        T, E, PS = pooled_control_study(m, g, outcome, treat)
        if T is None:
            print(f"PRIMARY (each treated county vs. the pooled control counties, {CONTROL_GROUP}): pooled group file missing; run fetch_cdc_wonder.py")
        else:
            T.to_csv(os.path.join(out, f"vs_pooled_controls_{outcome}_by_county.csv"), index=False)
            E.to_csv(os.path.join(out, f"vs_pooled_controls_{outcome}_event_years.csv"), index=False)
            pd.DataFrame([PS]).to_csv(os.path.join(out, f"vs_pooled_controls_{outcome}_summary.csv"), index=False)
            print(f"PRIMARY (each treated county vs. the pooled control counties, {CONTROL_GROUP}):")
            print(T.round(3).to_string(index=False))
            print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in PS.items()}))
        fh = filings_or_hospital(P, outcome, treat)
        pd.DataFrame([fh]).to_csv(os.path.join(out, f"filings_or_hospital_{outcome}.csv"), index=False)
        print("filings or hospital:", json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in fh.items()}))
    rows = []
    for c, v in sorted(treat.items()):
        if v["first_new"]:
            r = its(P, state, state_pop, c, outcome, v["first_new"])
            if r: rows.append(r)
    if rows:
        pd.DataFrame(rows).to_csv(os.path.join(out, f"its_{outcome}.csv"), index=False)
        print(pd.DataFrame(rows)[["county", "opening_year", "years_used", "level_change_irr", "level_lo95", "level_hi95",
                                  "trend_change_irr_per_year", "trend_lo95", "trend_hi95"]].round(2).to_string(index=False))
    print(f"wrote results to {out}")
