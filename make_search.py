"""Build the site's full-text search index (Pagefind) into docs/pagefind/.

Called at the end of build.py; can also be run alone:  python3 make_search.py [DATASET_DIR]
Reads docs/data/site.json and the text files in DATASET/_search_text/ (see make_search_text.py).
PDFs are indexed page by page so results open at the right page.
Requires: pip3 install 'pagefind[bin]'   (if missing, the build skips search with a note)
"""
import asyncio, json, os, re, sys
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "docs")
PAGE = re.compile(r"^\[\[page (\d+)\]\]$", re.M)

def pages(text):
    """Split '[[page N]]' marked text into (page, text) pairs; unmarked text is page None."""
    parts = PAGE.split(text)
    if len(parts) == 1:
        return [(None, text)]
    return [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]

def records(dataset):
    site = json.load(open(os.path.join(DOCS, "data", "site.json"), encoding="utf-8"))
    tdir = os.path.join(dataset, "_search_text")
    for g in site["facilities"] + [site["context"]]:
        for c in g["categories"]:
            cat = re.sub(r"^\d+\.\s*", "", c["category"])
            for r in c["records"]:
                title = r["title"]
                meta = {"title": title, "facility": g["name"], "category": cat}
                filters = {"facility": [g["name"]], "category": [cat]}
                if r.get("ext") == "link":
                    url = r["url"]
                elif r.get("ext", "").lower() in ("pdf", "png", "jpg", "jpeg", "gif", "webp", "csv"):
                    url = f"/view.html?f={quote(r['file'])}"       # opens in the site's document viewer
                else:
                    url = "/" + quote(r["file"])
                base = f"{title}. {g['name']}. {cat}. {r.get('group', '')}"
                tp = os.path.join(tdir, r.get("source_path", "") + ".txt") if r.get("source_path") else None
                if tp and os.path.exists(tp):
                    for pg, txt in pages(open(tp, encoding="utf-8", errors="replace").read()):
                        txt = re.sub(r"[ \t]+", " ", txt).strip()
                        if not txt:
                            continue
                        m = dict(meta, title=f"{title} (page {pg})" if pg else title)
                        yield dict(url=f"{url}&p={pg}" if pg and r.get("ext") == "pdf" else url,
                                   content=f"{base}\n{txt}", meta=m, filters=filters)
                else:
                    yield dict(url=url, content=base, meta=meta, filters=filters)

def _no_poll_delay():
    """Pagefind's Python wrapper sleeps 0.1 s before reading each response (~10 records/s).
    Reading is already a blocking wait, so the sleep only slows things down; skip it."""
    import pagefind.service as pfs
    real = pfs.asyncio
    class _Fast:
        def __getattr__(self, name):
            return getattr(real, name)
        @staticmethod
        async def sleep(_t, *a, **k):
            await real.sleep(0)
    pfs.asyncio = _Fast()

def _serial_drain():
    # Python 3.9's asyncio fails (AssertionError) when several tasks wait on the same
    # stream's drain() at once, which the concurrent batches below do. Let them take turns.
    if sys.version_info >= (3, 10) or getattr(asyncio.StreamWriter, "_pbp_patched", False):
        return
    orig = asyncio.StreamWriter.drain
    async def drain(self):
        lock = self.__dict__.setdefault("_pbp_lock", asyncio.Lock())
        async with lock:
            await orig(self)
    asyncio.StreamWriter.drain = drain
    asyncio.StreamWriter._pbp_patched = True

async def build(dataset):
    from pagefind.index import PagefindIndex, IndexConfig
    _no_poll_delay()
    _serial_drain()
    n = 0
    async with PagefindIndex(config=IndexConfig(force_language="en")) as index:
        recs = list(records(dataset))
        for i in range(0, len(recs), 250):             # send in concurrent batches (one-by-one is slow)
            await asyncio.gather(*(index.add_custom_record(language="en", **r) for r in recs[i:i + 250]))
        n = len(recs)
        await index.write_files(output_path=os.path.join(DOCS, "pagefind"))
    return n

def main(dataset):
    try:
        import pagefind  # noqa: F401
    except ImportError:
        print("  (search index skipped: run  pip3 install 'pagefind[bin]'  to enable site search)")
        return
    n = asyncio.run(build(dataset))
    print(f"  search index: {n} entries -> docs/pagefind/")

if __name__ == "__main__":
    _args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(os.path.abspath(os.path.expanduser(_args[0] if _args else open(os.path.join(HERE, "dataset_path.txt")).read().strip())))
