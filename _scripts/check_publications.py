#!/usr/bin/env python3
"""Find Prof. Pozzo's new publications in OpenAlex and draft entries for _data/publications.yml.

Usage:
  python3 _scripts/check_publications.py                         # list candidates not yet on the site
  python3 _scripts/check_publications.py --add <doi> [<doi> ...] # draft those entries (verified on Crossref)
  python3 _scripts/check_publications.py --add <doi> ... --apply # write them into publications.yml

Finding: works by Prof. Pozzo's OpenAlex profile (looked up from her ORCID iD) published since --since
(default: January 1 two years before the newest year on the site), of the types the site lists (journal
articles, reviews and conference papers; preprints, datasets, software, peer-review records, reports,
theses and supplementary files are left out). A work is "already listed" when its DOI is on the site or
its title matches an entry (this catches the same paper under another DOI, such as Angewandte Chemie's
German edition). Works the owner decided not to list go in _scripts/publications_ignore.txt.

Drafting: each DOI is checked on Crossref (same title, Pozzo among the authors) and formatted in the
site's style. `corresponding: true` is suggested when OpenAlex flags Prof. Pozzo as a corresponding
author, and `open_access: true` when the journal is in DOAJ from that year on (docs/SITE_GUIDE.md §5).
Both are suggestions to confirm before applying.

Applying: entries go in at the top of their year (the list is newest first) and the whole list is
renumbered so the newest has the highest number; the script prints which numbers changed.
Nothing is sent anywhere; the script only reads the public OpenAlex, Crossref and DOAJ APIs.
"""
import argparse
import difflib
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request

ORCID = "0000-0001-7104-9061"
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBS = os.path.join(REPO, "_data", "publications.yml")
IGNORE = os.path.join(REPO, "_scripts", "publications_ignore.txt")
TYPES = {"article", "review", "conference-paper"}
UA = {"User-Agent": "pozzo-site-publication-check"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=45) as r:
        return json.load(r)


def norm_doi(s):
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", (s or "").strip()).lower()


def norm_title(s):
    return re.sub(r"[^a-z0-9]", "", html.unescape(re.sub(r"<[^>]+>", "", s or "")).lower())


# ---------- the site's list ----------

def read_site():
    """The entries of publications.yml as (number, year, title, doi), in file order, plus the raw text."""
    text = open(PUBS, encoding="utf-8").read()
    entries = []
    for block in re.split(r"\n(?=- number:)", text)[1:]:
        f = dict(re.findall(r'^\s*-?\s*(number|year|title|url):\s*"?(.*?)"?\s*$', block, re.M))
        entries.append((int(f["number"]), int(f["year"]), f.get("title", ""), norm_doi(f.get("url"))))
    return entries, text


def read_ignore():
    if not os.path.exists(IGNORE):
        return set()
    return {line.split("#")[0].strip().lower() for line in open(IGNORE, encoding="utf-8") if line.split("#")[0].strip()}


# ---------- finding ----------

def openalex_works(since):
    author = get(f"https://api.openalex.org/authors/orcid:{ORCID}")
    aid = author["id"].rsplit("/", 1)[1]
    works, cursor = [], "*"
    while cursor:
        q = urllib.parse.urlencode({"filter": f"author.id:{aid},from_publication_date:{since}", "per-page": 100,
                                    "cursor": cursor, "sort": "publication_date:desc",
                                    "select": "id,doi,title,publication_date,type,primary_location,authorships"})
        page = get(f"https://api.openalex.org/works?{q}")
        works += page["results"]
        cursor = page["meta"].get("next_cursor") if page["results"] else None
    return aid, works


def pozzo_corresponding(work, aid):
    return any(a.get("is_corresponding") and a["author"]["id"].endswith(aid) for a in work.get("authorships", []))


# ---------- drafting ----------

def initials(given):
    parts = [p for p in re.split(r"[\s\-‐‑.]+", given or "") if p]
    return "".join(p[0].upper() + "." for p in parts)


def doaj_open_access(issns, year):
    for issn in issns or []:
        try:
            res = get(f"https://doaj.org/api/search/journals/issn:{issn}").get("results", [])
        except Exception:
            continue
        if res:
            start = res[0].get("bibjson", {}).get("oa_start")
            return start is None or year >= int(start), start
    return False, None


