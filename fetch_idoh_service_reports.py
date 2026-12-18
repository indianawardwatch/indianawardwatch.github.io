#!/usr/bin/env python3
"""Pull IDOH Hospital Service Reports (State Form 49476) and extract psychiatric utilization.

Every licensed Indiana hospital files this report each year under IC 16-21-6. Its
"Hospital Service Utilization" table has a Psychiatric line (set-up beds, discharges,
patient days, charges) and a Substance Abuse line. Unlike the CMS psych-unit fields,
it does not depend on how the hospital bills Medicare, so it shows inpatient
psychiatric units that CMS lists as closed or never lists at all (e.g. Franciscan
Health Dyer, which reports 87 psychiatric beds while CMS shows its unit closed in 2002).

Raw PDFs are kept in DATASET/_raw_data/idoh_service_reports/<year>/ (not published).
Output: DATASET/11_Ownership_records/IDOH_hospital_service_reports_psychiatric_lines_<first>-<last>.csv

  python3 fetch_idoh_service_reports.py [DATASET] [--years 2014-2024] [--force]
  python3 fetch_idoh_service_reports.py [DATASET] --from-raw     # re-parse saved PDFs only
  python3 fetch_idoh_service_reports.py --selftest
Needs pdftotext (brew install poppler); tesseract (brew install tesseract) for the few reports with unreadable fonts.
"""
import csv, glob, html, json, os, re, subprocess, sys, time, urllib.parse, urllib.request

BASE = "https://www.in.gov"
# 2019 on: first pattern; 2014-2018: the last. Links look like /dA/<id>/<name>.pdf?language_id=1
INDEX = ["/health/cshcr/reports-on-healthcare-facilities/hospital-reports/{y}-hospital-service-reports",
         "/health/cshcr/reports-on-health-care-facilities/hospital-reports/{y}-hospital-service-reports/",
         "/health/cshcr/acute-and-continuing-care/hospital-general-licensing-and-certification-program/{y}-hospital-service-reports/"]
LINES = ("Psychiatric", "Substance Abuse")
# Mistyped provider numbers the automatic repairs cannot resolve, checked by hand against CMS names and addresses.
CCN_FIXES = {"155819": "150104",     # Witham Hospital, Lebanon
             "711501": "150024"}     # Eskenazi Health, Indianapolis
NUM = r"\$?\s*([\d,]+)"
ROW = re.compile(r"^\s*(%s)\s+%s\s+%s\s+%s\s+%s" % ("|".join(LINES), NUM, NUM, NUM, NUM), re.M)
ANYROW = re.compile(r"^\s*[A-Z][A-Za-z/ &-]{2,40}?\s+[\d,]+\s+[\d,]+\s+[\d,]+\s+\$?\s*[\d,]+\s*$", re.M)


def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=60) as r: return r.read()
        except Exception as e:
            if i == tries - 1 or "404" in str(e): raise          # a missing file will not appear on retry
            time.sleep(3 * (i + 1))


def links(year):
    for pat in INDEX:
        try: page = get(BASE + pat.format(y=year)).decode("utf-8", "replace")
        except Exception: continue
        found = sorted({urllib.parse.urljoin(BASE, html.unescape(h)) for h in re.findall(r'href="([^"]+?\.pdf[^"]*)"', page, re.I)
                        if not re.search(r"org.?chart", urllib.parse.unquote(h), re.I)})
        if found: return found
    return []


