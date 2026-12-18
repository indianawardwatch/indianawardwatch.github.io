"""Download Indiana suicide and drug-overdose death counts from CDC WONDER into the dataset.

Usage:
  python3 fetch_cdc_wonder.py [DATASET_DIR]              # query WONDER, save every raw response, write the CSVs
  python3 fetch_cdc_wonder.py [DATASET_DIR] --check      # query WONDER, compare with the CSVs already there, write nothing
  python3 fetch_cdc_wonder.py [DATASET_DIR] --from-raw   # no network: rebuild the CSVs from the saved raw responses
  python3 fetch_cdc_wonder.py [DATASET_DIR] --combine    # no network: rebuild only the combined county-year CSV
  python3 fetch_cdc_wonder.py [DATASET_DIR] --from-raw-available
                                                          # no network: add every saved raw page to the CSVs
  python3 fetch_cdc_wonder.py [DATASET_DIR] --import BUNDLE.json
                                                          # no network: save pages fetched in a web browser
                                                          # ({"pages": {query name: html}, "log": [...]}) as raw files,
                                                          # then add them to the CSVs, keeping rows they don't cover
  python3 fetch_cdc_wonder.py --selftest                 # offline test (no network)

Everything goes to DATASET_DIR/15_Mortality_statistics/:
  ../_raw_data/cdc_wonder/   (DATASET_DIR/_raw_data/cdc_wonder; kept off the website)
      <query>.html.gz   each results page exactly as CDC WONDER returned it (it ends with WONDER's own
                        notes and citation listing the query), one per query
      queries.jsonl     one line per query: name, dataset, time retrieved (UTC), every form field sent
  CDC_WONDER_Indiana_suicide_overdose_deaths_by_county_2011-2024.csv
      every Indiana county + state total, by year: suicide, drug_overdose
  CDC_WONDER_Indiana_overdose_deaths_by_psychiatric_drug_class_2011-2024.csv
      overdose deaths involving each drug class, by year for every county and the state, plus
      Tippecanoe County pooled over 2011-2017 and 2018-2024
  CDC_WONDER_Indiana_pooled_county_groups_2011-2024.csv
      yearly totals for groups of counties (pooled before CDC applies suppression), used by the
      analysis plan: counties with no new psychiatric hospital, filing-surge counties, etc.
  Indiana_deaths_by_county_and_year_2011-2024.csv
      the one table to read: a row per county (and Indiana) per year, a column per measure

Definitions (county of residence; underlying cause of death):
  suicide        = injury intent "Suicide"
  drug_overdose  = drug poisonings of any intent (X40-X44, X60-X64, X85, Y10-Y14; CDC standard)
  drug classes   = ICD-10 T-codes anywhere on the death certificate, among drug-overdose deaths.
                   Classes overlap: one death can involve several drugs and count in several columns.
Years: 2011-2017 from dataset D77 (Multiple Cause of Death 1999-2020); 2018-2024 from D157 (2018-2024, Single Race).

CDC WONDER's API does not allow county-level queries, so this script fills in WONDER's web form the way
a browser does (agree to the data use terms, then submit the request form). By running it you agree to
those terms: health statistical use only; never publish counts or rates based on 9 or fewer deaths
(WONDER shows them as "Suppressed"; never back-calculate them); make no attempt to identify anyone.

Only the Python standard library is used. WONDER rate-limits (HTTP 429): requests are spaced out and
retried, so a full run (78 queries) takes about 20-25 minutes.
"""
import csv, datetime, gzip, html, tempfile, http.cookiejar, io, json, os, re, sys, time, urllib.parse, urllib.request
from html.parser import HTMLParser

BASE = "https://wonder.cdc.gov"
LANDING = {"D77": "/mcd-icd10.html", "D157": "/mcd-icd10-expanded.html"}
SUICIDE_OR_OD_CODES = ([f"X{n}" for n in range(40, 45)] + [f"X{n}" for n in range(60, 85)] + ["X85"] +
                       [f"Y{n}" for n in range(10, 15)] + ["Y87.0"])   # U03 (terrorism suicide) left out: none in Indiana county data
PERIODS = {"D77": list(range(2011, 2018)), "D157": list(range(2018, 2025))}
# Earlier years for the death analyses only (suicide and overdose by county, statewide and county groups): gives counties
# whose capacity rose in 2012 the four years before it that the analysis plan's window needs. Same dataset as D77.
EARLY = ("D77early", "D77", list(range(2007, 2011)))
STATE_FIPS, TIPP_FIPS = "18", "18157"
PAUSE, RETRY_WAIT, RETRIES = 12, 90, 5