def draft(doi, work, aid):
    """A verified entry (dict) for one DOI, with notes for the owner."""
    m = get(f"https://api.crossref.org/works/{urllib.parse.quote(doi)}")["message"]
    notes = []
    title = " ".join(html.unescape(re.sub(r"<[^>]+>", "", (m.get("title") or [""])[0])).split())
    families = [a.get("family", "") for a in m.get("author", [])]
    if not any("Pozzo" in f for f in families):
        raise ValueError("Crossref's author list does not include Pozzo")
    if work and difflib.SequenceMatcher(None, norm_title(title), norm_title(work.get("title"))).ratio() < 0.9:
        notes.append(f"title differs from OpenAlex ({work.get('title')!r})")
    authors = ", ".join(f"{initials(a.get('given'))} {a.get('family', '')}".strip() for a in m.get("author", []))
    container = html.unescape((m.get("container-title") or [""])[0])
    year = None
    for key in ("published-online", "published-print", "issued"):
        dp = (m.get(key) or {}).get("date-parts", [[None]])[0]
        if dp and dp[0]:
            year = dp[0]
            break
    if not year:
        y = re.search(r"\b(19|20)\d{2}\b", container)
        year = int(y.group()) if y else int((work or {}).get("publication_date", "0")[:4])
        notes.append(f"no date in Crossref; year {year} taken from the {'proceedings title' if y else 'OpenAlex record'}")
    # Prof. Pozzo is always "L.D. Pozzo" ("D.C. Pozzo" before her 2013 name change), whatever the publisher shows
    authors = re.sub(r"(?<![\w.])[A-Z][A-Z.]*\.? Pozzo\b", "L.D. Pozzo" if year >= 2013 else "D.C. Pozzo", authors)
    if m.get("type") == "journal-article":
        vol = m.get("volume", "")
        issue = f"({m['issue']})" if m.get("issue") else ""
        pages = m.get("page") or m.get("article-number") or ""
        journal = ", ".join(x for x in (container, f"{vol}{issue}" if vol else "", pages.replace("–", "-")) if x) + f" ({year})"
    else:
        journal = f"{container} ({year})"
    entry = {"year": year, "title": title, "authors": authors, "journal": journal, "url": f"https://doi.org/{doi}",
             "_date": (work or {}).get("publication_date") or f"{year}-00-00"}   # only used to order new entries
    oa, start = doaj_open_access(m.get("ISSN"), year)
    if oa:
        entry["open_access"] = True
        notes.append(f"open access: journal in DOAJ since {start}")
    if work and pozzo_corresponding(work, aid):
        entry["corresponding"] = True
        notes.append("corresponding: flagged by OpenAlex; confirm on the publisher's page")
    elif m.get("type") == "journal-article":
        notes.append("corresponding: not flagged by OpenAlex; check the publisher's page")
    return entry, notes


def yaml_block(e, number):
    q = lambda s: '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'
    lines = [f"- number: {number}", f"  year: {e['year']}", f"  title: {q(e['title'])}", f"  authors: {q(e['authors'])}",
             f"  journal: {q(e['journal'])}", f"  url: {q(e['url'])}"]
    lines += [f"  {k}: true" for k in ("open_access", "corresponding") if e.get(k)]
    return "\n".join(lines)


def apply(new_entries):
    """Insert entries at the top of their year and renumber the whole list (newest = highest)."""
    text = open(PUBS, encoding="utf-8").read()
    head, *blocks = re.split(r"\n(?=- number:)", text)
    blocks = [b.strip("\n") for b in blocks]
    old_nums = [int(re.search(r"number:\s*(\d+)", b).group(1)) for b in blocks]
    tagged = [(int(re.search(r"year:\s*(\d+)", b).group(1)), b, n) for b, n in zip(blocks, old_nums)]
    for e in sorted(new_entries, key=lambda e: (e["year"], e["_date"])):   # oldest first, so the newest ends up on top
        i = next((k for k, (y, _, _) in enumerate(tagged) if y <= e["year"]), len(tagged))
        tagged.insert(i, (e["year"], yaml_block(e, 0), None))
    total, out, changed = len(tagged), [], []
    for k, (_, b, old) in enumerate(tagged):
        n = total - k
        out.append(re.sub(r"number:\s*\d+", f"number: {n}", b, count=1))
        if old is None:
            changed.append(f"new #{n}")
        elif old != n:
            changed.append(f"#{old}->#{n}")
    open(PUBS, "w", encoding="utf-8").write(head.rstrip("\n") + "\n\n" + "\n\n".join(out) + "\n")
    return changed


