# PhD search: multispectral and spectral imaging, US + Nordic

Created 2026-11-09, Nordic universities and the daily openings check added 2026-11-11.

The page has two parts. **Programs** is a sortable list of US programs for Fall 2027 entry, about 100 of them, plus Nordic universities and institutes. All of them have research groups in one or more of: multispectral, hyperspectral or spectral imaging; spectral filters and metasurface cameras; computational imaging; imaging optics. **Openings** lists PhD positions currently advertised at Nordic universities in this area, and since 2026-11-30 also in responsible AI, dementia and Alzheimer's, and ageing and care of older adults. It is refreshed once a day.

Use the **All / US / Europe** switch at the top right to choose an area. The page remembers your choice.

## Open it

Live copy: **https://iknalos.github.io/PhD-Multispectral-Imaging/** (updates when changes are pushed to GitHub). Status and notes typed there are kept in that browser only and are separate from the localhost copy.

On this PC: double-click `start.bat`. It rebuilds `site/data.js` from `research/` and serves the page at **http://localhost:5210** (local only).
The page also works if you open `site/index.html` directly in a browser.
`http://localhost:5210/#openings` opens the Openings tab directly.

**Deadline date filter**, on both tabs: pick a date next to the Deadline filter. **Deadline on** shows only deadlines on that day, **Deadline by** shows those between today and that day, and **Deadline from** shows that day and later. On Programs, a Nordic row matches when any of its open positions closes on the date; the cell then says which one, because the row itself shows only the earliest. If nothing falls on the day, the page offers the nearest days that do have a deadline. The × button clears the date.

## What is in each Programs column

| Column | Source |
|---|---|
| QS 2027 | QS World University Rankings 2027, released 2026-06-18, world rank. It was read from the xuanxiao.org republication of the full 1,504-row table, because topuniversities.com blocks scripts. "NR" means the university was not found in the table. Research institutes such as VTT, FGI and SINTEF are not ranked. |
| Dept rank (QS EE) | QS Rankings by Subject 2026, Electrical & Electronic Engineering, published 2026-03-25, world rank. Only the top 550 are published; a dash means not listed. No ranking exists for optics or imaging science, so the EE rank stands in for every program. The US News grad EE ranking (April 2026) could not be retrieved because usnews.com blocks scripts; the few schools found are shown in each row's details. |
| GRE | **US:** taken from each program's official admissions page for the Fall 2027 cycle. "Optional" includes pages that only say "not required". **Nordic:** shown as "Not used". The details give the English requirement. |
| Deadline | **US:** the earliest applicable date for an international applicant who wants funding consideration. "estimated from last cycle" means only last year's date was posted, so it was moved forward one year. "year not printed, verify" means the page gives a month and day but no year. **Nordic:** a PhD there is a salaried job advertised one position at a time, so there is no single yearly deadline ("Posted positions"). A date appears only when a doctoral programme application round has been published. A green "N open now" badge links to that university's current openings. |
| Fee | Application fee. For Nordic rows, hover over the fee to see the doctoral salary, and open the details for the full pay note. |
| Fit 1-5 | A judgment score: 5 = dedicated spectral imaging or spectral filter/metasurface camera group; 4 = strong computational imaging or optics with spectral work; 3 = one relevant faculty member or spectral work only within remote sensing, agriculture or biomedicine; 2 = adjacent. |
| Faculty | 4 professors per school, chosen for closeness to spectral imaging and checked on the university's own site in Nov 2026. "core" means they work on spectral imaging, filters, metasurfaces or computational imaging; "adjacent" means nearby areas. Click a row to see each person's title, lab, focus, lab page, university profile, Google Scholar profile, ORCID and their 3 newest papers. |

My status and notes typed into the page are saved in this browser's localStorage only, under the keys `usphd_status_v1` and `usphd_notes_v1` for programs and `usphd_openstatus_v1` for openings. Use **Export CSV** to keep a copy.

## Daily openings check (Nordic)

`check_openings.py` reads the public vacancy lists of the Nordic universities and the aggregators, and keeps only doctoral positions. It then matches each position's title and description against spectral-imaging keywords:
- **Core:** multispectral, hyperspectral, spectral imaging, spectral filters, metasurfaces, colour imaging, image sensors.
- **Adjacent:** computer vision, imaging optics, remote sensing, plant phenotyping.

Three more topics, added 2026-11-30, are matched in every doctoral post. They show as their own badges, and the **Topic** filter selects them:
- **Responsible AI:** trustworthy, explainable, fair or privacy-preserving AI, AI ethics, AI governance and regulation.
- **Dementia & Alzheimer's:** dementia, Alzheimer's, cognitive decline, neurodegeneration.
- **Ageing & care:** older adults, ageing research, elderly care and nursing homes, health and care services, welfare and assistive technology.

The keywords are in English, Swedish, Norwegian, Danish and Finnish and live in `TOPIC_TERMS` in `check_openings.py`. Broad words must appear twice unless they are in the title, so a passing mention or department boilerplate does not count. Bare "ageing" is not used, because battery and material ads use it.

It writes `site/openings.js` and appends one line per run to `logs/openings.log`. When it finds a new match, Windows shows a notification; clicking it opens the Openings tab.