DRUG_CLASSES = {   # ICD-10 multiple-cause T-codes; codes on separate lines = "any of"
    "benzodiazepines": (["T42.4"], []),
    "benzodiazepines_with_opioid": (["T42.4"], ["T40.0", "T40.1", "T40.2", "T40.3", "T40.4", "T40.6"]),
    "antidepressants": (["T43.0", "T43.1", "T43.2"], []),
    "antipsychotics": (["T43.3", "T43.4", "T43.5"], []),
    "other_sedative_hypnotics": (["T42.3", "T42.6", "T42.7"], []),
    "psychostimulants_incl_methamphetamine": (["T43.6"], []),
    "any_psychiatric_drug_class_above_excl_stimulants": (["T42.3", "T42.4", "T42.6", "T42.7", "T43.0", "T43.1", "T43.2", "T43.3", "T43.4", "T43.5"], []),
}
COUNTY_CSV = "CDC_WONDER_Indiana_suicide_overdose_deaths_by_county_2011-2024.csv"
DRUG_CSV = "CDC_WONDER_Indiana_overdose_deaths_by_psychiatric_drug_class_2011-2024.csv"
GROUP_CSV = "CDC_WONDER_Indiana_pooled_county_groups_2011-2024.csv"
COMBINED_CSV = "Indiana_deaths_by_county_and_year_2011-2024.csv"
RAW_SUBDIR = ("_raw_data", "cdc_wonder")   # "_raw_data" is in facilities.json exclude_patterns: never copied to the site

COUNTIES = {'18001': 'Adams', '18003': 'Allen', '18005': 'Bartholomew', '18007': 'Benton', '18009': 'Blackford', '18011': 'Boone', '18013': 'Brown', '18015': 'Carroll', '18017': 'Cass', '18019': 'Clark', '18021': 'Clay', '18023': 'Clinton', '18025': 'Crawford', '18027': 'Daviess', '18029': 'Dearborn', '18031': 'Decatur', '18033': 'De Kalb', '18035': 'Delaware', '18037': 'Dubois', '18039': 'Elkhart', '18041': 'Fayette', '18043': 'Floyd', '18045': 'Fountain', '18047': 'Franklin', '18049': 'Fulton', '18051': 'Gibson', '18053': 'Grant', '18055': 'Greene', '18057': 'Hamilton', '18059': 'Hancock', '18061': 'Harrison', '18063': 'Hendricks', '18065': 'Henry', '18067': 'Howard', '18069': 'Huntington', '18071': 'Jackson', '18073': 'Jasper', '18075': 'Jay', '18077': 'Jefferson', '18079': 'Jennings', '18081': 'Johnson', '18083': 'Knox', '18085': 'Kosciusko', '18087': 'Lagrange', '18089': 'Lake', '18091': 'La Porte', '18093': 'Lawrence', '18095': 'Madison', '18097': 'Marion', '18099': 'Marshall', '18101': 'Martin', '18103': 'Miami', '18105': 'Monroe', '18107': 'Montgomery', '18109': 'Morgan', '18111': 'Newton', '18113': 'Noble', '18115': 'Ohio', '18117': 'Orange', '18119': 'Owen', '18121': 'Parke', '18123': 'Perry', '18125': 'Pike', '18127': 'Porter', '18129': 'Posey', '18131': 'Pulaski', '18133': 'Putnam', '18135': 'Randolph', '18137': 'Ripley', '18139': 'Rush', '18141': 'St. Joseph', '18143': 'Scott', '18145': 'Shelby', '18147': 'Spencer', '18149': 'Starke', '18151': 'Steuben', '18153': 'Sullivan', '18155': 'Switzerland', '18157': 'Tippecanoe', '18159': 'Tipton', '18161': 'Union', '18163': 'Vanderburgh', '18165': 'Vermillion', '18167': 'Vigo', '18169': 'Wabash', '18171': 'Warren', '18173': 'Warrick', '18175': 'Washington', '18177': 'Wayne', '18179': 'Wells', '18181': 'White', '18183': 'Whitley'}
_F = {v: k for k, v in COUNTIES.items()}
# County groups fixed in the analysis plan (Dec 15, 2026). Pooled totals avoid CDC's small-count suppression.
NEW_HOSPITAL = [_F[c] for c in ("Tippecanoe", "Marion", "Marshall", "Allen", "St. Joseph", "Madison", "Lake", "Clark", "Hendricks", "Johnson")]
SURGE = [_F[c] for c in ("Adams", "Delaware", "Elkhart", "Greene", "Hancock", "Jasper", "Jefferson", "Knox", "Kosciusko", "La Porte",
                         "Lawrence", "Monroe", "Putnam", "Ripley", "Shelby", "Starke", "Sullivan", "Vermillion", "Vigo", "Warrick", "Wayne", "Wells", "Whitley")]
