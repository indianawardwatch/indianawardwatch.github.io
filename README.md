# indianawardwatch.github.io

Compiling public records related to patient abuse and neglect at U.S. psychiatric hospitals.


`link_archives.json` lists, for external sources, a Wayback Machine snapshot ("Archived") and any legal open-access copy listed by OpenAlex ("Free version"); the site shows them next to each link. It was filled in by hand from archive.org/wayback/available and api.openalex.org lookups (December 2026); add entries the same way when sources are added.

## Contents

This repo contains all the scripts required to both (a) obtain all raw data and (b) rebuild the website from scratch.

### Requirements

- Python 3.9 or newer.
- Python packages: `python3 -m pip install --user pandas numpy matplotlib openpyxl 'pagefind[bin]'`
  - `pandas`, `numpy`, `matplotlib`: charts and statistics (`make_charts.py`)
  - `openpyxl`: reads CMS's national inspection spreadsheet (`extract_qcor.py`)
  - `pagefind`: the site's full-text search index (`build.py`; skipped with a note if missing)
  - `reportlab` (optional): `make_pdfs.py`, PDFs of Resources pages
  - `playwright` (optional): `make_pdfs.py`
- Command-line tools (macOS: `brew install poppler tesseract`):
  - `poppler` (`pdftotext`, `pdftoppm`, `pdfinfo`): text from PDFs for search and for reading IDOH service reports
  - `tesseract`: OCR for scanned PDFs, screenshots and IDOH service reports with unreadable fonts
  - `curl` (built into macOS): downloads CMS-2567 PDFs (`fetch_2567s.py`)
- All download scripts use only the Python standard library.

### Building and viewing the site locally

The built site is in `docs/`, so a copy of the repository is enough to browse it offline (no dataset needed):

```
git clone https://github.com/indianawardwatch/indianawardwatch.github.io.git
cd indianawardwatch.github.io
python3 -m http.server 8000 --directory docs
```

Then open http://localhost:8000 in any browser. Serve it this way rather than opening html files, since some pages have javascript dependencies.

To rebuild `docs/` from the dataset, run `python3 build.py`. It copies the publishable files listed in `facilities.json`
into `docs/`, extracts searchable text from new PDFs, and builds the search index; then serve `docs/` as above to
preview the result.

### How to fetch the raw data yourself

```
./refresh_data.sh            # downloads only what is new; --force downloads everything again
```

This script runs, in order:

| Script | Source and what it writes | Output folder |
|---|---|---|
| `fetch_cms_pos.py` | CMS Provider of Services file (API): Medicare certification dates; general hospitals' psychiatric units | `11_Ownership_records/` |
| `fetch_cms_ipf.py` | CMS Inpatient Psychiatric Facility Quality Measures (Care Compare): statewide table and one file per facility | `16_CMS_psychiatric_quality_measures/` (+ `by_hospital/`) |
| `fetch_cms_owners.py` | CMS Hospital All Owners and Hospital Enrollments | `11_Ownership_records/` (+ `by_hospital/`) |
| `fetch_idoh_service_reports.py` | IDOH Hospital Service Reports (State Form 49476): psychiatric beds, discharges and patient days for every licensed hospital; per-hospital tables and report PDFs as published | `11_Ownership_records/` (+ `IDOH_hospital_service_reports_by_hospital/`) |
| `fetch_idoh_consumer_reports.py` | IDOH hospital consumer reports: accreditation and deemed status; a dated copy of each page as published (new copy only when IDOH changes it) | `11_Ownership_records/`, `05_Reports/IDOH_Hospital_Consumer_Reports/IDOH_consumer_reports_as_published/` |
| `make_profiles.py` | the files above, IDOH hospital list, cost reports: facility profiles | `facilities.json` (this repo) |
| `make_cost_reports.py` | CMS Hospital Provider Cost Report files (in `_raw_data/`) | `02_CMS_cost_reports/` (+ `by_hospital/`) |
| `fetch_qcor.py` | CMS QCOR full national hospital 2567 workbook (~250 MB; re-downloaded only when CMS's file changes) | `_raw_data/cms_qcor/` (not published) |
| `extract_qcor.py` | CMS QCOR national inspection file (in `_raw_data/`): general hospitals' findings, flagged psychiatric-related | `01_CMS_inspection_reports_2567/IN_general_hospitals_with_psychiatric_units/` |
| `fetch_2567s.py` | CMS QCOR: official CMS-2567 inspection PDFs | `01_CMS_inspection_reports_2567/by_survey/` |
| `fetch_cdc_wonder.py --from-raw-available` | saved CDC WONDER pages: suicide and overdose deaths by county, county groups, drug classes | `15_Mortality_statistics/` |
| `make_charts.py` | the tables above: charts per hospital and statewide | `07_Stats_charts/`, `17_Statewide_analysis/Statewide_charts/` (charts 1–3 and their data) |
| `analyze_openings.py --capacity-rule --outcome X` | psychiatric beds by county and year (IDOH service reports, CMS), court filings, CDC deaths: county analysis of capacity rises and filing surges (X = filings, suicide, drug_overdose; deaths also need `--plan-approved`) | `17_Statewide_analysis/Hospital_openings_analysis/capacity_rule/` (not published) |
| `make_analysis_figures.py` | the analysis results above: charts 4–6 | `17_Statewide_analysis/Statewide_charts/` |
| `make_raw_manifest.py` | everything in `_raw_data/`: list of raw inputs with checksums | `RAW_DATA.md`, `RAW_DATA_MANIFEST.csv` (this repo) |

Each download script saves the source files exactly as received in the dataset's `_raw_data/` folder (not published), and
builds the published tables in the output folders above from them. Two exceptions: `fetch_2567s.py` saves the CMS-2567 PDFs
directly into `01_CMS_inspection_reports_2567/by_survey/`, since the PDFs are the published records; and
`fetch_idoh_service_reports.py` keeps the original reports in `_raw_data/` and places unaltered copies in each
hospital's folder.

CDC WONDER does not allow scripted county-level queries, so CDC queries must be made in a web
browser and saved as raw pages; `python3 fetch_cdc_wonder.py --import FILE` adds them and `--from-raw` rebuilds every
CDC table from the saved pages.

`RAW_DATA.md` lists every raw source, where it comes from, and how to get it (one is a manual download: the CMS cost report files); `RAW_DATA_MANIFEST.csv` gives each
file's size and SHA-256 checksum, so a rebuild can be checked against the same inputs (`make_raw_manifest.py`).