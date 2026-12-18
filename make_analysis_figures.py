"""Charts 4-6 for the Statewide overview: the county analysis of psychiatric capacity, commitment filings and deaths.

Reads the CSVs that analyze_openings.py --capacity-rule writes (run it for filings, suicide and drug_overdose first) and redraws them in the site's chart style.
Usage:  python3 make_analysis_figures.py [DATASET_DIR]
Output: DATASET_DIR/17_Statewide_analysis/Statewide_charts/ (published under Statewide overview)
Associations only. Death figures use CDC WONDER county counts; suppressed cells were never filled in.
"""
import os, sys, textwrap
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
_p = os.path.join(HERE, "dataset_path.txt")
DATA = os.path.abspath(os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else open(_p).read().strip()))
IN = os.path.join(DATA, "17_Statewide_analysis", "Hospital_openings_analysis", "capacity_rule")
OUT = os.path.join(DATA, "17_Statewide_analysis", "Statewide_charts")   # published under Statewide overview
os.makedirs(OUT, exist_ok=True)

# Okabe-Ito colorblind-safe palette; every series also has its own marker shape
BLUE, ORANGE, SLATE, INK, MUTED, GRID = "#0072B2", "#D55E00", "#000000", "#222222", "#666666", "#e6e6e6"
BAND = "#e3eef7"
MARK = {BLUE: "o", SLATE: "^", ORANGE: "s"}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11.5, "axes.edgecolor": "#bbbbbb",
                     "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED})
SRC = ("Sources: Indiana ICOR trial court statistics; CDC WONDER (NCHS); U.S. Census; IDOH Hospital Service Reports; "
       "CMS Provider of Services. Analysis by Indiana Ward Watch.\nAssociations, not proof of cause.")
rd = lambda f: pd.read_csv(os.path.join(IN, f))
def pct(x):
    v = round((x - 1) * 100)
    return "0%" if v == 0 else f"{v:+d}%".replace("-", "−")

def header(f, title, sub, top=0.965, wrap=120):
    f.text(0.012, top, title, fontsize=15 if len(title) <= 85 else 13.5, weight="bold", color=INK, va="top")
    f.text(0.012, top - 0.065, "\n".join(textwrap.wrap(sub, wrap)), fontsize=10, color=MUTED, va="top")
    f.text(0.012, 0.012, SRC, fontsize=8.3, color="#888888", va="bottom", linespacing=1.3)

def style(ax):
    for s in ("top", "right"): ax.spines[s].set_visible(False)
    ax.grid(True, axis="y", color=GRID, lw=0.8); ax.set_axisbelow(True)

def event_panel(ax, es, summ, color, title, xlab):
    """Year-by-year rate ratios vs. comparison counties; year -1 is the reference (=1)."""
    es = pd.concat([es, pd.DataFrame([{"event_year": -1, "irr": 1.0, "lo95": 1.0, "hi95": 1.0}])]).sort_values("event_year")
    ax.axvspan(-0.5, 5.5, color="#f4f4f4", zorder=0)
    ax.axhline(1, color="#888888", lw=1.1)
    ref = es.event_year == -1
    ax.vlines(es.event_year[~ref], es.lo95[~ref], es.hi95[~ref], color=color, lw=2.2, alpha=0.5)
    ax.plot(es.event_year, es.irr, color=color, lw=1.4, alpha=0.6)
    ax.scatter(es.event_year[~ref], es.irr[~ref], s=46, color=color, marker=MARK[color], zorder=3)
    ax.scatter([-1], [1], s=46, facecolor="white", edgecolor=color, marker=MARK[color], zorder=3)
    ax.set_xticks(range(-4, 6)); ax.set_xlim(-4.6, 5.6); ax.set_xlabel(xlab, fontsize=10)
    s = summ.iloc[0]
    ax.set_title(title, fontsize=12.5, color=INK, loc="left", weight="bold")
    ax.text(0.02, 0.97, f"Years 0–5 average: {pct(s.post_avg_irr)}\n(95% CI {pct(s.post_lo95)} to {pct(s.post_hi95)})",
            transform=ax.transAxes, fontsize=9.8, color=INK, va="top")
    style(ax)

def lims(axes):
    lo = min(a.get_ylim()[0] for a in axes); hi = max(a.get_ylim()[1] for a in axes)
    for a in axes: a.set_ylim(min(lo, 0.5), hi * 1.08)

# ---------- Figure 1: after new psychiatric beds ----------
f = plt.figure(figsize=(13, 5.6), dpi=110)
axes = [f.add_axes([0.055 + 0.32 * k, 0.18, 0.27, 0.57]) for k in range(3)]
for ax, (o, c, t) in zip(axes, (("filings", BLUE, "Commitment filings"), ("suicide", SLATE, "Suicide deaths"),
                                ("drug_overdose", ORANGE, "Drug overdose deaths"))):
    summ = rd(f"event_study_{o}_summary.csv"); summ = summ[~summ.county_trends]
    event_panel(ax, rd(f"event_study_{o}.csv"), summ, c, t, "Years from the capacity rise (0 = first year)")
    s = summ.iloc[0]
    ax.text(0.98, 0.02, f"{int(s.n_treated_counties)} counties vs. {int(s.n_control_counties)} comparison counties",
            transform=ax.transAxes, fontsize=8.8, color=MUTED, ha="right", va="bottom")