NO_NEW = [f for f in COUNTIES if f not in NEW_HOSPITAL]
# New psychiatric capacity (plan amendment, Dec 15, 2026): a new freestanding psychiatric hospital OR a new
# general-hospital psychiatric unit (CMS POS unit effective date) in 2012-2023.
NEW_CAPACITY = NEW_HOSPITAL + [_F[c] for c in ("Elkhart", "Fayette")]
UNIT_CLOSURE_CONTROLS = [_F[c] for c in ("Adams", "Hancock", "Howard", "Jay", "La Porte", "Morgan", "Vanderburgh", "Wayne")]
NO_NEW_CAP = [f for f in COUNTIES if f not in NEW_CAPACITY]
SURGE_CAP = [f for f in SURGE if f not in NEW_CAPACITY]
# DRAFT capacity rule (analysis plan, "Psychiatric inpatient capacity", Dec 16, 2026; not yet approved):
# treated = county psychiatric beds rise >= 10 and stay up (IDOH service reports + CMS), from the analysis script's --capacity-rule.
# If the rule or its threshold changes, regenerate these lists and re-run the four capacity-rule group queries.
CAP_RISE = [_F[c] for c in ("Allen", "Elkhart", "Hendricks", "Johnson", "Lake", "Madison", "Marion", "Marshall", "St. Joseph",
                            "Tippecanoe", "Vigo", "Wayne")]
CAP_LOSS = [_F[c] for c in ("Hancock", "Morgan", "Vanderburgh")]
SURGE_CAPRULE = [_F[c] for c in ("Adams", "Clark", "Delaware", "Greene", "Hancock", "Jasper", "Jefferson", "Knox", "Kosciusko", "La Porte",
                                 "Lawrence", "Monroe", "Putnam", "Ripley", "Shelby", "Starke", "Sullivan", "Vermillion", "Warrick", "Wells", "Whitley")]
NO_CAP_RISE = [f for f in COUNTIES if f not in CAP_RISE]
GROUPS = {
    # draft primary (capacity rule)
    "no_capacity_rise": NO_CAP_RISE,
    "no_capacity_rise_no_capacity_loss": [f for f in NO_CAP_RISE if f not in CAP_LOSS],
    "filing_surge_no_capacity_rise": SURGE_CAPRULE,
    "no_capacity_rise_no_filing_surge": [f for f in NO_CAP_RISE if f not in SURGE_CAPRULE],
    # primary (new capacity = hospitals or units)
    "no_new_psychiatric_capacity": NO_NEW_CAP,
    "no_new_capacity_no_unit_closure": [f for f in NO_NEW_CAP if f not in UNIT_CLOSURE_CONTROLS],
    "filing_surge_no_new_capacity": SURGE_CAP,
    "no_new_capacity_no_filing_surge": [f for f in NO_NEW_CAP if f not in SURGE_CAP],
    # sensitivity: original definition (freestanding hospitals only)
    "no_new_psychiatric_hospital": NO_NEW,
    "filing_surge_no_new_hospital": SURGE,
    "no_new_hospital_no_filing_surge": [f for f in NO_NEW if f not in SURGE],
}


# ---------------- HTML helpers (stdlib only) ----------------
class FormParser(HTMLParser):
    """Collects every <form>: action and the values a browser would submit by default."""
    def __init__(self):
        super().__init__(convert_charrefs=True); self.forms = []; self._sel = None; self._ta = None
    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == "form": self.forms.append({"action": a.get("action", ""), "fields": []})
        if not self.forms: return
        F = self.forms[-1]["fields"]
        if tag == "input":
            t = (a.get("type") or "text").lower()
            if not a.get("name") or t in ("submit", "button", "image", "reset"): return
            if t in ("radio", "checkbox") and "checked" not in a: return
            F.append([a["name"], a.get("value", "")])
        elif tag == "select": self._sel = {"name": a.get("name"), "multi": "multiple" in a, "opts": [], "chosen": []}
        elif tag == "option" and self._sel is not None:
            v = a.get("value"); self._sel["opts"].append(v)
            if "selected" in a: self._sel["chosen"].append(v)
        elif tag == "textarea": self._ta = [a.get("name"), ""]
    def handle_data(self, d):
        if self._ta is not None: self._ta[1] += d
    def handle_endtag(self, tag):
        if not self.forms: return
        F = self.forms[-1]["fields"]
        if tag == "select" and self._sel:
            s = self._sel; chosen = s["chosen"] or (s["opts"][:1] if not s["multi"] else [])
            if s["name"]: F.extend([s["name"], v] for v in chosen)
            self._sel = None
        elif tag == "textarea" and self._ta:
            if self._ta[0]: F.append(self._ta)
            self._ta = None

