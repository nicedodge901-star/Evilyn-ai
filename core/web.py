"""Real scholarly retrieval (OpenAlex + arXiv) plus a Crossref existence check.
http_get is allowlisted to those three hosts only. Nothing here comes from model memory.

OpenAlex has needed a (free) API key since Feb 2026: without OPENALEX_API_KEY in .env you get about 100 free
credits, then HTTP 409. search_papers reports that plainly and carries on with arXiv instead of failing."""
import difflib
import os
import re
import threading
import time
import urllib.parse as up
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import requests

OA = os.environ.get("OPENALEX_BASE", "https://api.openalex.org")
AX = os.environ.get("ARXIV_BASE", "https://export.arxiv.org/api/query")
CR = os.environ.get("CROSSREF_BASE", "https://api.crossref.org")
ALLOWED = {up.urlparse(OA).netloc, up.urlparse(AX).netloc, up.urlparse(CR).netloc}
UA = {"User-Agent": "Evilyn/1.0 (local research assistant)"}

_ax_lock, _ax_last = threading.Lock(), [0.0]


def _arxiv_pace(gap=3.0):
    """arXiv asks for one request every 3 seconds."""
    with _ax_lock:
        wait = gap - (time.time() - _ax_last[0])
        if wait > 0:
            time.sleep(wait)
        _ax_last[0] = time.time()


def http_get(url, params=None, headers=None, timeout=25):
    host = up.urlparse(url).netloc
    if host not in ALLOWED:
        raise PermissionError(f"host not allowed: {host}")
    r = requests.get(url, params=params, headers={**UA, **(headers or {})}, timeout=timeout)
    r.raise_for_status()
    return r


def _abstract(inv):
    pos = {i: w for w, idxs in (inv or {}).items() for i in idxs}
    return " ".join(pos[i] for i in sorted(pos))


def openalex(q, n=15, since_year=None):
    key = os.environ.get("OPENALEX_API_KEY")
    params = {
        "search": q, "per_page": n,
        "select": "id,doi,title,publication_year,cited_by_count,authorships,primary_location,"
                  "open_access,abstract_inverted_index,is_retracted"}
    flt = ["has_abstract:true"] + ([f"from_publication_date:{int(since_year)}-01-01"] if since_year else [])
    params["filter"] = ",".join(flt)
    r = http_get(f"{OA}/works", params, {"Authorization": f"Bearer {key}"} if key else None)
    out = []
    for it in r.json().get("results", []):
        loc = it.get("primary_location") or {}
        doi = it.get("doi") or ""
        out.append({
            "id": it.get("id", ""), "title": it.get("title") or "",
            "authors": [a["author"].get("display_name", "") for a in (it.get("authorships") or [])[:6] if a.get("author")],
            "year": it.get("publication_year"), "venue": (loc.get("source") or {}).get("display_name") or "",
            "doi": doi, "url": loc.get("landing_page_url") or doi or it.get("id", ""),
            "oa_pdf_url": (it.get("open_access") or {}).get("oa_url") or "",
            "abstract": _abstract(it.get("abstract_inverted_index")),
            "citation_count": it.get("cited_by_count") or 0, "source_db": ["openalex"],
            "retrieved_from": r.url,
            "status": "RETRACTED" if it.get("is_retracted") else ("VERIFIED" if doi else "UNVERIFIED"),
            "text_access": "ABSTRACT_ONLY"})
    return out


def arxiv(q, n=10, since_year=None):
    words = re.findall(r"[A-Za-z0-9]+", q)[:8]
    if not words:
        return []
    _arxiv_pace()
    r = http_get(AX, {"search_query": " AND ".join(f"all:{w}" for w in words), "max_results": n * 2 if since_year else n,
                      "sortBy": "relevance"})
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for e in ET.fromstring(r.content).findall("a:entry", ns):
        pub = e.findtext("a:published", "", ns)
        year = int(pub[:4]) if pub[:4].isdigit() else None
        if since_year and year and year < int(since_year):
            continue
        out.append({
            "id": e.findtext("a:id", "", ns), "title": " ".join(e.findtext("a:title", "", ns).split()),
            "authors": [a.findtext("a:name", "", ns) for a in e.findall("a:author", ns)][:6],
            "year": year, "venue": "arXiv (preprint)", "doi": "",
            "url": e.findtext("a:id", "", ns),
            "oa_pdf_url": next((l.get("href") for l in e.findall("a:link", ns) if l.get("title") == "pdf"), ""),
            "abstract": " ".join(e.findtext("a:summary", "", ns).split()), "citation_count": 0,
            "source_db": ["arxiv"], "retrieved_from": r.url, "status": "UNVERIFIED", "text_access": "ABSTRACT_ONLY"})
    return out[:n]


