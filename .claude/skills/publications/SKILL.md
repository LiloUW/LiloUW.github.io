---
name: publications
description: Find, verify and add papers to the Publications page of the Pozzo group website (_data/publications.yml). Use when the owner asks to update, check or refresh the publications, look for new or missing papers, add a paper by DOI, link or citation, correct a publication entry (volume, pages, link), or change its Open Access or corresponding-author mark, or types /publications.
---

# Update the publications list

The Publications page and the home page's "Featured Publications" are both built from `_data/publications.yml`. The script `_scripts/check_publications.py` finds new papers in OpenAlex and drafts entries verified on Crossref; you confirm what it can't, and the owner decides what goes on the page.

The rules are in `docs/SITE_GUIDE.md` §5 "Publications" (what is listed, formats, badges) and §6 (sources). Command details are in `docs/HOW_TO.md`, "Publications". Read both first.

## Add papers

1. **Sync.** `git pull --ff-only`.
2. **Find candidates.** If the owner gave DOIs, go to step 3. For a title or citation, find its DOI on Crossref (`https://api.crossref.org/works?query.bibliographic=<title>`) and check that the title and authors match. Otherwise run:
   ```bash
   python3 _scripts/check_publications.py                       # since January 1, two years before the newest entry
   python3 _scripts/check_publications.py --since 2020-01-01    # look further back
   ```
   If there are no candidates, say so and stop. OpenAlex can lag behind the journals, so ask whether the owner knows of a paper it missed.
3. **Draft the entries** (preview only; writes nothing):
   ```bash
   python3 _scripts/check_publications.py --add <doi> [<doi> ...]
   ```
   For a paper older than the default search window, add `--since` with an earlier date, or the OpenAlex checks are skipped.
4. **Check each draft:**
   - **It belongs on the page:** peer-reviewed articles, reviews and ASEE conference papers only. It must really be Prof. Pozzo's paper; OpenAlex sometimes misattributes works.
   - **DOI:** the title matches and Pozzo is an author (the script checks the author on Crossref).
   - **Text:** title capitalization, chemical formulas and subscripts, accents in names, initials, and volume, issue and pages. An article published online ahead of its issue may have no volume or pages yet; leave them out and tell the owner.
   - **`corresponding: true`:** needs evidence from the publisher's page or PDF, or the OpenAlex flag. Being last author is not proof. RSC, ACS and IUCr pages block scripts; don't work around that, ask the owner.
   - **`open_access: true`:** only for journals fully open access in DOAJ by the paper's year, never hybrid journals.
5. **Show the owner the drafts:** title, journal, link and both marks for each paper, with anything unconfirmed. Ask which to add. For any paper the owner doesn't want listed, add its DOI or OpenAlex `W...` ID to `_scripts/publications_ignore.txt` with a short comment giving the title, reason and date.
6. **Write the approved entries:**
   ```bash
   python3 _scripts/check_publications.py --add <doi> [<doi> ...] --apply
   ```
   This inserts each paper at the top of its year and renumbers the list. `--apply` writes the script's own draft, so make the corrections from step 4 in `_data/publications.yml` afterwards, including removing a mark that wasn't confirmed.
7. **Fix shifted numbers.** If the script prints changes such as `#121->#122`, update notes that cite papers by number: `docs/SITE_GUIDE.md` §6 and §9, and the comment at the top of `_data/publications.yml`. Leave dated entries in §10 as they are.

## Correct an existing entry

Edit it directly in `_data/publications.yml`, for example to add the volume and pages once an early-access paper is assigned to an issue. Take the details from Crossref (`https://api.crossref.org/works/<doi>`), not from memory or a search snippet. Keep `number` unchanged.

## Finish

1. **Review the change:** `git diff _data/publications.yml` should show only the intended entries and any renumbering.
2. **Build and check:** `_scripts/build.sh <scratch dir>`.
3. **Look at it:** screenshot `/publications/` and the home page at about 1280 px and 520 px. The home page features the six newest papers with `corresponding: true`; tell the owner if that set changed.
4. **Stage and ask** before committing or pushing. Report which papers were added, corrected or ignored, and anything unverified.
5. **Offer, don't assume:** a news story for a notable paper is a separate request (HOW_TO.md, "Add a news story"), and `/announce` works only from a live story.

## Don't

- Add a paper without a DOI that resolves to it, or fill in missing details by guessing.
- Pick featured papers by hand or add `featured` flags.
- List the same paper twice under another DOI or edition (e.g. Angewandte Chemie's German edition).
- Scrape Google Scholar or get around publishers' bot checks.