class TableParser(HTMLParser):
    """All tables as lists of rows of cell text (rowspan handled later by the caller)."""
    def __init__(self):
        super().__init__(convert_charrefs=True); self.tables = []; self._stack = []; self._cell = None
    def handle_starttag(self, tag, a):
        if tag == "table": self._stack.append([]);
        elif tag == "tr" and self._stack: self._stack[-1].append([])
        elif tag in ("td", "th") and self._stack and self._stack[-1]: self._cell = ""
    def handle_data(self, d):
        if self._cell is not None: self._cell += d
    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._stack and self._stack[-1]:
            self._stack[-1][-1].append(" ".join(self._cell.split())); self._cell = None
        elif tag == "table" and self._stack: self.tables.append(self._stack.pop())

def _cells(html_row):
    out = []
    for m in re.finditer(r"<t([hd])([^>]*)>(.*?)</t[hd]>", html_row, re.S):
        txt = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<br\s*/?>", " ", m.group(3))))
        out.append(" ".join(txt.split()))
    return out

def parse_results_page(page):
    """Rows of a real WONDER results page. The column headers there sit in a table nested inside the
    header row, and the data rows are in the <tbody> that follows; a place cell spans its year rows.
    Returns None if the page has no such table."""
    i = page.find("Crude Rate Per 100,000")
    if i < 0: return None
    j = page.find("<tbody", i)
    k = page.find("</tbody>", j)
    if j < 0 or k < 0: return None
    out, place = [], None
    for m in re.finditer(r"<tr[^>]*>(.*?)</tr>", page[j:k], re.S):
        c = _cells(m.group(1))
        if not c: continue
        if not re.match(r"^\d{4}$", c[0]):              # starts with a place: "Tippecanoe County, IN (18157)" / "Indiana (18)"
            pm = re.match(r"^(.*?)(?:, IN)? \((\d+)\)$", c[0])
            if not pm: continue                               # e.g. a "Total" row
            place = (pm.group(1), pm.group(2)); c = c[1:]
        if place is None: continue
        if re.match(r"^\d{4}$", c[0]):
            year, rest = c[0], c[1:]
        else:
            year, rest = "", c
        if len(rest) < 2: continue
        out.append({"name": place[0], "fips": place[1], "year": year,
                    "deaths": rest[0].replace(",", ""), "population": rest[1].replace(",", "")})
    return out or None

def parse_results(page):
    """Rows of the WONDER results table as dicts: place (name, fips), year, deaths, population.
    Handles the merged (rowspan) first column: rows that start with a year inherit the place above."""
    real = parse_results_page(page)
    if real: return real
    tp = TableParser(); tp.feed(page)
    for t in tp.tables:
        if not t or not t[0]: continue
        head = " ".join(t[0])
        if re.match(r"^(State|County) Year Deaths", head) or re.match(r"^(State|County) Deaths", head):
            has_year = " Year " in f" {head} "
            out, place = [], None
            for r in t[1:]:
                if not r: continue
                if not re.match(r"^\d{4}", r[0]):
                    m = re.match(r"^(.*?)(?:, IN)? \((\d+)\)$", r[0]); place = (m.group(1), m.group(2)) if m else (r[0], ""); r = r[1:]
                if place is None or not r: continue
                if has_year:
                    if not re.match(r"^\d{4}", r[0]) or len(r) < 3: continue
                    year, deaths, pop = r[0][:4], r[1], r[2]
                else:
                    if len(r) < 2: continue
                    year, deaths, pop = "", r[0], r[1]
                out.append({"name": place[0], "fips": place[1], "year": year,
                            "deaths": deaths.replace(",", ""), "population": pop.replace(",", "")})
            return out
    raise RuntimeError("no results table in response" + (" (" + message(page) + ")" if message(page) else ""))

def message(page):
    m = re.search(r"<title>\s*WONDER Message\s*</title>", page, re.I)
    return "WONDER returned a message page instead of results" if m else ""


