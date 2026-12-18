#!/usr/bin/env python3
"""Accreditation and deemed status for every facility with an IDOH hospital license, from IDOH consumer reports.

Each licensed Indiana hospital has an IDOH consumer report page (in.gov/health/reports/QAMIS/hosdir/Hos_<FacId>.htm).
Its "Hospital accreditation status" table lists the accrediting organization, the accreditation dates and whether the
accreditation is "deemed": CMS accepts the accreditor's surveys in place of routine state certification surveys, so a
deemed hospital is inspected by the state for Medicare mainly when there is a complaint or a validation survey.
Accredited and deemed are separate: a hospital can be accredited without using it for deemed status.

Raw pages are kept in DATASET/_raw_data/idoh_consumer_reports/ (not published); a dated copy of each, unaltered, is
archived for the site in DATASET/05_Reports/IDOH_Hospital_Consumer_Reports/IDOH_consumer_reports_as_published/
(a new copy only when IDOH's page changes).
Output: DATASET/11_Ownership_records/IDOH_hospital_accreditation_and_deemed_status.csv (one row per accreditation),
read by make_profiles.py.

  python3 fetch_idoh_consumer_reports.py [DATASET] [--force]     # download pages older than 7 days (or all with --force)
  python3 fetch_idoh_consumer_reports.py [DATASET] --from-raw    # re-read saved pages only
  python3 fetch_idoh_consumer_reports.py --selftest
"""
import csv, html, json, os, re, sys, time, urllib.request

URL = "https://www.in.gov/health/reports/QAMIS/hosdir/Hos_{}.htm"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = "IDOH_hospital_accreditation_and_deemed_status.csv"
COLS = ["idoh_facid", "ccn", "facility", "accrediting_organization", "accreditor_code", "accreditation_effective",
        "accreditation_expires", "deemed", "idoh_page_posted", "source_url"]


def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=60) as r: return r.read().decode("utf-8", "replace")
        except Exception as e:
            if i == tries - 1 or "404" in str(e): raise
            time.sleep(3 * (i + 1))


def cell(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s)).strip()