def parse(text):
    n = lambda s: int(s.replace(",", ""))
    out = {"provider": "", "hospital": "", "year": "", "county": ""}
    for k, pat in (("hospital", r"Name:[ \t]*(\S.*)"), ("provider", r"Provider #:\s*([\d-]+)"),
                   ("year", r"Year:\s*(\d{4})"), ("county", r"County:\s*(.+)")):
        m = re.search(pat, text)
        if m: out[k] = m.group(1).strip()
    if not out["hospital"] or out["hospital"].startswith("Provider"):     # pdftotext puts the name above "Name:"
        m = re.search(r"([^\n]+)\n\s*Name:\s*\n", text)
        out["hospital"] = m.group(1).strip() if m else ""
    m = re.search(r"Mental Disorders\s+([\d,]+)", text)                 # outpatient encounters, ICD-9 section
    out["outpatient_mental_disorder_encounters"] = n(m.group(1)) if m else ""
    out["hospital"] = re.sub(r"^Hospital\s+", "", out["hospital"].replace("\xad", "-")).strip()
    digits = out["provider"].replace("-", "")
    out["ccn"] = digits.zfill(6) if len(digits) >= 5 else ""          # "15-" alone: number wrapped; file name used instead
    for m in ROW.finditer(text):
        key = m.group(1).lower().replace(" ", "_")
        out[f"{key}_beds"], out[f"{key}_discharges"], out[f"{key}_patient_days"], out[f"{key}_charges"] = map(n, m.groups()[1:])
    return out


def archive_pdfs(rows, raw, bh):
    """Policy: government-published records are posted unaltered.
    Copy every report of each facility on the site (facilities.json), and of every hospital with a psychiatric-lines
    table, into its folder, byte-for-byte as IDOH published it (no redaction, metadata kept). """
    import shutil
    here = os.path.dirname(os.path.abspath(__file__))
    on = {f["ccn"] for f in json.load(open(os.path.join(here, "facilities.json")))["facilities"] if f.get("ccn")}
    # also every hospital with its own psychiatric-lines table, so each extracted table sits next to its sources
    on |= {m.group(1) for fn in (os.listdir(bh) if os.path.isdir(bh) else []) for m in [re.match(r"CCN(\d{6})_.*\.csv$", fn)] if m}
    n, used = 0, set()
    for r in sorted(rows, key=lambda r: (str(r["report_page_year"]), r["file"])):
        if r.get("ccn_checked") != "yes" or r["ccn"] not in on: continue
        src = os.path.join(raw, str(r["report_page_year"]), r["file"])
        d = os.path.join(bh, f"CCN{r['ccn']}_IDOH_Hospital_Service_Reports_as_published")
        listed = "" if str(r["year"]) == str(r["report_page_year"]) else f"_listed_with_{r['report_page_year']}_reports"
        base = os.path.join(d, f"CCN{r['ccn']}_IDOH_Hospital_Service_Report_{r['year']}{listed}")
        dest, k = base + ".pdf", 2
        while dest in used: dest, k = f"{base}_filing_{k}.pdf", k + 1      # a second report for the same year
        used.add(dest)
        if os.path.exists(dest) and os.path.getsize(dest) == os.path.getsize(src) and open(dest, "rb").read() == open(src, "rb").read(): continue
        os.makedirs(d, exist_ok=True); shutil.copyfile(src, dest); n += 1
    if n: print(f"archived {n} report PDFs (unaltered) for facilities on the site")


def stem(fn):
    """Same hospital across years: file name without year, CCN, form words and punctuation."""
    k = re.sub(r"\.pdf$|HSR|SF49476|Service|\b(19|20)\d{2}\b|15[0-9A-Z]\d{3}", " ", fn, flags=re.I)
    return re.sub(r"[^a-z]", "", k.lower())


