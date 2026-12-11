---
name: announce
description: Announce a published news story from the Pozzo group website on Bluesky (posted by script) and LinkedIn (drafted text plus LinkedIn's share window). Use when the owner asks to announce, share, post or "send out" a story or news item on Bluesky, LinkedIn or social media, or types /announce.
---

# Announce a news story on social media

The website is the source of truth: a story is announced only after it is live on pozzorg.com, and every post links back to it. Posting is public and can't be fully taken back, so **nothing is posted until the owner approves the exact text**.

Rules for the wording are in `docs/SITE_GUIDE.md` §5, "Social media posts"; the setup and command details are in `docs/HOW_TO.md`, "Announce a story on social media".

## Steps

1. **Pick the story.** `git pull --ff-only`. Use the story the owner names, or else the newest file in `_posts/`. If its front matter already has `social: bluesky:`, it was announced; say so and stop unless the owner wants a second post.
2. **Check it's live.** The script's preview checks this; if the story isn't live yet, it must be committed, pushed and deployed first.
3. **Read the story** and the social-media rules in SITE_GUIDE.md §5.
4. **Draft both posts** from the story's own facts only:
   - **Bluesky:** at most 300 characters including spaces (aim for 200–280), no link needed (the script adds a link card with the story's title, summary and photo). It's Prof. Pozzo's personal account, so write in her first person ("I", "my students", "our group"; she uses she/her), friendly and warm.
   - **Bluesky thread (optional):** if the story has more to tell, write 2–3 posts (never more than 4): the first post plus replies. Each post ≤300 characters and readable on its own; links to papers or repositories go well in a reply. In the text file, separate the posts with a line holding only `===`.
   - **LinkedIn:** in the group's voice ("our lab", "we"); 3–6 short sentences (about 80–200 words), mentioning people by name as the story does (no `@` tags), then a short "Learn more:" list of links: the story first, then the **digital items the story mentions**: code repositories (e.g. Science Jubilee, `https://github.com/machineagency/science-jubilee`), papers (`https://doi.org/...`), datasets, software, project pages. Use each item's official link, found from its own website or the group's publications, and check that it loads (`gh api repos/<owner>/<repo>` for GitHub, Crossref for DOIs, `curl` for pages). One per line as `Name: link`; never ` | `.
   - **Links on Bluesky:** the link card already points to the story. Add one key link (e.g. a repository) only if the text still fits in 300 characters.
5. **Show the drafts and ask for approval** (or edits). Don't post on a vague "looks good" to only one of them; confirm which posts to send.
6. **Bluesky, once approved:** save the approved text to a file in the scratchpad and run, from the repository root:
   ```bash
   python3 _scripts/post_bluesky.py _posts/<story>.md --text-file <file>          # preview: check the output
   python3 _scripts/post_bluesky.py _posts/<story>.md --text-file <file> --yes    # post
   ```
   The script refuses a post over 300 characters, a thread over 4 posts, a story that isn't live, or one already announced. It prints the post link and writes it into the story's front matter (`social: bluesky: <link>`). If it reports no login, give the owner the Keychain command from HOW_TO.md; never ask for the password in the chat.
7. **LinkedIn, once approved:** open LinkedIn's share window with the story link filled in, and give the owner the text to paste:
   ```bash
   open "https://www.linkedin.com/sharing/share-offsite/?url=<URL-encoded story link>"
   ```
   On a Mac, also put the text on the clipboard (`pbcopy < <file>`) so the owner can paste it. Don't automate LinkedIn's website or work around its bot checks. If the owner sends the post's link afterwards, add it to the story's front matter as `social: linkedin: <link>`.
8. **Record it.** Stage the story file (with its new `social:` links) and ask before committing and pushing, as for any change.

## Don't

- Post anything the owner hasn't approved, or change approved text without asking.
- Add facts, names, @-tags or hashtags that aren't in the story or given by the owner, or links that aren't official or don't load.
- Mention or link Twitter/X.
- Announce a story that isn't live on the website.