# ---------------- network ----------------
class Wonder:
    def __init__(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.forms = {}
    def _req(self, url, data=None):
        body = urllib.parse.urlencode(data, doseq=True).encode() if data is not None else None
        for attempt in range(RETRIES):
            try:
                req = urllib.request.Request(url, body)
                with self.op.open(req, timeout=180) as r: return r.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < RETRIES - 1:
                    print(f"  rate limited; waiting {RETRY_WAIT}s", file=sys.stderr); time.sleep(RETRY_WAIT); continue
                raise
    def request_form(self, ds):
        """Agree to the data use terms and return the request form (action, default fields)."""
        if ds in self.forms: return self.forms[ds]
        fp = FormParser(); fp.feed(self._req(BASE + LANDING[ds]))
        agree = next(f for f in fp.forms if "datarequest" in f["action"])
        fields = agree["fields"] + [["action-I Agree", "I Agree"]]
        fp2 = FormParser(); fp2.feed(self._req(urllib.parse.urljoin(BASE, agree["action"]), fields))
        form = next(f for f in fp2.forms if "datarequest" in f["action"] and any(k == "B_1" for k, _ in f["fields"]))
        self.forms[ds] = form; time.sleep(PAUSE); return form
    def query(self, ds, raw=None, label=None, **kw):
        """Submit one request. With raw=<folder>, save the response page and log the exact fields sent."""
        form = self.request_form(ds)
        url = urllib.parse.urljoin(BASE, form["action"]); fields = build_query(form["fields"], ds, **kw)
        page = self._req(url, fields)
        if raw:
            os.makedirs(raw, exist_ok=True)
            with gzip.open(os.path.join(raw, label + ".html.gz"), "wt", encoding="utf-8") as f: f.write(page)
            with open(os.path.join(raw, "queries.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"query": label, "dataset": ds, "url": re.sub(r";jsessionid=[^?]*", "", url),
                                    "retrieved_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                    "fields": fields}) + "\n")
        time.sleep(PAUSE); return parse_results(page)

def overrides(name):
    """The form fields one named query changes from WONDER's defaults (used when the queries are run in a browser)."""
    Q = next(q for q in queries() if q["name"] == name)
    return build_query([], Q["ds"], **Q["q"])

def build_query(defaults, ds, fips, years, by_county=False, by_year=True, measure="drug_overdose", mcd=None, mcd_and=None):
    """Form fields for one WONDER request, starting from the form's own defaults."""
    p = [list(x) for x in defaults]
    def setv(name, *values):
        nonlocal p
        p = [x for x in p if x[0] != name] + [[name, v] for v in values]
    setv("B_1", f"{ds}.V9-level2" if by_county else f"{ds}.V9-level1")
    setv("B_2", f"{ds}.V1-level1" if by_year else "*None*")
    for b in ("B_3", "B_4", "B_5"): setv(b, "*None*")
    setv(f"F_{ds}.V9", *([fips] if isinstance(fips, str) else fips)); setv("O_location", f"{ds}.V9")
    setv(f"F_{ds}.V1", *[str(y) for y in years])
    if measure == "suicide_or_overdose":      # union of the CDC suicide and drug-overdose underlying-cause codes (a drug suicide counts once)
        setv("O_ucd", f"{ds}.V2"); setv(f"F_{ds}.V2", *SUICIDE_OR_OD_CODES)
    elif measure == "suicide":
        setv("O_ucd", f"{ds}.V22"); setv(f"V_{ds}.V22", "2")
    else:
        setv("O_ucd", f"{ds}.V25"); setv(f"F_{ds}.V25", "D1", "D2", "D3", "D4")
    if mcd:
        setv("O_mcd", f"{ds}.V13"); setv(f"V_{ds}.V13", "\n".join(mcd)); setv(f"V_{ds}.V13_AND", "\n".join(mcd_and or []))
    setv("O_show_totals", "false"); setv("O_show_suppressed", "true"); setv("O_show_zeros", "true")
    setv("action-Send", "Send")
    return p


# ---------------- the queries and the tables built from them ----------------
def queries():
    """Every WONDER request, with a stable name (the raw file is saved under that name)."""
    Q = []
    for item in ("drug_overdose", "suicide"):
        for label, ds, yrs in [(k, k, v) for k, v in PERIODS.items()] + [EARLY]:
            Q.append(dict(name=f"{item}_{label}_by_county", ds=ds, kind="county", item=item, q=dict(fips=STATE_FIPS, years=yrs, by_county=True, measure=item)))
            Q.append(dict(name=f"{item}_{label}_indiana", ds=ds, kind="state", item=item, q=dict(fips=STATE_FIPS, years=yrs, measure=item)))
            for g, members in GROUPS.items():
                Q.append(dict(name=f"{item}_{label}_group_{g}", ds=ds, kind="group", group=g, item=item, q=dict(fips=members, years=yrs, measure=item)))
    for ds, yrs in PERIODS.items():               # Tippecanoe only: suicide and overdose deaths together (fewer suppressed years)
        Q.append(dict(name=f"suicide_or_overdose_{ds}_tippecanoe", ds=ds, kind="county", item="suicide_or_overdose",
                      q=dict(fips=TIPP_FIPS, years=yrs, by_county=True, measure="suicide_or_overdose")))
        Q.append(dict(name=f"suicide_or_overdose_{ds}_indiana", ds=ds, kind="state", item="suicide_or_overdose",
                      q=dict(fips=STATE_FIPS, years=yrs, measure="suicide_or_overdose")))
    for cls, (codes, both) in DRUG_CLASSES.items():
        for ds, yrs in PERIODS.items():
            mc = dict(mcd=codes, mcd_and=both)
            Q.append(dict(name=f"od_{cls}_{ds}_by_county", ds=ds, kind="county", item=cls, q=dict(fips=STATE_FIPS, years=yrs, by_county=True, **mc)))
            Q.append(dict(name=f"od_{cls}_{ds}_indiana", ds=ds, kind="state", item=cls, q=dict(fips=STATE_FIPS, years=yrs, **mc)))
            Q.append(dict(name=f"od_{cls}_{ds}_tippecanoe_pooled", ds=ds, kind="county_period", item=cls, period=f"{yrs[0]}-{yrs[-1]}",
                          q=dict(fips=TIPP_FIPS, years=yrs, by_county=True, by_year=False, **mc)))
    return Q

def run_queries(W, raw, from_raw=False):
    """name -> parsed rows. Live: query WONDER and save each raw page. from_raw: parse the saved pages."""
    out = {}
    if not from_raw and os.path.exists(os.path.join(raw, "queries.jsonl")):
        os.replace(os.path.join(raw, "queries.jsonl"), os.path.join(raw, "queries_previous_run.jsonl"))
    for i, Q in enumerate(queries(), 1):
        if from_raw:
            with gzip.open(os.path.join(raw, Q["name"] + ".html.gz"), "rt", encoding="utf-8") as f: out[Q["name"]] = parse_results(f.read())
        else:
            print(f"[{i}/{len(queries())}] {Q['name']}", file=sys.stderr)
            out[Q["name"]] = W.query(Q["ds"], raw=raw, label=Q["name"], **Q["q"])
    return out

def tables(res):
    county, drug, group = [], [], []
    for Q in queries():
        for r in res.get(Q["name"], []):
            if Q["item"] in ("drug_overdose", "suicide", "suicide_or_overdose"):
                if Q["kind"] == "county": county.append(["county", r["fips"], r["name"], r["year"], Q["item"], r["deaths"], r["population"], Q["ds"]])
                elif Q["kind"] == "state": county.append(["state", STATE_FIPS, "Indiana", r["year"], Q["item"], r["deaths"], r["population"], Q["ds"]])
                else: group.append([Q["group"], len(GROUPS[Q["group"]]), r["year"], Q["item"], r["deaths"], r["population"], Q["ds"]])
            else:
                if Q["kind"] == "county": drug.append(["county", r["fips"], r["name"], r["year"], Q["item"], r["deaths"], r["population"], Q["ds"]])
                elif Q["kind"] == "state": drug.append(["state", STATE_FIPS, "Indiana", r["year"], Q["item"], r["deaths"], r["population"], Q["ds"]])
                else: drug.append(["county_pooled", TIPP_FIPS, r["name"], Q["period"], Q["item"], r["deaths"], r["population"], Q["ds"]])
    H = ["level", "fips", "name", "year", "measure", "deaths", "population", "cdc_wonder_dataset"]
    HD = ["level", "fips", "name", "year_or_period", "drug_class", "deaths", "population", "cdc_wonder_dataset"]
    HG = ["county_group", "n_counties", "year", "measure", "deaths", "population", "cdc_wonder_dataset"]
    return {COUNTY_CSV: (H, county), DRUG_CSV: (HD, drug), GROUP_CSV: (HG, sorted(group))}

MEASURE_COLS = [("suicide", "suicide_deaths"), ("drug_overdose", "drug_overdose_deaths"),
                ("suicide_or_overdose", "suicide_or_drug_overdose_deaths")] + \
               [(c, "overdose_deaths_involving_" + c) for c in DRUG_CLASSES]

def combined(out):
    """One row per county (and Indiana) per year, one column per measure, from the CSVs in `out`.
    Cells: a count, "Suppressed" (CDC hides 1-9 deaths), or empty (not in the downloaded data)."""
    val, pop = {}, {}
    for fn, col in ((COUNTY_CSV, "measure"), (DRUG_CSV, "drug_class")):
        p = os.path.join(out, fn)
        if not os.path.exists(p): continue
        for r in csv.DictReader(open(p, newline="")):
            yr = r.get("year") or r.get("year_or_period")
            if r["level"] not in ("county", "state") or not re.fullmatch(r"\d{4}", yr or ""): continue
            k = (r["fips"], yr); val[k + (r[col],)] = r["deaths"]
            if r["population"] and col == "measure": pop[k] = r["population"]
    keys = sorted({k[:2] for k in val}, key=lambda k: (k[0] == STATE_FIPS, COUNTIES.get(k[0], "Indiana"), k[1]))
    rows = [[f, "Indiana (state total)" if f == STATE_FIPS else COUNTIES.get(f, f) + " County", y, pop.get((f, y), "")] +
            [val.get((f, y, m), "") for m, _ in MEASURE_COLS] for f, y in keys]
    b = io.StringIO(); w = csv.writer(b, lineterminator="\n")
    w.writerow(["fips", "county", "year", "population"] + [c for _, c in MEASURE_COLS]); w.writerows(rows)
    return b.getvalue()

TIPP_VS_IN_CSV = "Tippecanoe_vs_Indiana_suicide_or_drug_overdose_deaths_2011-2024.csv"

def tippecanoe_vs_indiana(out):
    """Suicide or drug overdose deaths (each death once), Tippecanoe vs Indiana, counts and rates per 100,000.
    Published on the Statewide overview (key figures chart). Only years with a count of 10 or more are written."""
    p = os.path.join(out, COUNTY_CSV)
    if not os.path.exists(p): return None
    v = {}
    for r in csv.DictReader(open(p, newline="")):
        if r["measure"] != "suicide_or_overdose" or r["fips"] not in (TIPP_FIPS, STATE_FIPS): continue
        if r["deaths"].isdigit() and int(r["deaths"]) >= 10 and r["population"].isdigit():
            v[(r["fips"], r["year"])] = (int(r["deaths"]), int(r["population"]))
    years = sorted({y for _, y in v})
    if not years: return None
    rows = []
    for y in years:
        row = [y]
        for f in (TIPP_FIPS, STATE_FIPS):
            d = v.get((f, y)); row += [d[0], d[1], round(d[0] / d[1] * 1e5, 1)] if d else ["", "", ""]
        rows.append(row)
    H = ["Year", "Tippecanoe_deaths", "Tippecanoe_population", "Tippecanoe_per_100k", "Indiana_deaths", "Indiana_population", "Indiana_per_100k"]
    open(os.path.join(out, TIPP_VS_IN_CSV), "w", newline="").write(to_csv(H, rows))
    return len(rows)

def import_bundle(bundle, raw):
    """Save pages fetched in a browser (one JSON file: {"pages": {name: html}, "log": [query records]}) as raw files."""
    B = json.load(open(bundle, encoding="utf-8")); os.makedirs(raw, exist_ok=True)
    names = {q["name"] for q in queries()}
    for name, page in B["pages"].items():
        if name not in names: raise SystemExit(f"unknown query name in bundle: {name}")
        parse_results(page)   # refuses a page without a results table
        with gzip.open(os.path.join(raw, name + ".html.gz"), "wt", encoding="utf-8") as f: f.write(page)
    with open(os.path.join(raw, "queries.jsonl"), "a", encoding="utf-8") as f:
        for rec in B.get("log", []):
            if rec["query"] in B["pages"]: f.write(json.dumps(rec) + "\n")
    print(f"saved {len(B['pages'])} raw pages to {raw}")

def merge_into(path, header, rows):
    """Add/replace rows in an existing CSV (key = every column but deaths, population, dataset)."""
    keyc = [h for h in header if h not in ("deaths", "population", "cdc_wonder_dataset")]
    old = list(csv.DictReader(open(path, newline=""))) if os.path.exists(path) else []
    for r in old:   # older files labeled Tippecanoe's pooled periods "county"
        if r.get("level") == "county" and "-" in str(r.get("year_or_period", "")): r["level"] = "county_pooled"
    new = [dict(zip(header, map(str, r))) for r in rows]
    nk = {tuple(r[k] for k in keyc) for r in new}
    kept = [r for r in old if tuple(r.get(k, "") for k in keyc) not in nk]
    allr = [[r.get(h, "") for h in header] for r in kept] + [[r[h] for h in header] for r in new]
    open(path, "w", newline="").write(to_csv(header, allr))
    return len(new), len(kept)


def to_csv(header, rows):
    b = io.StringIO(); w = csv.writer(b, lineterminator="\n"); w.writerow(header); w.writerows(sorted(rows, key=lambda r: [str(x) for x in r])); return b.getvalue()

def compare(new, path):
    if not os.path.exists(path): print(f"  {os.path.basename(path)}: no existing file to compare"); return True
    key = lambda r: tuple(r[k] for k in r if k not in ("deaths", "population", "cdc_wonder_dataset"))
    old = {key(r): r["deaths"] for r in csv.DictReader(open(path, newline=""))}
    neu = {key(r): r["deaths"] for r in csv.DictReader(io.StringIO(new))}
    diff = [(k, old.get(k), neu.get(k)) for k in sorted(set(old) | set(neu)) if old.get(k) != neu.get(k)]
    print(f"  {os.path.basename(path)}: {len(neu)} rows, {len(diff)} differ from the existing file")
    for d in diff[:15]: print("   ", d)
    return not diff


# ---------------- offline self-test ----------------
def selftest():
    fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "fixtures")
    # The saved CDC WONDER form page (~430 KB) is kept out of the public repo (.gitignore).
    # To run this check, save https://wonder.cdc.gov/mcd-icd10-provisional.html (after agreeing
    # to the terms) as tests/fixtures/wonder_D157_form.html.
    fpath = os.path.join(fx, "wonder_D157_form.html")
    if not os.path.exists(fpath):
        print("form: fixture missing (kept out of the repo), skipped")
    else:
        fp = FormParser(); fp.feed(open(fpath, encoding="utf-8").read())
        form = next(f for f in fp.forms if any(k == "B_1" for k, _ in f["fields"]))
        q = dict((k, v) for k, v in build_query(form["fields"], "D157", STATE_FIPS, [2018, 2019], by_county=True, mcd=["T42.4", "T43.6"]))
        assert "datarequest/D157" in form["action"], form["action"]
        assert q["B_1"] == "D157.V9-level2" and q["F_D157.V9"] == "18" and q["V_D157.V13"] == "T42.4\nT43.6", q
        assert q["O_ucd"] == "D157.V25" and q["action-Send"] == "Send"
        print(f"form: ok ({len(form['fields'])} default fields)")
    for name, want in (("wonder_D157_results_county.html", ("Tippecanoe County", "18157", "2018", "43")),
                       ("wonder_D157_results_state.html", ("Indiana", "18", "2018", "1079"))):
        p = os.path.join(fx, name)
        if not os.path.exists(p): print(f"{name}: fixture missing, skipped"); continue
        rows = parse_results(open(p, encoding="utf-8").read())
        hit = [r for r in rows if (r["name"], r["fips"], r["year"]) == want[:3]]
        assert hit and hit[0]["deaths"] == want[3], (name, hit[:1], len(rows))
        print(f"{name}: ok ({len(rows)} rows; {want[0]} {want[2]} = {want[3]})")
    print("selftest passed")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--selftest" in sys.argv: selftest(); sys.exit(0)
    here = os.path.dirname(os.path.abspath(__file__))
    data = os.path.abspath(os.path.expanduser(args[0] if args else open(os.path.join(here, "dataset_path.txt")).read().strip()))
    out = os.path.join(data, "15_Mortality_statistics"); os.makedirs(out, exist_ok=True)
    raw = os.path.join(data, *RAW_SUBDIR); ok = True
    if "--import" in sys.argv or "--from-raw-available" in sys.argv:
        if "--import" in sys.argv: import_bundle(sys.argv[sys.argv.index("--import") + 1], raw)
        have = {f[:-8] for f in os.listdir(raw) if f.endswith(".html.gz")}
        res = {}
        for Q in queries():
            if Q["name"] in have:
                with gzip.open(os.path.join(raw, Q["name"] + ".html.gz"), "rt", encoding="utf-8") as f: res[Q["name"]] = parse_results(f.read())
        for fn, (h, rows) in tables(res).items():
            if rows:
                n, k = merge_into(os.path.join(out, fn), h, rows); print(f"{fn}: {n} rows from raw pages, {k} kept from before")
    elif "--combine" not in sys.argv:
        check = "--check" in sys.argv
        res = run_queries(None if "--from-raw" in sys.argv else Wonder(),
                          tempfile.mkdtemp() if check else raw, from_raw="--from-raw" in sys.argv)
        for fn, (h, rows) in tables(res).items():
            text = to_csv(h, rows); path = os.path.join(out, fn)
            if check: ok = compare(text, path) and ok
            else: open(path, "w", newline="").write(text); print(f"wrote {path}")
    if "--check" not in sys.argv:
        path = os.path.join(out, COMBINED_CSV); open(path, "w", newline="").write(combined(out)); print(f"wrote {path}")
        n = tippecanoe_vs_indiana(out)
        if n: print(f"wrote {os.path.join(out, TIPP_VS_IN_CSV)} ({n} years)")
    sys.exit(0 if ok else 1)
