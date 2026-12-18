"""Regenerate the downloadable PDFs for Resources pages.

For every entry in static/resources.json with "pdf": true, renders resources.html?p=<slug>
from the local static/ folder (no internet needed) with the site's print styles and saves
static/<slug>.pdf. Run before build.py.

Usage:   python3 make_pdfs.py            # all pages marked "pdf": true
         python3 make_pdfs.py <slug> ... # only these pages
Setup (once):  pip3 install playwright && python3 -m playwright install chromium
"""
import functools, http.server, json, os, sys, threading
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
FOOTER = ('<div style="font-size:8px;width:100%;text-align:center;color:#555">'
          'Indiana Ward Watch &middot; Not legal or medical advice &middot; '
          '<span class="pageNumber"></span>/<span class="totalPages"></span></div>')

def main():
    pages = json.load(open(os.path.join(STATIC, "resources.json"), encoding="utf-8"))["pages"]
    want = set(sys.argv[1:])
    slugs = [p["slug"] for p in pages if p.get("pdf") and (not want or p["slug"] in want)]
    if not slugs:
        sys.exit("No matching pages with \"pdf\": true in static/resources.json")
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    handler = functools.partial(Quiet, directory=STATIC)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)  # local only, random free port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())  # offline: block outside requests
            for slug in slugs:
                page.goto(f"{base}/resources.html?p={slug}", wait_until="networkidle")
                page.wait_for_selector("#resources h1", timeout=15000)
                page.emulate_media(media="print")
                out = os.path.join(STATIC, f"{slug}.pdf")
                page.pdf(path=out, format="Letter", print_background=False, display_header_footer=True,
                         header_template="<div></div>", footer_template=FOOTER,
                         margin={"top": "0.7in", "bottom": "0.7in", "left": "0.75in", "right": "0.75in"})
                print(f"  {slug}.pdf  ({os.path.getsize(out) // 1024} KB)")
            browser.close()
    finally:
        srv.shutdown()

if __name__ == "__main__":
    main()
