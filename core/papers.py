"""Research bookkeeping that code owns, so no model tokens are spent on it and no source can be invented.
Merged from the research skill's scripts (fetch_verify.py + assemble_refs.py) in EVILYN-6:
  * local pre-screen (keyword overlap + recency, no model call)
  * 2-source confirmation of the shortlist (found in two databases, or Crossref knows it)
  * rolling-notes helpers (every paper keeps its [n], title, year and link)
  * deterministic [n] checking and the References section, built only from the API records"""
import datetime as dt
import math
import re
from concurrent.futures import ThreadPoolExecutor

from . import web

_STOP = set("the a an of and or for in on to with by from at as is are be this that these those into using use based "
            "via over under about how what why does do can study studies paper papers research review literature".split())


def _tokens(text):
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in _STOP}


def prescreen(cands, queries, k=24):
    """Cheap local ranking before any model sees a paper. Drops retracted papers and papers with no usable abstract."""
    kw = set()
    for q in queries:
        kw |= _tokens(q)
    year = dt.date.today().year
    pool = [c for c in cands if c.get("status") != "RETRACTED" and len(c.get("abstract") or "") >= 60]
    top_rel = max([sum(1 / (p + 1) for p in c.get("rank_hits", [0])) for c in pool] + [1])
    top_cit = max([c.get("citation_count") or 0 for c in pool] + [1])

    def score(c):
        words = _tokens(c["title"]) | _tokens(c["abstract"])
        overlap = len(kw & words) / len(kw) if kw else 0
        age = year - (c.get("year") or 0)
        recent = 1.0 if age <= 3 else 0.5 if age <= 8 else 0.2
        rel = sum(1 / (p + 1) for p in c.get("rank_hits", [0])) / top_rel
        cites = math.log10(1 + (c.get("citation_count") or 0)) / math.log10(1 + top_cit)
        return 0.5 * overlap + 0.2 * recent + 0.2 * rel + 0.1 * cites

    ranked = sorted(pool, key=score, reverse=True)[:k]
    for c in ranked:
        c["prescreen"] = round(score(c), 3)
    return ranked


def verify_shortlist(papers, confirm=None):
    """A paper counts as verified when two databases returned it, or when Crossref confirms it. Crossref is only
    asked about papers that are still on one source. Mutates and returns the list."""
    confirm = confirm or web.crossref_confirms
    todo = [p for p in papers if len(set(p["source_db"])) < 2]
    if todo:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for p, ok in zip(todo, pool.map(lambda p: confirm(p["title"], p.get("doi", "")), todo)):
                if ok:
                    p["source_db"] = sorted(set(p["source_db"]) | {"crossref"})
    for p in papers:
        p["verified_2plus"] = len(set(p["source_db"])) >= 2
    return papers


# ----------------------------------------------------------------------------- rolling notes helpers


def link_of(p):
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", p.get("doi") or "", flags=re.I)
    return p.get("url") or (f"https://doi.org/{doi}" if doi else "")


def paper_tag(n, p):
    return f"[{n}] {p['title']} ({p.get('year') or 'n.d.'}) | {link_of(p)}"


def stub_note(n, p, why="not summarized by a model"):
    """What goes into the notes when a model dropped a paper or never got to it: code writes it, from the record."""
    return f"{paper_tag(n, p)}\nAbstract (raw, {why}): {(p.get('abstract') or 'not reported')[:380]}"


def missing_ids(notes, ids):
    return [n for n in ids if not re.search(rf"\[{n}\]", notes or "")]


# ----------------------------------------------------------------------------- citation checking and references


def normalize_citations(draft):
    """[1, 3] and [1; 3] become [1][3] so the checker (and the reader) see one citation per bracket."""
    def fix(m):
        return "".join(f"[{n}]" for n in re.findall(r"\d+", m.group(1)))
    return re.sub(r"\[(\d+(?:\s*[,;]\s*\d+)+)\]", fix, draft)


def cited_indices(draft):
    return [int(m) for m in re.findall(r"\[(\d+)\]", draft)]


def validate_citations(draft, paper_count):
    ids = cited_indices(draft)
    issues = sorted({f"Invalid citation [{n}] (valid: 1..{paper_count})" for n in ids if not 1 <= n <= paper_count})
    if not ids:
        issues.append("Draft contains zero [n] citations.")
    return issues


_LENIENT = re.compile(r"scope|method|gap|future|limitation", re.I)


def uncited_paragraphs(draft, min_words=25):
    """Paragraphs and bullets that make a claim (25+ words) without any [n]. Method, scope and gap sections are exempt."""
    out, exempt = [], False
    for block in re.split(r"\n\s*\n", draft):
        lines = [l for l in block.splitlines() if l.strip()]
        if not lines:
            continue
        if lines[0].lstrip().startswith("#"):
            exempt = bool(_LENIENT.search(lines[0]))
            lines = lines[1:]
        if exempt:
            continue
        for line in lines:
            t = line.strip()
            if t.startswith(("|", "```", ">")) or len(t.split()) < min_words:
                continue
            if not re.search(r"\[\d+\]", t):
                out.append(f'Uncited claim: "{" ".join(t.split()[:8])}..."')
    return out[:6]


def build_references_section(papers):
    lines = ["## References"]
    for i, p in enumerate(papers, 1):
        url = link_of(p)
        who = ", ".join(p.get("authors") or [])[:90]
        badge = "verified in 2+ databases" if p.get("verified_2plus") else "1 database only"
        title = f"[{p['title']}]({url})" if url else p["title"]
        lines.append(f"{i}. **{title}** ({p.get('year') or 'n.d.'}). {who + '. ' if who else ''}"
                     f"{p.get('venue') + '. ' if p.get('venue') else ''}"
                     f"_{badge}: {', '.join(p['source_db'])}_")
    return "\n".join(lines)


def finalize_report(draft, papers):
    """Draft without any References the model wrote + the code-built References. Returns (markdown, issues)."""
    clean = re.split(r"\n#{1,3}\s+(?:References|Bibliography)\b", normalize_citations(draft), maxsplit=1)[0].strip()
    issues = validate_citations(clean, len(papers))
    return f"{clean}\n\n{build_references_section(papers)}\n", issues