def fix_ids(rows, raw):
    """Hospitals mistype their provider number and year. A CCN must be in the CMS list (when the POS file is
    saved); otherwise the CCN this hospital used in its other years' reports (same file-name stem) is used.
    A year more than 1 off the index page year is replaced by the page year. Changes are recorded."""
    import gzip, json, collections
    posf = os.path.join(os.path.dirname(raw), "cms_pos", "2023-12_IN_hospitals.json.gz")
    known = {r["PRVDR_NUM"] for r in json.load(gzip.open(posf))} if os.path.exists(posf) else None
    ok = lambda c: bool(re.fullmatch(r"15[0-9A-Z]\d{3}", c or "")) and (known is None or c in known)
    by = collections.defaultdict(collections.Counter)
    for r in rows:                                   # OCR misreads digits: trust the file name's CCN and the page year
        if r.get("read_by") == "OCR":
            f = CCN_FIXES.get(r.get("ccn_in_file_name", ""), r.get("ccn_in_file_name", ""))
            r["ccn_ocr"] = r["ccn"]
            r["ccn"] = f                                  # OCR'd numbers are not trusted; no file-name CCN -> unresolved
            if str(r.get("year")) not in (str(r["report_page_year"]), str(int(r["report_page_year"]) - 1)):
                r["year_as_typed_in_report"] = r.get("year"); r["year"] = r["report_page_year"]
    typed = {id(r): r["ccn"] for r in rows}
    for r in rows:                                   # 1) the report's own number, else the file name's, if either is real
        f = r.get("ccn_in_file_name", "")
        r["ccn"] = r["ccn"] if ok(r["ccn"]) else (f if ok(f) else r["ccn"])
        if ok(r["ccn"]): by[stem(r["file"])][r["ccn"]] += 1
    import difflib
    names = {}
    if known is not None:
        names = {r["PRVDR_NUM"]: r["FAC_NAME"] for r in json.load(gzip.open(posf)) if r.get("PGM_TRMNTN_CD") == "00"}
    clean = lambda n: re.sub(r"\b(INC|LLC|THE|HOSPITAL|HEALTH|CENTER|MEDICAL|REGIONAL|INDIANA UNIVERSITY|IU)\b|[^A-Z ]", " ", str(n).upper()).split()
    for r in rows:                                   # 2) else the number this hospital used in its other years
        if not ok(r["ccn"]):
            alt = by[stem(r["file"])].most_common(1)
            if alt: r["ccn"] = alt[0][0]
        if not ok(r["ccn"]):                         # 3) obvious slips: "015001"/"15001" -> "150001"
            d = re.sub(r"\D", "", r["ccn"] or "")
            for c in ("15" + d[-4:], "150" + d[-3:]):
                if len(d) >= 4 and ok(c) and difflib.SequenceMatcher(None, " ".join(clean(r["hospital"])), " ".join(clean(names.get(c, "")))).ratio() > 0.5:
                    r["ccn"] = c; break
        key = " ".join(clean(r["hospital"]))
        if not ok(r["ccn"]) and names and len(key) >= 4:   # 4) closest CMS name, only if clearly the same hospital
            cand = {c: " ".join(clean(n)) for c, n in names.items() if len(" ".join(clean(n))) >= 4}
            best = max(cand, key=lambda c: difflib.SequenceMatcher(None, key, cand[c]).ratio())
            if difflib.SequenceMatcher(None, key, cand[best]).ratio() >= 0.8: r["ccn"] = best
        r["ccn"] = CCN_FIXES.get(r["ccn"], r["ccn"])
        if r["ccn"] != typed[id(r)]: r["ccn_as_typed_in_report"] = typed[id(r)]
        y, py = r.get("year"), r["report_page_year"]   # only impossible years are replaced (a 2018 report can sit on the 2020 page)
        if not (str(y).isdigit() and 2005 <= int(y) <= int(py) + 1):
            r["year_as_typed_in_report"] = y; r["year"] = py
        r["ccn_checked"] = "yes" if ok(r["ccn"]) else "NO"


def pdftext(path):
    return subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True).stdout


def ocrtext(path):
    """For PDFs whose fonts have no text mapping (pdftotext returns garbage): OCR the first two pages using tesseract."""
    import shutil, tempfile
    if not (shutil.which("tesseract") and shutil.which("pdftoppm")): return ""
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["pdftoppm", "-r", "200", "-f", "1", "-l", "2", "-png", path, os.path.join(d, "p")], capture_output=True)
        return "\n".join(subprocess.run(["tesseract", os.path.join(d, f), "-", "--psm", "6"], capture_output=True, text=True).stdout
                         for f in sorted(os.listdir(d)))


