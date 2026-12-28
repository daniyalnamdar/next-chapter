# The set-up page and Settings

Next Chapter keeps everything it knows about you on this computer. You enter it once on the set-up page, and you can change all of it later in Settings.

## The first run

Until the set-up is finished, the main page shows five steps instead of Home. The other pages work as usual, and every step can be opened at any time.

Only **Finish** and **Skip** end the set-up. Until then the daily run does not start, so no job site is read and no job goes to an AI tool before you say so. An installation that already had a fact sheet, a role and a home country when this page came never sees it.

| Step | What it is for | Done when |
| --- | --- | --- |
| AI tool | Shows which of Claude Code and Codex this computer has, and signs you in | The tool set for Writing is found and signed in |
| Résumé | Your résumé as a PDF, your contact details and your fact sheet | The fact sheet is saved |
| Role | What you do, your technologies, years and level | A role is saved |
| Where | Where you live and may work, and where the app looks for jobs | A home country is saved |
| Job sites | Which job sites the app reads | You switched a site on or off |

- The page opens on the first of Résumé, Role and Where that is not done.
- **Save and continue** saves the open step and goes to the next one.
- A résumé that you add or replace is read at once: the app sends its text to the AI tool set for Writing and puts a draft into the fact sheet. **Read the résumé** starts this for a file that has no draft yet. Nothing uses the draft until you save it. Contact details found in the résumé fill only the fields you left empty, and a field you emptied stays empty. Reading the résumé again gives a new draft. If you changed the text in the box and did not save it, the new draft waits behind **Replace the text in the box with the AI draft**.
- **Finish and run the first search** needs a role and a home country. It ends the set-up, starts a search and opens Matches. If contact details from your résumé are not saved yet, it opens the Résumé step first, so that you can check them. It never saves a fact sheet for you.
- **Skip for now** ends the set-up without a search. Home then shows one line with links to what is still missing: the fact sheet, the role or the home country.

**Sign in** starts the sign-in of a tool, which opens your browser. The row shows "Signed in" as soon as it worked. A tool that this computer does not have shows a link to its page about installing it. See [ai-settings.md](ai-settings.md).

When the tool set for Writing is not ready and another one is, the set-up page uses the ready one for all tasks. **Use this one** picks another ready tool. In Settings nothing changes by itself: the AI tab says so and shows a button such as **Use Codex for all tasks**. A check that failed or timed out shows "Could not be checked", and then nothing is switched or offered. The résumé is read with the tool set for Writing. While that tool is known to be not ready, no reading starts and **Read the résumé** is off.

## The tabs of Settings

The address holds the open tab, for example `#settings/role`.

| Tab | Address | What you set |
| --- | --- | --- |
| You | `#settings/you` | Name, contact details and links at the top of every document, and **A Persian verse on Home** |
| Role | `#settings/role` | The same as the step. See [role.md](role.md). |
| Where | `#settings/where` | The same as the step |
| Résumé | `#settings/cv` | Your résumé and your fact sheet. See [fact-sheet.md](fact-sheet.md). |
| Writing | `#settings/writing` | Your own rules for every text, and words that must not appear |
| AI | `#settings/ai` | The sign-in, model and thinking level of each tool, a command of your own, and which tool does what. See [ai-settings.md](ai-settings.md). |
| Job search | `#settings/search` | The daily run, notifications, search criteria, import, and the sources with their health and a switch each |

Tabs with a **Save** button save when you press it. The choices on the AI tab, the switches of the sources and the verse switch are saved at once. A tab keeps what you typed while you visit another page, but not when you reload.

A source that you switch off is not read any more. The jobs it already found stay. A source that covers one country runs only while you live there or look for work there, and cannot be switched on otherwise. Every source starts switched on except Kariyer.net, Relocate.me, Landing.jobs and LinkedIn, which are off until you switch them on; each says why under its name. See [the daily search](../JOB_SEARCH.md#daily-search) and [the LinkedIn reader](../JOB_SEARCH.md#the-linkedin-reader).

## A Persian verse on Home

The switch is off until you turn it on, also on an installation that was in use before it came. Switched on, Home shows a verse by Hafez, Rumi or Saadi from ganjoor.net beside the quote of the day; switched off, the card is gone and Ganjoor is not asked. See [the daily reading](news-and-reading.md#daily-reading).

## Routes

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/setup` | `finished`, and `cv`, `role` and `where`, which say whether that part is saved. The first call decides `finished` and stores it: true when all three parts are there already, false otherwise. After that only PUT changes it. |
| PUT | `/api/setup` | Takes `{"finished": true}` or `{"finished": false}` and returns the same answer as GET. |
| GET | `/api/role/preview?role=frontend` | What a role brings: `news`, `connect` and `prep`, short lists of news topics, kinds of people and practice tracks. It only reads. The technologies you list add more. An unknown role returns 400. |
| GET | `/api/sources` | `sources`, a list with `name`, `places`, `on` and `available` for each job source, and `watchlist`, the number of companies you follow. A source that is off until you switch it on also has a `notice` to show under it. |
| PUT | `/api/sources` | Takes `{"off": ["Himalayas"]}`, the whole list of sources to leave out, and returns the same answer as GET. A source with a `notice` changes only when it is named: `opt_in` switches it on, as in `{"off": [], "opt_in": ["LinkedIn"]}`, and `off` switches it off. |
| GET | `/api/preferences/verse` | `on`, whether Home shows the Persian verse. |
| PUT | `/api/preferences/verse` | Takes `{"on": true}` or `{"on": false}` and returns the same answer as GET. |
| GET | `/api/location/options` | What the Where tab offers: `countries` with `code` and `name`, `groups` such as the EU with the codes of their `countries`, and `languages`. |

Invalid input returns 400 with one sentence in `error`, and nothing is changed.