lims(axes); axes[0].set_ylabel("Rate vs. comparison counties (1 = same)", fontsize=10)
header(f, "When psychiatric beds were added, commitment filings rose 38%; deaths changed little",
       "Counties where psychiatric beds rose by 10 or more vs. counties where they did not. Each dot is one year's rate "
       "relative to the year before the rise (open dot). Bars are 95% confidence intervals.")
f.savefig(os.path.join(OUT, "04_After_psychiatric_beds_were_added_filings_and_deaths.png"), facecolor="white"); plt.close(f)

# ---------- Figure 2: after filing surges (no new beds) ----------
f = plt.figure(figsize=(12, 5.6), dpi=110)
axes = [f.add_axes([0.065 + 0.48 * k, 0.18, 0.41, 0.57]) for k in range(2)]
for ax, (o, c, t) in zip(axes, (("suicide", SLATE, "Suicide deaths"), ("drug_overdose", ORANGE, "Drug overdose deaths"))):
    summ = rd(f"surge_study_{o}_summary.csv")
    event_panel(ax, rd(f"surge_study_{o}.csv"), summ, c, t, "Years from the filing surge (0 = first year)")
    s = summ.iloc[0]
    ax.text(0.98, 0.02, f"{int(s.n_treated_counties)} surge counties vs. {int(s.n_control_counties)} comparison counties",
            transform=ax.transAxes, fontsize=8.8, color=MUTED, ha="right", va="bottom")
lims(axes); axes[0].set_ylabel("Rate vs. comparison counties (1 = same)", fontsize=10)
header(f, "Where commitment filings surged, suicide and overdose deaths did not fall",
       "Counties whose commitment filing rate doubled from its 2011–2013 level with no new beds vs. counties with neither. "
       "Each dot is one year's rate relative to the year before the surge (open dot). Bars are 95% confidence intervals.", wrap=125)
f.savefig(os.path.join(OUT, "05_After_commitment_filing_surges_suicide_and_overdose.png"), facecolor="white"); plt.close(f)

# ---------- Figure 3: every estimate in one place ----------
def rows(o):
    es = rd(f"event_study_{o}_summary.csv"); su = rd(f"surge_study_{o}_summary.csv")
    sct = rd(f"surge_study_{o}_county_trends_summary.csv"); pool = rd(f"vs_pooled_controls_{o}_summary.csv").iloc[0]
    r = lambda lab, s, a, b, c: (lab, s[a], s[b], s[c])
    e0, e1 = es[~es.county_trends].iloc[0], es[es.county_trends].iloc[0]
    return [("After a capacity rise: vs. all comparison counties combined", pool.pooled_post_irr, pool.pooled_lo95, pool.pooled_hi95),
            r("After a capacity rise: county-by-county comparison", e0, "post_avg_irr", "post_lo95", "post_hi95"),
            r("After a capacity rise: allowing county trends", e1, "post_avg_irr", "post_lo95", "post_hi95"),
            r("After a filing surge (no new beds)", su.iloc[0], "post_avg_irr", "post_lo95", "post_hi95"),
            r("After a filing surge: allowing county trends", sct.iloc[0], "post_avg_irr", "post_lo95", "post_hi95")]

f = plt.figure(figsize=(14, 5.8), dpi=110)
axes = [f.add_axes([0.335 + 0.335 * k, 0.17, 0.26, 0.62]) for k in range(2)]
for k, (ax, (o, c, t)) in enumerate(zip(axes, (("suicide", SLATE, "Suicide deaths"), ("drug_overdose", ORANGE, "Drug overdose deaths")))):
    R = rows(o)[::-1]; y = range(len(R))
    ax.axvspan(0.6, 1.0, color=BAND, zorder=0)
    ax.text(0.62, len(R) - 0.45, "← fewer deaths", fontsize=9, color=BLUE, va="center")
    ax.axvline(1, color="#888888", lw=1.1)
    for i, (lab, v, lo, hi) in zip(y, R):
        ax.hlines(i, lo, hi, color=c, lw=2.4, alpha=0.5); ax.scatter(v, i, s=50, color=c, marker=MARK[c], zorder=3)
        ax.text(1.03, i, pct(v), fontsize=10, color=INK, va="center", ha="left", transform=ax.get_yaxis_transform())
    ax.set_xlim(0.6, 1.8); ax.set_ylim(-0.6, len(R) - 0.1)
    ax.set_xticks([0.6, 0.8, 1.0, 1.2, 1.4, 1.6, 1.8]); ax.set_xticklabels(["−40%", "−20%", "0", "+20%", "+40%", "+60%", "+80%"])
    ax.set_yticks(list(y)); ax.set_yticklabels([lab for lab, *_ in R] if k == 0 else [], fontsize=10)
    ax.set_title(t, fontsize=12.5, color=INK, loc="left", weight="bold"); ax.set_xlabel("Change in death rate vs. comparison counties", fontsize=10)
    for s in ("top", "right"): ax.spines[s].set_visible(False)
    ax.grid(True, axis="x", color=GRID, lw=0.8); ax.set_axisbelow(True)
header(f, "Across five methods, no consistent drop in deaths where commitments rose",
       "Five ways of measuring the same question. Dots are estimates; lines are 95% confidence intervals. "
       "A protective effect would fall in the shaded area.", wrap=125)
f.savefig(os.path.join(OUT, "06_All_estimates_suicide_and_overdose_deaths.png"), facecolor="white"); plt.close(f)
print("3 figures written to", OUT)