def _norm(t):
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (t or "").lower()).split())


def crossref_confirms(title, doi=""):
    """True when Crossref knows this DOI, or (no DOI) has a record whose title is a near match. Any error means False."""
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi or "", flags=re.I).strip()
    try:
        if doi:
            http_get(f"{CR}/works/{up.quote(doi, safe='/()-._;:')}", timeout=12)
            return True
        r = http_get(f"{CR}/works", {"query.bibliographic": title, "rows": 3, "select": "title"}, timeout=12)
        want = _norm(title)
        for it in r.json().get("message", {}).get("items", []):
            got = _norm((it.get("title") or [""])[0])
            if got and difflib.SequenceMatcher(None, want, got).ratio() >= 0.9:
                return True
    except Exception:
        return False
    return False


def _failure_note(name, q, e):
    code = getattr(getattr(e, "response", None), "status_code", None)
    if name == "openalex" and code in (401, 403, 409):
        return "openalex needs a free API key: put OPENALEX_API_KEY=... in .env (get one at openalex.org/settings/api); using arXiv only"
    if code == 429:
        return f"{name}: rate limited (HTTP 429)"
    return f"{name} '{q[:40]}': {type(e).__name__}" + (f" (HTTP {code})" if code else "")


def _merge_into(merged, by_doi, p, pos):
    """One paper can come from both databases. Merge on DOI or on the normalised title so the source list says so."""
    tk = _norm(p["title"])
    dk = re.sub(r"^https?://(dx\.)?doi\.org/", "", p.get("doi") or "", flags=re.I).lower()
    k = by_doi.get(dk) if dk else None
    k = k or (tk if tk in merged else None)
    if k is None:
        p["rank_hits"] = [pos]
        merged[tk] = p
        if dk:
            by_doi[dk] = tk
        return
    old = merged[k]
    old["source_db"] = sorted(set(old["source_db"] + p["source_db"]))
    old["rank_hits"].append(pos)
    if len(p.get("abstract", "")) > len(old.get("abstract", "")):
        old["abstract"] = p["abstract"]
    if not old.get("doi") and p.get("doi"):
        old["doi"], old["status"] = p["doi"], ("RETRACTED" if old["status"] == "RETRACTED" else "VERIFIED")
        by_doi[dk] = k
    if p.get("status") == "RETRACTED":
        old["status"] = "RETRACTED"
    old["citation_count"] = max(old.get("citation_count") or 0, p.get("citation_count") or 0)
    if "openalex" in p["source_db"]:                # OpenAlex records carry the better venue and landing page
        old["venue"] = p.get("venue") or old.get("venue", "")
        old["url"] = p.get("url") or old.get("url", "")


def search_papers(queries, since_year=None, arxiv_max=3):
    """Run the queries on OpenAlex (all of them) and arXiv (the first `arxiv_max`, it is slow and paced).
    Returns (deduped candidates, failures). Network calls run in parallel; the merge order is the query order."""
    fns = {"openalex": openalex, "arxiv": arxiv}
    jobs = [("openalex", q, i) for i, q in enumerate(queries)] + [("arxiv", q, i) for i, q in enumerate(queries[:arxiv_max])]
    fails, dead, lock = [], set(), threading.Lock()

    def run(job):
        name, q, _ = job
        if name in dead:
            return []
        try:
            return fns[name](q, since_year=since_year)
        except Exception as e:
            note = _failure_note(name, q, e)
            with lock:
                if note not in fails:
                    fails.append(note)
                if name == "openalex" and "API key" in note:
                    dead.add(name)                      # stop spending requests on a database that refuses us
            return []

    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(run, jobs))
    merged, by_doi = {}, {}
    for (name, q, i), hits in sorted(zip(jobs, batches), key=lambda x: (x[0][2], x[0][0])):
        for pos, p in enumerate(hits):
            if p.get("title"):
                _merge_into(merged, by_doi, p, pos)
    return list(merged.values()), fails
