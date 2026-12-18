#!/bin/bash
# Refresh every public data source and rebuild the dataset tables, in order. Run from anywhere:
#   ./refresh_data.sh            downloads only what is new (each script skips a release it already has)
#   ./refresh_data.sh --force    downloads everything again
# Does not publish: run ./publish.sh afterwards.
# CDC WONDER blocks scripts, so CDC tables are rebuilt from the saved raw pages (no network);
# new CDC queries are made in a web browser and imported with: python3 fetch_cdc_wonder.py --import FILE
set -euo pipefail
cd "$(dirname "$0")"
F="${1:-}"
step(){ echo; echo "== $*"; }

step "CMS Provider of Services: hospital certification dates, psychiatric units"
python3 fetch_cms_pos.py $F
step "CMS psychiatric facility quality measures (Care Compare)"
python3 fetch_cms_ipf.py $F
step "CMS hospital enrollments and owners"
python3 fetch_cms_owners.py $F
step "IDOH hospital service reports (psychiatric beds by hospital, all licensed hospitals)"
# Reads the saved reports. To check IDOH for new years' reports too: python3 fetch_idoh_service_reports.py
python3 fetch_idoh_service_reports.py --from-raw
step "IDOH consumer reports: accreditation and deemed status"
python3 fetch_idoh_consumer_reports.py $F
step "Facility profiles for general hospitals with psychiatric units (facilities.json)"
python3 make_profiles.py
step "Medicare cost reports (from the CMS files in the dataset)"
python3 make_cost_reports.py
step "CMS QCOR national hospital 2567 workbook (~250 MB; downloaded only when CMS updates it)"
python3 fetch_qcor.py $F
step "CMS inspection findings for general hospitals with psychiatric units (from the national QCOR file in the dataset)"
python3 extract_qcor.py
step "CMS-2567 inspection report PDFs (skips ones already downloaded)"
python3 fetch_2567s.py
step "CDC WONDER death statistics (rebuilt from saved raw pages)"
python3 fetch_cdc_wonder.py --from-raw-available
D=$(cat dataset_path.txt); D="${D/#\~/$HOME}"
step "Statewide analysis: psychiatric capacity, commitment filings and deaths (about 3 minutes)"
for o in filings suicide drug_overdose; do python3 analyze_openings.py "$D" --capacity-rule --outcome $o --plan-approved > /dev/null; done
python3 make_analysis_figures.py "$D"
step "Charts (after the analysis: the statewide chart uses its bed table)"
python3 make_charts.py "$D" "$D/07_Stats_charts"
step "Raw data manifest (RAW_DATA_MANIFEST.csv, RAW_DATA.md)"
python3 make_raw_manifest.py
echo; echo "Done. Review the changes, then run ./publish.sh"
