# Next Chapter

A job-search workspace that runs on your own computer.

![Home page: today's tasks, the quote of the day and counts of matches and applications](docs/images/home.png)

## Why

- Your data is kept on your computer, in one folder.
- No account and no API key. The AI work runs through a command-line tool you already use, such as Claude Code or Codex.
- One place to find jobs, apply, prepare and follow up.
- A small app you can read: Python, one SQLite file, plain JavaScript and CSS, and no build step.

## What it does

- **Home:** today's tasks, what is due, your week, notes and a quote of the day.
- **Matches:** jobs from public sources, scored against your role and places. Every job shows its source.
- **Applications:** each application with its status, last contact, contacts and interview rounds.
- **Application materials:** résumé, cover letter, form answers and an outreach note for one job, with a fit and fact check.
- **Prep:** practice topics, lessons, a review schedule and a notebook.
- **Connect:** people searches that you open on LinkedIn, message drafts and your contacts. The app sends nothing.
- **News:** top stories, posts and videos chosen for your role.
- **Weekly report:** what you did each week and whether the search is working.
- **Settings:** your details, role, places, résumé, writing rules, AI tools and job sources.

![Matches page: a list of scored jobs with their sources and the details of one job](docs/images/matches.png)

![Application materials for one job: the résumé and the cover letter with the fit score](docs/images/materials.png)

![Prep page: today's topics to learn and review](docs/images/prep.png)

The app starts in dark mode. A button at the foot of the left sidebar switches to light mode. In a window 560 pixels wide or narrower, the sidebar and this button are not shown.

## Quick start

You need Python 3.11 or newer. From this folder:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m next_chapter
```

Open <http://localhost:5055>. The server listens only on your computer. Stop it with Ctrl+C. To use another port, start it with `PORT=5057 .venv/bin/python -m next_chapter`.

The first page sets you up in five steps: an AI tool, your résumé, your role, where you look for work, and the job sites. You can skip it and change everything later in Settings. See [the set-up page and Settings](docs/settings.md).

For the AI work, install [Claude Code](https://code.claude.com/docs/en/setup) or [Codex](https://developers.openai.com/codex/cli). The tool uses its own sign-in, so the app needs no API key. See [AI settings](docs/ai-settings.md).

The app is for one person on one computer. It has no accounts and no hosted version. Run one server for one database.

## Try it with demo data

Two steps. First build a folder of invented data. This needs the test extra:

```sh
.venv/bin/python -m pip install -e ".[test]"
.venv/bin/python scripts/demo_data.py /tmp/next-chapter-demo
```

The folder must be new or empty, and outside the repository. To build it again, remove it first.

The script only builds the data. It does not start the app. Second, run the command that the script prints. If port 5055 is in use, put `PORT=5057` in front of it. Your own data is not read or changed.

Every person, company and number in the demo data is made up. **Run now** and **Refresh** there go to real sites. The folder is made for the day you build it: later its dates are old.

## Your data and privacy

Your data lives in `data/`: the database, your résumé and profile, settings and documents. Git ignores it. To back it up, stop the app and copy `data/`. If you changed files in `content/`, copy them too. See [your data and backup](docs/data.md).

What leaves your computer:

- **Job sources** get search words made from your role and places. They are read after you finish or skip the set-up: once a day while the app runs, unless you pause the daily run, and when you press **Run now**. See [the job search](JOB_SEARCH.md).
- **News** comes from the Hacker News search, news feeds and YouTube channel feeds. They are read when the app's page first loads on a day, when an open page reaches a new day, or after you change your role or technologies, even if you never open News, and when you press **Refresh** there. The Watch tab loads video thumbnails from YouTube when you open it. See [daily reading and News](docs/news-and-reading.md).
- **The quote** of the day comes from ZenQuotes, when the page first loads on a day, when an open page reaches a new day and when you press **Refresh reading**. **The Persian verse** comes from Ganjoor only if you switch it on: at those same times, and at once when you first switch it on during a day.
- **Your AI tool** gets what its task needs, such as your career facts, your résumé text and job postings. It may pass this on to its provider. See [privacy of the AI tools](docs/ai-settings.md#privacy).
- **Company websites:** preparing documents can read a few public pages of the employer. Preparation also runs by itself after the daily ranking, unless you turn that off. See [application preparation](PREPARATION.md).
- **Google Calendar**, only if you connect it, is read from your private feed address: when you connect it, when the page first loads on a day, when an open page reaches a new day, and when you press **Refresh**. See [calendar](docs/calendar.md).

Links that you open, such as job postings or LinkedIn searches, go to those sites as any link does.

## Job sources

Read from the start: freehire, Arbeitnow, WeAreDevelopers, Himalayas, Remote OK, and the public job boards of companies you add to your watchlist.

Off until you switch them on, in **Settings → Job search** or during set-up:

- **LinkedIn:** its terms do not allow programs to read its pages. You decide whether to use the reader. See [the LinkedIn reader](JOB_SEARCH.md#the-linkedin-reader).
- **Landing.jobs:** its terms do not allow programs to read its pages.
- **Kariyer.net:** its terms give no permission for programs. It runs only if Turkey is your home country or one you look in.
- **Relocate.me:** its terms say nothing about programs.

See [the daily search](JOB_SEARCH.md#daily-search). What each source asks for is in [CREDITS.md](CREDITS.md).

## Documents

- [Job search](JOB_SEARCH.md) and [application preparation](PREPARATION.md)
- [Set-up page and Settings](docs/settings.md), [your role](docs/role.md), [fact sheet](docs/fact-sheet.md)
- [Home, applications and weekly report](docs/tracking.md), [calendar](docs/calendar.md), [daily reading and News](docs/news-and-reading.md)
- [AI settings](docs/ai-settings.md), [Connect](docs/connect.md), [Prep engine](docs/prep-engine.md)
- [Import older applications](docs/import-applications.md), [your data and backup](docs/data.md)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and tests, and [AGENTS.md](AGENTS.md) for the rules of the code.

## Credits

Next Chapter stands on other people's work. See [CREDITS.md](CREDITS.md).

## Licence

MIT. See [LICENSE](LICENSE).