def main(argv):
    if "--selftest" in argv: return selftest()
    here = os.path.dirname(os.path.abspath(__file__))
    arg = next((a for a in argv if not a.startswith("-") and not re.match(r"\d{4}", a)), "")
    data = os.path.abspath(os.path.expanduser(arg or open(os.path.join(here, "dataset_path.txt")).read().strip()))
    m = re.search(r"--years\s+(\d{4})-(\d{4})", " ".join(argv))
    years = range(int(m.group(1)), int(m.group(2)) + 1) if m else range(2014, 2025)
    raw = os.path.join(data, "_raw_data", "idoh_service_reports")
    if "--from-raw" not in argv:
        for y in years:
            urls = links(y)
            print(f"{y}: {len(urls)} reports listed", flush=True)
            d = os.path.join(raw, str(y)); os.makedirs(d, exist_ok=True)
            dead = os.path.join(raw, "dead_links.txt")                # links IDOH lists but no longer serves (404)
            known_dead = set(open(dead).read().split()) if os.path.exists(dead) else set()
            for u in urls:
                if u in known_dead and "--force" not in argv: continue
                f = os.path.join(d, re.sub(r"[^\w.-]+", "_", urllib.parse.unquote(os.path.basename(urllib.parse.urlparse(u).path))))
                if os.path.exists(f) and os.path.getsize(f) > 0 and "--force" not in argv: continue
                try:
                    body = get(u)                                   # write only after a full, successful download
                    open(f + ".part", "wb").write(body); os.replace(f + ".part", f); time.sleep(0.5)
                except Exception as e:
                    print("  failed", u, e)
                    if "404" in str(e): open(dead, "a").write(u + "\n")
                    if "403" in str(e): sys.exit("in.gov refused the download (403). Tell Claude; the reports can be fetched another way.")
    rows, bad = [], []
    for y in sorted(d for d in os.listdir(raw) if d.isdigit()) if os.path.isdir(raw) else []:
        for fn in sorted(os.listdir(os.path.join(raw, y))):
            if not fn.lower().endswith(".pdf") or os.path.getsize(os.path.join(raw, y, fn)) == 0: continue
            if not re.search(r"HSR|SF49476|Service", fn, re.I): continue          # stray links on the index pages
            cache = os.path.join(raw, "_text", y, fn + ".txt")          # extracted text is kept, so re-reads are quick
            if os.path.exists(cache) and os.path.getmtime(cache) >= os.path.getmtime(os.path.join(raw, y, fn)):
                how, t = open(cache, encoding="utf-8").read().split("\n", 1)
            else:
                t, how = pdftext(os.path.join(raw, y, fn)), "text"
                if not ANYROW.search(t):
                    t, how = ocrtext(os.path.join(raw, y, fn)), "OCR"
                os.makedirs(os.path.dirname(cache), exist_ok=True)
                open(cache, "w", encoding="utf-8").write(how + "\n" + t)
            r = parse(t)
            r["read_by"] = how
            r["report_page_year"], r["file"] = y, fn
            nums = [int(x.replace(",", "")) for row in ANYROW.findall(t) for x in re.findall(r"[\d,]+", row)[-4:] if x.replace(",", "").isdigit()]
            r["blank_report"] = "yes" if nums and not any(nums) else ""     # every line 0: form left blank, not "no beds"
            m = re.search(r"[_-](\d{5,8})[_-]", fn)                # file names often carry a CCN (sometimes mistyped)
            r["ccn_in_file_name"] = m.group(1) if m else ""
            if not r["ccn"]:
                m = re.search(r"Provider #:\s*15-?\s*\n?\s*(\d{4})", t)
                if m: r["ccn"] = "15" + m.group(1)
            r["table_read"] = "yes" if ANYROW.search(t) else "NO"
            (rows if (r.get("ccn") or r.get("hospital")) and r["table_read"] == "yes" else bad).append(r)
    fix_ids(rows, raw)
    if bad: print(f"could not read the service table in {len(bad)} files (layout differs?):", ", ".join(b["file"] for b in bad[:10]))
    if not rows: sys.exit("nothing parsed")
    cols = ["report_page_year", "year", "ccn", "hospital", "county"] + \
           [f"{k}_{f}" for k in ("psychiatric", "substance_abuse") for f in ("beds", "discharges", "patient_days", "charges")] + ["outpatient_mental_disorder_encounters", "ccn_checked", "ccn_as_typed_in_report", "year_as_typed_in_report", "read_by", "blank_report", "file"]
    ys = sorted(r["report_page_year"] for r in rows)
    out = os.path.join(data, "11_Ownership_records", f"IDOH_hospital_service_reports_psychiatric_lines_{ys[0]}-{ys[-1]}.csv")
    for old in glob.glob(os.path.join(data, "11_Ownership_records", "IDOH_hospital_service_reports_psychiatric_lines_*.csv")):
        if old != out:                                        # an earlier, shorter year range: move it aside
            dest = os.path.join(data, "_to_delete", "superseded_service_report_tables"); os.makedirs(dest, exist_ok=True)
            os.replace(old, os.path.join(dest, os.path.basename(old)))
    with open(out, "w", newline="") as fh:
        w = csv.DictWriter(fh, cols, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    bh = os.path.join(data, "11_Ownership_records", "IDOH_hospital_service_reports_by_hospital")
    os.makedirs(bh, exist_ok=True)
    by = {}
    for r in rows:
        if r.get("ccn_checked") == "yes": by.setdefault(r["ccn"], []).append(r)
    for ccn, rs in by.items():                                 # one small file per hospital, linked from its profile
        if not any(r.get("psychiatric_beds") or r.get("psychiatric_discharges") for r in rs): continue
        rs = sorted(rs, key=lambda r: str(r.get("year")))
        nm = next((str(r["hospital"]) for r in reversed(rs) if r.get("hospital") and str(r["hospital"]) != "nan"), "")
        name = re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9]+", "_", nm.title())).strip("_")[:50] or "Hospital"
        fn = os.path.join(bh, f"CCN{ccn}_{name}_IDOH_Hospital_Service_Reports_psychiatric_lines.csv")
        with open(fn, "w", newline="") as fh:
            w = csv.DictWriter(fh, cols, extrasaction="ignore"); w.writeheader(); w.writerows(rs)
    archive_pdfs(rows, raw, bh)
    psych = [r for r in rows if r.get("psychiatric_discharges") or r.get("psychiatric_beds")]
    print(f"wrote {out}: {len(rows)} reports, {len(psych)} with psychiatric beds or discharges")


def selftest():
    t = """ISDH Hospital Service Report\nI. Hospital Information\nHospital\nName: FRANCISCAN HEALTH DYER\nProvider #: 15-0090\nCity: Dyer\nCounty: Lake\nYear: 2023\n
Medical/Surgical            0      6345        0   $259,327,097\nPsychiatric                87      1,481   15,249   $28,596,350\nSubstance Abuse              4       182      476    $1,245,499\n"""
    r = parse(t)
    assert r["ccn"] == "150090" and r["year"] == "2023" and r["county"] == "Lake", r
    assert (r["psychiatric_beds"], r["psychiatric_discharges"], r["psychiatric_patient_days"]) == (87, 1481, 15249), r
    assert r["substance_abuse_charges"] == 1245499, r
    assert ANYROW.search(t)
    print("selftest passed")


if __name__ == "__main__":
    main(sys.argv[1:])