def parse(page):
    """-> (posted date, [ {organization, code, effective, expires, deemed} ]) from one consumer report page."""
    posted = re.search(r"Posted to the Web on:\s*(?:<[^>]+>\s*)*([\d/]+)", page)
    rows = []
    m = re.search(r"Deemed \(Y/N\).*?<tbody>(.*?)</tbody>", page, re.S | re.I)
    if m:
        for tr in re.findall(r"<tr>(.*?)</tr>", m.group(1), re.S | re.I):
            td = [cell(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
            if len(td) >= 4 and td[0] and not re.match(r"no data", td[0], re.I):
                code = re.search(r"\(([A-Z]{2,6})\)\s*$", td[0])
                rows.append({"organization": td[0], "code": code.group(1) if code else "", "effective": td[1],
                             "expires": td[2], "deemed": {"yes": "Yes", "y": "Yes", "no": "No", "n": "No"}.get(td[3].lower(), td[3])})
    return (posted.group(1) if posted else ""), rows


def parse_license(page):
    """-> {license_number, license_id, license_expires, hospital_type} from the HOSPITAL INFORMATION table.
    IDOH fills these for hospitals it licenses; freestanding psychiatric hospitals (licensed by DMHA) are blank."""
    g = lambda lab: cell((re.search(r'<td class="label">\s*' + lab + r'\s*</td>\s*<td>(.*?)</td>', page, re.S | re.I) or [None, ""])[1])
    return {"license_number": g("HOSPITAL license number"), "license_id": g("HOSPITAL license Id"),
            "license_expires": g("License expiration date"), "hospital_type": g("Type of HOSPITAL")}


LICENSE_OUT = "IDOH_hospital_license_status.csv"
LICENSE_COLS = ["idoh_facid", "ccn", "facility", "license_number", "license_expires", "hospital_type", "idoh_page_posted", "source_url"]

ARCHIVE = os.path.join("05_Reports", "IDOH_Hospital_Consumer_Reports", "IDOH_consumer_reports_as_published")


def archive_page(data, f, page, posted):
    """Keep a dated copy of each facility's consumer report, byte-for-byte as IDOH served it (government records are
    posted unaltered). A new copy is added only when IDOH's page changes, so the folder is a history of the page."""
    import hashlib
    d = os.path.join(data, ARCHIVE); os.makedirs(d, exist_ok=True)
    fid = str(f["idoh_facid"]).zfill(6)
    body = page.encode("utf-8")
    h = hashlib.sha256(body).hexdigest()
    for fn in os.listdir(d):
        if fn.startswith(f"IDOH_{fid}_") and hashlib.sha256(open(os.path.join(d, fn), "rb").read()).hexdigest() == h:
            return False
    m = re.match(r"(\d+)/(\d+)/(\d{4})", posted or "")
    date = f"posted-{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else "retrieved-" + time.strftime("%Y-%m-%d")
    name = re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9]+", "_", f["name"])).strip("_")[:60]
    dest = os.path.join(d, f"IDOH_{fid}_{name}_consumer_report_{date}.htm")
    if os.path.exists(dest): dest = dest[:-4] + "_retrieved-" + time.strftime("%Y-%m-%d") + ".htm"
    open(dest, "wb").write(body)
    return True


def main(argv):
    if "--selftest" in argv: return selftest()
    arg = next((a for a in argv if not a.startswith("-")), "")
    data = os.path.abspath(os.path.expanduser(arg or open(os.path.join(HERE, "dataset_path.txt")).read().strip()))
    raw = os.path.join(data, "_raw_data", "idoh_consumer_reports"); os.makedirs(raw, exist_ok=True)
    fac = [f for f in json.load(open(os.path.join(HERE, "facilities.json")))["facilities"] if f.get("idoh_facid")]
    rows, lic_rows, missing, n_arch = [], [], [], 0
    for f in fac:
        fid = str(f["idoh_facid"]).zfill(6)
        p = os.path.join(raw, f"Hos_{fid}.htm")
        stale = not os.path.exists(p) or time.time() - os.path.getmtime(p) > 7 * 86400
        if "--from-raw" not in argv and (stale or "--force" in argv):
            try:
                body = get(URL.format(fid)); open(p + ".part", "w", encoding="utf-8").write(body); os.replace(p + ".part", p)
                time.sleep(0.5)
            except Exception as e:
                print(f"  {f['name']}: {e}", flush=True)
        if not os.path.exists(p): missing.append(f["name"]); continue
        page = open(p, encoding="utf-8").read()
        posted, acc = parse(page)
        L = parse_license(page)
        lic_rows.append([fid, f.get("ccn", ""), f["name"], L["license_number"], L["license_expires"], L["hospital_type"], posted, URL.format(fid)])
        n_arch += 1 if archive_page(data, f, page, posted) else 0
        for a in acc or [{"organization": "", "code": "", "effective": "", "expires": "", "deemed": ""}]:
            rows.append([fid, f.get("ccn", ""), f["name"], a["organization"], a["code"], a["effective"], a["expires"],
                         a["deemed"], posted, URL.format(fid)])
    out = os.path.join(data, "11_Ownership_records", OUT)
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(COLS); w.writerows(rows)
    with open(os.path.join(data, "11_Ownership_records", LICENSE_OUT), "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(LICENSE_COLS); w.writerows(lic_rows)
    print(f"wrote {LICENSE_OUT}: {sum(1 for r in lic_rows if r[3])} with an IDOH license number, of {len(lic_rows)}")
    n_acc = len({r[0] for r in rows if r[3]}); n_deem = len({r[0] for r in rows if r[7] == "Yes"})
    print(f"wrote {out}: {len({r[0] for r in rows})} facilities, {n_acc} accredited, {n_deem} deemed")
    if missing: print("no IDOH page saved for:", ", ".join(missing))
    print(f"archived {n_arch} new or changed consumer report pages (unaltered) in {ARCHIVE}")


def selftest():
    page = """<p>Posted to the Web on: 12/3/2026</p> ... <table class="section-table"> <thead> <tr> <th>Accreditation Organization</th>
    <th>Effective date of accreditation</th> <th>Expiration date of accreditation</th> <th>Deemed (Y/N)</th> </tr> </thead>
    <tbody> <tr> <td>The Joint Commission (TJC)</td> <td>10/19/2018</td> <td></td> <td>Yes</td> </tr>
    <tr> <td>Accreditation Commission for Health Care (ACHC)</td> <td>2/13/2026</td> <td>2/13/2029</td> <td>No</td> </tr> </tbody> </table>"""
    posted, rows = parse(page)
    assert posted == "12/3/2026" and len(rows) == 2, (posted, rows)
    assert parse('Posted to the Web on:</span> <span class="value">11/5/2026</span>')[0] == "11/5/2026"
    assert rows[0] == {"organization": "The Joint Commission (TJC)", "code": "TJC", "effective": "10/19/2018", "expires": "", "deemed": "Yes"}, rows[0]
    assert rows[1]["code"] == "ACHC" and rows[1]["deemed"] == "No"
    assert parse("<th>Deemed (Y/N)</th></tr></thead><tbody><tr><td>No data available</td><td></td><td></td><td></td></tr></tbody>")[1] == []
    L = parse_license('<td class="label">HOSPITAL license number</td>\n<td>25-005051-1</td> <td class="label">License expiration date</td> <td>12/31/2026</td> <td class="label">Type of HOSPITAL</td> <td>Hospital SHORT TERM</td>')
    assert L == {"license_number": "25-005051-1", "license_id": "", "license_expires": "12/31/2026", "hospital_type": "Hospital SHORT TERM"}, L
    print("selftest passed")


if __name__ == "__main__":
    main(sys.argv[1:])
