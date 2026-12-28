# Job radar integration

The Job matches tab is connected to the tracker's SQLite database. Discovered jobs do not change application statistics. Save/ignore affects the inbox; confirm submission creates an Applied entry once and links it to the vacancy. Existing applications, interviews, prep, calendar and notes use their existing tables.

## Upstream reuse

The job search began as an integration of [ai-job-search](https://github.com/MadsLorentzen/ai-job-search) by Mads Lorentzen (commit `d7287ec83493102f253282fab07bd88412e7dd50`), used under the MIT licence. The way jobs are judged still follows its method: hard gates before any score, its scoring weights and bands, and a short follow-up. Its copyright and licence notice is in [CREDITS.md](CREDITS.md).

Every job source is asked under the app's own name and only where its robots file allows. The one exception is [the LinkedIn reader](#the-linkedin-reader), which is off until you switch it on and has its own limits. Three more sources are also [off until you switch them on](#daily-search). LinkedIn searches are also browser links that you open. The verified profile is `profile.md` in `data/workspace/` by default. `JOB_CAREER_WORKSPACE` overrides the workspace folder.

## Your location

The job search needs to know where you live and where you may work. Until a home country is stored, a run and an evaluation stop before any download with **Set where you live in Settings first.**

`GET /api/location` returns the stored location and `PUT /api/location` replaces it. It is the `location` part of `data/search-criteria.json`.

```json
{"country":"PT","cities":["Lisbon","Lisboa"],"other_cities":"remote_only","visa_free":["PT","EU"],"look_in":["EUROPE"],"languages":["english","portuguese"]}
```

| Field | Meaning |
| --- | --- |
| `country` | Your home country as a two-letter code. |
| `cities` | Up to 10 cities where any work arrangement is fine. Add each spelling that postings use. |
| `other_cities` | `remote_only`: elsewhere in your home country a job must be remote. `any`: every city is fine. |
| `visa_free` | Places where you may work without a visa. Your home country always counts. |
| `look_in` | Other places where you want to find jobs. |
| `languages` | Languages you can work in, by their English names in lower case. |

`visa_free` and `look_in` hold up to 40 country codes, and also accept `EU` and `EUROPE`. `EU` covers the whole EEA and Switzerland. The country names, codes and regions are in `content/countries.json`. A saved location judges the stored jobs again, without downloads or AI. Saving or resetting the other criteria keeps it, also when the page was loaded before the location was stored.

A longer place name wins over a shorter one inside it, so New South Wales is not Wales and Porto Alegre is not Porto. A name that two countries share, such as Georgia, is decided by the rest of the location text. If the text does not decide, the job counts for both countries.

A US state code after a comma means the United States, whatever follows it. Some of these codes are also the code of a country or of a region in another country, such as `CA`, `WA` and `MI`. The town before the code decides then, or a province or country next to it: “Toronto, ON, CA” is in Canada and “Perth, WA” in Australia. An unknown region between a town and the code means the country’s own code, so “Munich, Bavaria, DE” is in Germany. A town that `content/countries.json` does not list counts for each country that uses the code.

## Your role

The job search also needs to know what you do. Until a role is stored, a run and an evaluation stop before any download with **Choose your role in Settings first.** A job you paste or import is kept with its location and language result. It scores 0 until you choose a role.

`PUT /api/role` stores your role, your technologies in order of importance, your years and your level, see [docs/role.md](docs/role.md). The search rules follow from it, and saving it scores the stored jobs again, without downloads or AI. The rules are built in three steps: the built-in defaults, then the rules made from your role, then your own changes in `data/search-criteria.json`.

| Rule | What the role makes of it |
| --- | --- |
| `stacks` | Your first five technologies share 85 points, the first one gets the most (table below). The first three are your main technologies: a job that names none of them stops at 59 points (`no_primary_cap`). |
| `common_terms` | Each technology from the sixth on gives 3 points. |
| `title_points` | A main technology or your role word in the title gives 8 points, another title of your role gives 4. The higher one counts. |
| `relevant_pattern` | The jobs that sources keep: a main technology, your role word or a title of your role is in the title. |
| `gap_terms` | Technologies that ship with your role and that you did not list. A job that asks for one shows it as **not in your technologies**. |
| `experience_years` | Your years. With 0 no job is marked as a stretch because of its years. |
| `search_queries` | The searches in the table under [Daily search](#daily-search). |

The points of the first five technologies depend on how many you list. The proportion is always 28 : 18 : 12 : 8 : 5, scaled to 85 and rounded, so the sum can be one point off:

| You list | First | Second | Third | Fourth | Fifth |
| --- | --- | --- | --- | --- | --- |
| One | 85 | | | | |
| Two | 52 | 33 | | | |
| Three | 41 | 26 | 18 | | |
| Four | 36 | 23 | 15 | 10 | |
| Five or more | 34 | 22 | 14 | 10 | 6 |

So a job that asks for everything you listed and has a fitting title reaches **Apply** (75), whatever the length of your list. **Stretch** and **Check first** jobs still stop at 74. Three limits hold beside the points, and you may change each one under **Every rule (JSON)** in Search criteria: `no_primary_cap` (59) for a job without a main technology, `missing_description_cap` (59) for a job without a description, and `other_title_cap` (74) for a title of another kind. So a “Recruiter” whose text names all your technologies is a **Maybe**.

The **role word** is what stands before the last word in the first title of your role, such as “Backend”, “DevOps” or “Data”. It counts only when the title also holds a **job word**, before or after it: the last word of any title of your role, or one of the general job words in `content/job-words.json`. So “Head of Backend”, “Backend Geliştirici” and “Développeur Backend” fit the role Backend, and “Data Entry Clerk” does not fit the role Data. The file has job words in English, Turkish, German, French, Spanish, Portuguese, Italian, Dutch and Polish, and [docs/role.md](docs/role.md#add-a-job-word) says how to add one. Without technologies only the title counts, so every job stays under the cap.

Technologies are found as whole words, in upper or lower case. “C” is not found in “C#” or “C++”. A name that starts with a sign is also found inside a longer one: “.NET” counts in “ASP.NET”, “VB.NET” and “.NET8”. After a letter it needs a capital, because “acme.net” is a web address.

Two kinds of names count only with their own capitals: names of one or two letters, such as “R”, and names that are also everyday English words, such as “Go”, “React” or “Spring”. So “You react quickly” is not React. In a title written in capitals as a whole, such as “SENIOR REACT DEVELOPER (m/w/d)”, the name in capitals counts too. The everyday names are in `content/everyday-names.json`, and a restart reads a change. Names whose lower-case form in a job posting nearly always means the technology, such as “bash” or “angular”, are left out on purpose. “Go to market”, “R&D”, “Series C” and “C-level” do not count either. A known limit: at the start of a sentence an everyday word has its capital too, so “Go ahead and apply!” counts as Go.

Role words and titles also match when they are written apart, together or with a hyphen: “Backend”, “Back-end” and “back end”.

Your level changes two things:

| Level | Stretch titles | Hidden jobs |
| --- | --- | --- |
| Empty, `mid`, `senior` | Lead, Staff, Principal, Head, Manager, Director, Supervisor, Architect | Internships, trainee, apprentice and working-student jobs, and entry-level jobs |
| `junior` | The same, and Senior | The same, but entry-level jobs are shown |
| `lead` | Head, Manager, Director, Supervisor | The same as for `mid` |

The **Every rule (JSON)** tab of Search criteria shows every rule as JSON. Saving there stores only the rules you changed, and your location. A rule you changed stays yours when your role changes. **Restore defaults** takes your changes away, so that every rule follows your role again. Your location stays, and the old file is kept as `search-criteria.json.bak`. A file from an older version can hold every rule as a change of yours: restore the defaults once to let the rules follow your role.

## Daily search

Run `.venv/bin/python -m next_chapter` as usual. The scheduler runs once a day at 07:00 by default, by the clock and time zone of your computer. On startup the tracker catches up if no run has completed that day. The time is configurable, and **Run now** runs on demand. Pause unattended runs in Job matches settings. The local tracker and computer must be running for scheduled work.

**Kariyer.net**, **Relocate.me**, **Landing.jobs** and [the LinkedIn reader](#the-linkedin-reader) are **off until you switch them on**, in **Settings → Job search** or on the set-up page. The first three offer no feed for this use: Landing.jobs’ terms do not allow programs to read its pages, Kariyer.net’s terms give no permission for programs, and Relocate.me’s terms say nothing about them. You decide whether to use each.

- **Freehire** is asked for your home country and the places you look in. It provides full descriptions. When an outbound link is missing, the tracker uses the public Freehire job page for the posting slug.
- **Kariyer.net** is a national site for Turkey. Switched on, it runs only when Turkey is your home country or covered by `look_in`. The tracker gives newer listing cards priority before reading a detail page. The detail page supplies the date. Kariyer’s last-publication date may reflect a repost.
- **Arbeitnow** provides a public sponsorship-filtered API with dates and descriptions. **Relocate.me** provides public structured detail pages. The tracker uses explicit posting evidence there for relocation. [Arbeitnow API](https://www.arbeitnow.com/blog/job-board-api)
- **WeAreDevelopers** supplies a public Markdown description and date with one detail request per selected candidate. **Landing.jobs** remains a supplementary source.
- **Himalayas** and **Remote OK** supply public location fields. The tracker preserves Himalayas’ application link and hides expired listings from the current inbox and shortlist. [Himalayas API](https://himalayas.app/docs/remote-jobs-api) · [Remote OK feeds](https://www.remoteok.com/faq)
- **Company career pages** checks the public boards in the editable `company_watchlist`. Entries use the company name, provider and public board slug. The list is empty until you add companies. The providers are `greenhouse`, `lever` and `ashby`. A job is kept when a main technology is in its title, or when its title fits your role and a main technology is in its description. Without technologies the title alone decides.

The queries come from your role in three groups. With PHP first, Python second and the role Backend they are:

| Group | LinkedIn links | Freehire | WeAreDevelopers | Kariyer.net |
| --- | --- | --- | --- | --- |
| P1 | “PHP Backend Developer” in Europe, in Europe remote and at home, “PHP visa sponsorship” in Europe, “Backend Developer” at home | PHP | PHP | PHP, Backend Developer |
| P2 | “Backend Developer” in Europe remote, “Backend Engineer” at home | Backend Developer | | |
| P3 | “Python Backend Developer” in Europe, in Europe remote and at home | Python | Python | Python |

A query that needs a technology you did not list drops out. Himalayas is asked for your first technology, your role word and your second technology, and Relocate.me for the role word.

The groups are editable under **Every rule (JSON)** in Search criteria. The API also accepts older per-source query overrides. The words of a query are yours to choose, and its region part comes from your location: `{home}` is your home country, `{home:turkish}` is your home country only where that is the local language, `{europe}` is Europe when `look_in` holds `EU` or `EUROPE`, `{europe:visa}` is the same but only when `visa_free` does not cover the whole EU, and `{abroad}` is each single country in `look_in`. A fixed place also works. A query without a place in your location is skipped. Source errors remain visible in coverage, which also says which places each source serves. Public requests are bounded and require no login.

## Matching and dates

The rules start from your location, see [Your location](#your-location).

- **At home**: a job in one of your cities allows any work arrangement. Elsewhere in your home country the job must be remote, unless `other_cities` is `any`.
- **No visa needed**: a job in a country where you may work without a visa has no sponsorship question.
- **Visa needed**: for the other places you look in, the detail pane shows **Sponsorship** for stated visa, work-permit or Blue Card support, and **Remote** for stated permission to work from your home country. A right to work that you lack, local residency requirements and explicit sponsorship refusals can block a role. A right to work that you have answers a sponsorship refusal. A remote posting that refuses sponsorship and names no country is **Check first**, or **Remote** when it names your home country as the place of the role or welcomes remote work from there. **Check first** asks you to confirm with the employer if the posting offers relocation help alone or gives no usable evidence.
- **Everywhere else**: a job is not eligible, unless it is remote work that is open to you.

Remote work is open to you when the posting names your home country, a region it belongs to, or the whole world. A remote job limited to a country or region where you may work without a visa is open. A remote job limited to places where you need a visa and that do not include your home country is closed. The same holds for a posting that asks candidates to live there already.

A posting that clearly shuts out people in your home country, such as “we cannot hire in …” or “applicants from … will not be considered”, is closed in every work mode. The country may be named by itself, by the word for its people or by a region that holds it. An exclusion of remote work alone, such as “remote work is not available in …”, closes only remote jobs. A posting without a work mode that calls itself remote counts as remote. If a sentence names your home country next to a refusal that the rules cannot place, the job is **Check first** and asks you to read the posting. A sentence that keeps hiring to other places, such as “we can only hire in …” or “applicants outside … will not be considered”, closes a remote job. The sentence has to be about who is hired: a perk or a rule for the staff of one country closes nothing. If you could work in that place without a visa, or if the rules do not understand the whole sentence, the job is **Check first**.

No rule about rights, visas or your home country closes a job whose title or text also mentions a visa, a work permit, sponsorship or a move, unless every mention refuses it (“we do not sponsor visas”) or asks you for it (“a valid work permit is required”). Such a job is **Sponsorship** if the posting asks for a right to work and one sentence clearly offers a visa for this job. Otherwise it is **Check first**, and the reason names the sentence that speaks against you. Whether a region such as EMEA or the EU includes a country comes from `content/countries.json`.

Required fluency in a language outside your `languages` blocks a role. Preferred languages appear as warnings. The matcher reads English and Turkish experience requirements and keeps seniority and employment type when supplied. A role is **Stretch** if it asks for more than one year beyond your years, has a stretch title for your level, or lists Director or Executive seniority. Which titles are a stretch and which jobs are hidden depends on your level, see [Your role](#your-role).

Check first and Stretch scores stop at 74 when the tracker scores a job or runs a new Claude evaluation. Apply starts at 75. The sponsorship gate update keeps existing Claude scores and refreshes the saved eligibility labels once on startup. The job detail shows the gate and its reason. Use the eligibility-review filter to inspect blocked postings. Wording rules use the stored description and source fields, so older listings with missing descriptions or metadata may need manual confirmation.

**Check first** jobs have a seven-day window. Listings with sponsorship, remote work open to your home country, or a place where you need no visa have a 30-day window. Edit both limits in `freshness_days`. The source date uses the first-published or created field when available. An update timestamp used as a fallback is shown as approximate. A manually pasted job without a posting date is dated by capture and labelled accordingly. Review current availability before applying.

Canonical URLs and company/title/location identify repeat observations. Matching titles with substantially overlapping descriptions can also merge under different employer labels. The tracker retains source aliases, past dispositions and application links. Different office locations stay separate.

## Local inbox

**New today** opens by default. It shows eligible open jobs published or first found today. Jobs without a current AI score appear last with the **Not ranked yet** label. **This week** groups jobs with a current Claude ranking by discovery date, covering the last seven calendar days. **Top matches** shows up to 10 current Claude evaluations by default, using the configured freshness windows. In each ranked list or day group, Apply and Apply with gaps come before Consider. Within those groups, jobs you can take from home come first, followed by Sponsorship and then Check first. Claude score and publication date break ties. Applied jobs and AI Skip results stay out of these three tabs.

**All new / Saved / Applied** provide the full inbox and its history. All new uses the eligibility window by default and offers shorter filters. Saved and applied jobs retain their history. Select a job to prepare materials or open the application page. Confirm submission only after applying.

`GET /api/jobs/new-today` and `GET /api/jobs/week` return job rows with `found_day` (the date on your computer) and `preparation` (the same read-only summary as `/api/jobs/today`). `/api/jobs/status` provides the configured `freshness_days` for the Top matches note.

The Dashboard's **Due today** list contains follow-up drafts and interview packs to review. Follow-ups are based on submitted materials and require you to mark them sent. The **Job search review** section of Report shows response rates and counts by region, eligibility, level, source and band, plus rejection stages and reasons. The region of an application is your home country, Europe, a country you look in, remote work from abroad (International remote), Other, or Unknown when the posting names no country. Segments with fewer than five applications are marked too small to judge. Suggested query changes are proposals; each must be approved, validated against criteria, and rescored before taking effect. Imported applications are labelled `imported` and excluded from follow-ups.

Search preferences, minimum fit, optional source selection, skipped/eligibility/unknown-date review, source health, notifications and import are collapsed together. Every job in Matches carries the name of its source, in the list and in the job pane (`Manual` for a pasted job, the file's source name for an imported one); a job found by several sources shows the one whose link it opens and “+N”, and the pane names and links each. The Source filter lists the sources of the jobs in the open tab and shows a job under every source that found it. Visit timestamps are persisted in SQLite; “New since last visit” uses discovery time while ordering always uses publication time. Background runs leave visit timestamps alone. Unknown publication dates stay out of the dated inbox.

## LinkedIn searches and alerts

Open **Matches → LinkedIn searches** and choose a search under Best fit (P1), Wider (P2) or Second technology (P3). The same searches open from **Settings → Job search**. The searches come from your role. They cover your home country and, when you look in Europe, jobs across Europe, remote ones and, if you need a visa there, visa sponsorship. They open with the past week selected and the newest results first. On LinkedIn’s results page, turn on **Job alert** for that search. Use **Manage alerts** to set daily or weekly delivery and pick email, LinkedIn notifications, or both. [LinkedIn job alerts help](https://www.linkedin.com/help/linkedin/answer/a511279)

Use **Matches → Paste a job** to bring in an interesting listing. Paste its URL and description. If the paste does not include labelled title, company and location lines, enter those fields in the form. The job opens in the detail pane and stays available in Saved. Claude evaluates eligible Manual entries in the background while you can begin preparation. Top matches shows the highest-ranked results up to your configured shortlist size.

### The LinkedIn reader

The reader is a job source that is **off until you switch it on**, in **Settings → Job search** or on the set-up page. Switched on, the daily run and **Search now** read LinkedIn beside the other sources.

LinkedIn’s terms do not allow programs to read its pages, however rarely, and its robots file refuses every program that it does not list. So this reader cannot work as the other sources do: it presents itself as a desktop browser and does not ask the robots file. LinkedIn can refuse it at any time. You decide whether to use it.

**What is sent to LinkedIn:** the words and places of your LinkedIn searches, with the settings of the links (past week, newest first, work mode), and the number of each job whose page is read. Nothing else about you: no sign-in, no cookie, no résumé. As any website does, LinkedIn sees your internet address.

**The limits:**

- One run asks at most 6 searches, the first ones of your list, and at most 15 job pages, one request at a time with 10 seconds between two.
- LinkedIn is read at most twice a day, by your computer’s local day: the daily run and one more. A run that reaches midnight ends there. If the computer’s clock is set back before the day of the last run, nothing is asked.
- Switching the reader off also stops a running search before its next request.
- A job’s page is read only when its title fits your role and the job is not stored with a description yet. A job’s page that sends the reader on to another address of a job page, on LinkedIn or one of its country addresses, is followed once, and that counts as a page. A page that leads anywhere else, such as a closed job, or that has no description is skipped.

**When LinkedIn refuses** (status 401, 403, 429, 999 or a server error, a page that asks you to sign in, three job pages in a row without a description, or a search answer that is neither a list of jobs nor LinkedIn’s empty page), the reader stops at once, keeps the jobs it has read and asks nothing more until the next day, also not after **Search now**. The LinkedIn line in the list of sources then says that LinkedIn refused and that the app asks again tomorrow.

No other job source asks a LinkedIn address.

A timeout or a lost connection is no refusal. It ends that run, keeps the jobs read so far, and the day’s second run may ask again.

## Evaluation

After each run, Claude Sonnet with medium effort evaluates up to 20 eligible jobs by default. Newer discovery dates have priority. Within each discovery day, the selector uses eligibility tier before rule score. The selector uses each job’s eligibility window, requires a description, includes saved opportunities and reuses current evaluations. Profile, criteria, or posting changes mark stored evaluations stale until refreshed. The prompt treats external descriptions as untrusted data.

Technical fit contributes 30 points, experience 25, culture 15 and career alignment 30. The bands are **Apply** at 75+, **Apply with gaps** at 60–74, **Consider** at 45–59, and **Skip** below 45. Evaluations store a reason, gaps, and an eligibility note. Top matches respects the separate shortlist size setting. Rule scores and prior evaluations remain accessible when a Claude run fails. See [PREPARATION.md](PREPARATION.md) for CLI diagnostics.

## Import contract

POST JSON to `/api/jobs/import`, or paste into the inbox importer:

```json
{"source":"Landing.jobs","jobs":[{"id":"source-id","title":"Backend Developer","company":"Actual company","url":"https://actual-employer.example/job/123","location":"Lisbon, Portugal","countries":["PT"],"work_mode":"hybrid","date":"2026-09-30T10:00:00Z","description":"Actual full posting text"}]}
```

This is a schema example, not a discovered vacancy. At most 200 rows per import. HTTP(S) links only; rendered descriptions use text content. Candidate personal data stays in the existing local workspace. Source health records failures instead of silently reporting an empty successful search.

## Preparing top matches

Choose **Prepare all** to process the shortlist in order, or open one job and choose **Prepare this job**. Watch each job’s progress under Top matches. **Prepare top matches after evaluation** is enabled by default in Daily run settings and uses your Claude allowance. If the company website confirms visa, work-permit or Blue Card support, the job detail shows the exact quote and source URL. Confirm that support applies to your role before applying. See [Application preparation](PREPARATION.md).
