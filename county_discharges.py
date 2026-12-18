#!/usr/bin/env python3
"""Psychiatric discharges per Indiana county and year, 2014-2024 (shared by make_charts.py and the analysis).

Sources (all in the dataset):
  - freestanding psychiatric hospitals: CMS cost reports (02_CMS_cost_reports/Indiana_psych_hospitals_cost_report_metrics_*.csv);
    reports covering part of a year are scaled to 365 days
  - psychiatric units in general hospitals: IDOH Hospital Service Reports (11_Ownership_records/IDOH_hospital_service_reports_*.csv);
    forms left blank are treated as missing
State hospitals are left out (statewide catchment). Discharges are counted where the hospital is, not where patients live.
A county-year is missing (NaN) if any hospital with psychiatric discharges lacks a value that year, so a gap in one
hospital's reporting never shows up as a drop.

  python3 county_discharges.py [DATASET]     # prints the county-by-year table
"""
import glob, gzip, json, os, re, sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
FIRST, LAST = 2014, 2024


def canon(s):
    return re.sub(r"[^a-z]", "", re.sub(r"\s+County$", "", str(s)).lower())


def county_psych_discharges(data, repo=HERE, names=None):
    """-> (C: county, year, discharges, hospitals;  H: one row per hospital-year with its source).
    names: optional {canon(name): display name} so county names match another table."""
    names = names or {}
    fac = json.load(open(os.path.join(repo, "facilities.json")))["facilities"]
    state = {c for f in fac for c in (f.get("ccn"), f.get("former_ccn")) if c and f.get("exclude_from_openings")}
    fcounty = {c: f["county"] for f in fac for c in (f.get("ccn"), f.get("former_ccn")) if c and f.get("county")}
    rows = []
    mf = sorted(glob.glob(os.path.join(data, "02_CMS_cost_reports", "Indiana_psych_hospitals_cost_report_metrics_*.csv")))
    M = pd.read_csv(mf[-1], dtype={"CCN": str})
    M = M[~M.CCN.isin(state) & M.CCN.isin(fcounty)]
    days = pd.to_numeric(M["Days in report"], errors="coerce")
    M = M.assign(dis=pd.to_numeric(M.Discharges, errors="coerce") * np.where(days < 330, 365 / days.clip(lower=1), 1.0))
    for (c, y), g in M.groupby(["CCN", "Year"]):
        rows.append({"ccn": c, "year": int(y), "discharges": g.dis.sum(min_count=1), "county": fcounty[c], "source": "CMS cost report"})
    sf = sorted(glob.glob(os.path.join(data, "11_Ownership_records", "IDOH_hospital_service_reports_psychiatric_lines_*.csv")))
    sr = pd.read_csv(sf[-1], dtype={"ccn": str}) if sf else pd.DataFrame(columns=["ccn", "ccn_checked", "year", "psychiatric_discharges"])
    sr = sr[(sr.ccn_checked == "yes") & ~sr.ccn.isin(state) & ~sr.ccn.isin(set(M.CCN))]
    if "blank_report" in sr: sr = sr[sr.blank_report.fillna("").astype(str).str.lower() != "yes"]
    sr = sr.assign(year=pd.to_numeric(sr.year, errors="coerce"), dis=pd.to_numeric(sr.psychiatric_discharges, errors="coerce"))
    posf = os.path.join(data, "_raw_data", "cms_pos", "2023-12_IN_hospitals.json.gz")
    mort = sorted(glob.glob(os.path.join(data, "15_Mortality_statistics", "CDC_WONDER_Indiana_suicide_overdose_deaths_by_county_*.csv")))
    cc = {}
    if os.path.exists(posf) and mort:                   # county from CMS (FIPS), not the county typed into the report
        m = pd.read_csv(mort[-1], dtype={"fips": str}); m = m[m.level == "county"]
        fips = dict(zip(m.fips.str[-3:], m.name))
        cc = {r["PRVDR_NUM"]: fips.get(str(r.get("FIPS_CNTY_CD", "")).zfill(3), "") for r in json.load(gzip.open(posf))}
    for (c, y), g in sr.dropna(subset=["year"]).groupby(["ccn", "year"]):
        rows.append({"ccn": c, "year": int(y), "discharges": g.dis.max(), "county": cc.get(c) or fcounty.get(c, ""), "source": "IDOH service report"})
    H = pd.DataFrame(rows)
    H["county"] = H.county.map(lambda c: names.get(canon(c), re.sub(r"\s+County$", "", c)) if c else "")
    H = H[(H.year >= FIRST) & (H.year <= LAST) & (H.county != "")]
    psy = set(H[H.discharges.fillna(0) > 0].ccn)        # hospitals with psychiatric discharges at some point
    full = []
    for c, g in H[H.ccn.isin(psy)].groupby("ccn"):
        v = g.set_index("year").discharges
        for y in range(int(v.index.min()), int(v.index.max()) + 1):   # years the hospital was reporting
            full.append({"ccn": c, "year": y, "county": g.county.iloc[0], "discharges": v.get(y, np.nan)})
    F = pd.DataFrame(full, columns=["ccn", "year", "county", "discharges"])
    C = F.groupby(["county", "year"], as_index=False).agg(discharges=("discharges", lambda x: x.sum(min_count=len(x))),
                                                          hospitals=("ccn", "nunique"))
    return C, H


if __name__ == "__main__":
    arg = next((a for a in sys.argv[1:] if not a.startswith("-")), "")
    data = os.path.abspath(os.path.expanduser(arg or open(os.path.join(HERE, "dataset_path.txt")).read().strip()))
    C, _ = county_psych_discharges(data)
    print(C.pivot(index="county", columns="year", values="discharges").round(0).to_string())
