#!/usr/bin/env python3
"""Download CMS QCOR's full national hospital 2567 (statement of deficiencies) workbook.

QCOR (qcor.cms.gov, Hospitals > Hospital 2567s) offers the whole dataset as one Excel file, all US hospitals, 2010 to
date (~250 MB). extract_qcor.py reads it to pull the findings of the hospitals on the site.

Saved as DATASET/_raw_data/cms_qcor/CMS_QCOR_Hospital_2567s_<years>_all_US.xlsx (not published: too large for GitHub).
A newer download replaces the older one, which is moved to _raw_data/cms_qcor/superseded/.

Uses curl (built into macOS): QCOR's server refuses the older TLS that some Python builds use (e.g. Xcode's 3.9).

  python3 fetch_qcor.py [DATASET]           # download if CMS's file differs in size from the saved one
  python3 fetch_qcor.py [DATASET] --force   # download again regardless
  python3 fetch_qcor.py --selftest
"""
import glob, os, re, shutil, subprocess, sys

URL = "https://qcor.cms.gov/downloadHospital2567"
HERE = os.path.dirname(os.path.abspath(__file__))


def local_name(disposition):
    """'attachment; filename="Hospital_2567s_2010_to_2026YTD.xlsx"' -> CMS_QCOR_Hospital_2567s_2010-2026YTD_all_US.xlsx"""
    m = re.search(r'filename="?Hospital_2567s_(\d{4})_to_(\w+?)\.xlsx', disposition or "")
    return f"CMS_QCOR_Hospital_2567s_{m.group(1)}-{m.group(2)}_all_US.xlsx" if m else "CMS_QCOR_Hospital_2567s_all_US.xlsx"


def headers():
    """Size and file name CMS is serving now, without downloading the body."""
    out = subprocess.run(["curl", "-sS", "-L", "-I", URL], capture_output=True, text=True, timeout=120)   # HEAD: QCOR has no range support
    if out.returncode: sys.exit(f"curl could not reach QCOR: {out.stderr.strip()}")
    h = {}
    for line in out.stdout.splitlines():
        k, _, v = line.partition(":")
        if v: h[k.strip().lower()] = v.strip()
    return int(h.get("content-length") or 0), h.get("content-disposition", "")


def main(argv):
    if "--selftest" in argv: return selftest()
    arg = next((a for a in argv if not a.startswith("-")), "")
    data = os.path.abspath(os.path.expanduser(arg or open(os.path.join(HERE, "dataset_path.txt")).read().strip()))
    d = os.path.join(data, "_raw_data", "cms_qcor"); os.makedirs(d, exist_ok=True)
    have = sorted(glob.glob(os.path.join(d, "CMS_QCOR_Hospital_2567s_*.xlsx")))
    size, disp = headers()
    if have and "--force" not in argv and size and os.path.getsize(have[-1]) == size:
        print(f"QCOR workbook unchanged ({size / 1e6:.0f} MB); using {os.path.basename(have[-1])} (--force to download again)")
        return
    dest = os.path.join(d, local_name(disp))
    print(f"downloading {os.path.basename(dest)} ({size / 1e6:.0f} MB) ...", flush=True)
    r = subprocess.run(["curl", "-sS", "-L", "--fail", "--retry", "3", "-o", dest + ".part", URL])
    if r.returncode: sys.exit("download failed; nothing replaced")
    got = os.path.getsize(dest + ".part")
    if size and got != size: sys.exit(f"download incomplete ({got} of {size} bytes); nothing replaced")
    for old in have:                                       # keep earlier versions out of the way, not deleted
        if os.path.abspath(old) != os.path.abspath(dest):
            os.makedirs(os.path.join(d, "superseded"), exist_ok=True)
            shutil.move(old, os.path.join(d, "superseded", os.path.basename(old)))
    os.replace(dest + ".part", dest)
    print(f"saved {dest}")


def selftest():
    assert local_name('attachment; filename="Hospital_2567s_2010_to_2026YTD.xlsx"') == "CMS_QCOR_Hospital_2567s_2010-2026YTD_all_US.xlsx"
    assert local_name("") == "CMS_QCOR_Hospital_2567s_all_US.xlsx"
    print("selftest passed")


if __name__ == "__main__":
    main(sys.argv[1:])