- **Every time you open the site:** `start.bat` runs the check first, which takes about 30 seconds.
- **Daily at 09:00, even when the site is closed:** run this once. Afterwards the scheduled task is called **PhD Openings Daily Check**. If the PC was off or asleep at 09:00, it runs as soon as it is back on.
  `powershell -NoProfile -ExecutionPolicy Bypass -File install_daily_check.ps1`
- **Run it now by hand:** `python check_openings.py`. Add `--no-notify` to skip the notification.
- **Stop the daily task:** `schtasks /Delete /TN "PhD Openings Daily Check" /F`.
- **Sources:** 34 public vacancy feeds, including Varbi, ReachMee, Jobbnorge (Norwegian universities, with OsloMet, HVL, VID and Nord University added 2026-11-30 for the care topics), Karlstad University, TalentAdore, Workday, Emply and the university pages. EURAXESS and academicpositions.com are skipped, because they ignore script filters or show a bot challenge.
- **Relevance:** only real spectral-imaging terms count as Core. Remote sensing or nanophotonics on its own counts as Adjacent, because ecology, climate and quantum-optics ads use those words loosely.
- **NEW badge:** marks openings you have not yet seen in this browser.
- **Source health:** listed at the bottom of the Openings tab. A source that breaks shows as an error and does not look like "no jobs".
- **Research badge:** these openings were found by hand during the research pass (`open_positions` in the batch files), not by the daily check.

## Fellowships tab

Added 2026-11-30. External fellowships and scholarships that you apply for yourself, for a PhD in the US or in Europe, with the Nordic foundations that fund doctoral researchers. `http://localhost:5210/#fellowships` opens it directly.

- **Timeline:** the upcoming deadlines, month by month. Click one to show it in the table. A `~` after the day means the date is estimated.
- **When to apply:** *Before admission* means you can apply as a prospective student, and an award makes the PhD application stronger. *After enrolling* means only enrolled PhD students can apply, often through a university nomination.
- **Deadline:** read on each official page on the date in the footer. When this cycle has closed, the next cycle's date is shown; *estimated* means the funder has not published it yet, so last cycle's date was moved forward one year.
- **Add to calendar** downloads the upcoming deadlines in the current view as an `.ics` calendar file, with reminders 14 and 3 days before.
- My status per fellowship is kept in this browser under the key `usphd_fellowstatus_v1`.
- **Data:** `research/fellowships.json`, turned into `site/fellowships.js` by `build_data.py`. Deadlines change every year, so re-check them each autumn. A local-only file can add personal notes; it is gitignored and never published.

## Professors and recent papers

- `research/faculty_g1.json` to `faculty_g10.json` hold the 4 professors per university, keyed by university id. They override the older 1-3 names in the batch files. `g9` and `g10` are a gap-fill pass and override `g1`-`g8` for the universities they contain. A person can have `alt_names`, such as a former name, used for the paper lookup.
- Every lab, profile and publications link was opened on 2026-11-16. Pages that returned 404 or had a dead domain were removed. Some university sites refuse scripts (403), so those links were kept unchecked.
- **Google Scholar:** a direct profile link appears only when a real profile was found. Scholar blocks scripts, so it was never guessed. Otherwise the page shows "Find on Google Scholar", which opens a Scholar author search for that name and university.
- **Recent papers:** `python fetch_pubs.py` looks each professor up in OpenAlex, a free open catalogue of scholarly papers. It matches the name against authors who have been affiliated with that university, then keeps their 3 newest papers from 2022 on. Results go to `research/pubs_cache.json`; university to OpenAlex id mappings go to `research/openalex_institutions.json`.
  - It uses no API key, which allows about $0.10 of OpenAlex use per day. A full run costs about $0.05. If the budget runs out, it stops cleanly; run it again the next day and it continues.
  - Entries are re-fetched after 30 days. `--refresh` re-fetches everyone; `--only <university-id>` re-fetches one school.
  - OpenAlex matches by name and affiliation, so now and then a paper of a same-named person can slip in. The Scholar or lab link is the check.

## Updating

Edit the JSON in `research/`, never `site/data.js`, then run `python build_data.py` or `start.bat`.
- `batch1-7.json`: the first US research pass. `batch8-10.json`: US gap-fill passes.
- `batch20.json` Finland, `batch21.json` Sweden, `batch22.json` Norway, Denmark and Iceland. These have `"area": "Europe"`.
- A later file overrides an earlier one field by field, matched by `id`.
- `ranks.json` and `ranks_eu.json` hold QS 2027; `ee_subject.json` and `ee_subject_eu.json` hold QS EE subject 2026.
- The build keeps at most 100 rows per area: fit 2 and above, sorted by fit and then by QS rank. It prints what it dropped and which fields are missing.

## Caveats

- **Re-check every deadline and GRE rule on the official page before applying.** Many pages print no year, and a few schools have separate, earlier international or fellowship deadlines.
- Faculty move. Before writing to anyone, check their page and recent papers from 2025-2026.
- Each entry's `notes` field says when something is unconfirmed.
- The daily check only sees sources that answer scripts. Some vacancy portals block them; those are listed in the source health table, so check them by hand now and then.