def main():
    ap = argparse.ArgumentParser(description="Check OpenAlex for publications missing from the site.")
    ap.add_argument("--since", help="earliest publication date to check (YYYY-MM-DD)")
    ap.add_argument("--add", nargs="+", metavar="DOI", help="draft entries for these DOIs")
    ap.add_argument("--apply", action="store_true", help="write the drafted entries into _data/publications.yml")
    a = ap.parse_args()

    site, _ = read_site()
    site_dois = {d for *_, d in site if d}
    site_titles = {norm_title(t): n for n, _, t, _ in site}
    ignore = read_ignore()
    since = a.since or f"{max(y for _, y, _, _ in site) - 2}-01-01"
    aid, works = openalex_works(since)
    by_doi = {norm_doi(w.get("doi")): w for w in works if w.get("doi")}

    if not a.add:
        print(f"OpenAlex: {len(works)} works since {since} (author {aid}); site: {len(site)} entries.\n")
        cand, skipped = [], {}
        for w in works:
            doi = norm_doi(w.get("doi"))
            oid = w["id"].rsplit("/", 1)[1].lower()
            why = None
            if w.get("type") not in TYPES:
                why = f"type: {w.get('type')}"
            elif doi in ignore or oid in ignore:
                why = "in publications_ignore.txt"
            elif doi and doi in site_dois:
                why = "already listed"
            elif norm_title(w.get("title")) in site_titles:
                why = f"already listed as #{site_titles[norm_title(w.get('title'))]} (other DOI or edition)"
            elif not doi:
                why = "no DOI (can't be verified)"
            if why:
                skipped.setdefault(why.split(" (")[0] if why.startswith("already listed as") else why, []).append(w)
            else:
                cand.append(w)
        for why, ws in sorted(skipped.items()):
            print(f"Skipped ({why}): {len(ws)}")
            if not why.startswith("type") and why != "already listed":
                for w in ws:
                    print(f"    {w['publication_date']}  {(w.get('title') or '')[:80]}  {norm_doi(w.get('doi')) or w['id']}")
        print(f"\nCandidates to review ({len(cand)}):")
        for w in cand:
            src = ((w.get("primary_location") or {}).get("source") or {}).get("display_name", "?")
            flag = "  [Pozzo corresponding]" if pozzo_corresponding(w, aid) else ""
            print(f"  {w['publication_date']}  [{w['type']}] {src}{flag}\n      {w.get('title')}\n      {norm_doi(w.get('doi'))}")
        if cand:
            print("\nDraft entries with:  python3 _scripts/check_publications.py --add <doi> [<doi> ...]")
        return

    drafts = []
    for doi in (norm_doi(d) for d in a.add):
        if doi in site_dois:
            print(f"\n{doi}: already listed; skipped.")
            continue
        w = by_doi.get(doi)
        if w and norm_title(w.get("title")) in site_titles:
            print(f"\n{doi}: same title as #{site_titles[norm_title(w.get('title'))]} (another DOI or edition); skipped.")
            continue
        try:
            e, notes = draft(doi, w, aid)
        except Exception as err:
            print(f"\n{doi}: NOT added: {err}")
            continue
        if norm_title(e["title"]) in site_titles:
            print(f"\n{doi}: same title as #{site_titles[norm_title(e['title'])]}; skipped.")
            continue
        drafts.append(e)
        print("\n" + yaml_block(e, "NEW") + "".join(f"\n  # note: {n}" for n in notes))
    if a.apply and drafts:
        changed = apply(drafts)
        print(f"\nWrote {len(drafts)} entries to _data/publications.yml. Numbers: {', '.join(changed)}")
        print("Update any references to the renumbered papers (e.g. in docs/SITE_GUIDE.md §9).")
    elif drafts:
        print("\nPreview only. Add --apply to write these entries.")


if __name__ == "__main__":
    main()
