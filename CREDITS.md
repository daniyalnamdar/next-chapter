# Credits

Next Chapter stands on other people's work. Thank you.

## Method

**ai-job-search** by Mads Lorentzen, MIT licence
<https://github.com/ai-job-search-dev/ai-job-search> (first published at <https://github.com/MadsLorentzen/ai-job-search>)

The job search in Next Chapter began as an integration of that project. The way jobs are judged still follows its method: hard gates before any score (work authorisation, language, location), its scoring weights and bands, and a short follow-up after ten quiet days, two at most.

Its licence notice:

```
MIT License

Copyright (c) 2026 Mads Lorentzen and ai-job-search contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Persian poetry

[**Ganjoor**](https://ganjoor.net/), a free library of classical Persian poetry. The verse on Home comes from its public API, and the couplets in `content/poems.json` link to their poems there. The verse is off until you switch it on in Settings.

## Online sources

What the app can read, where each is documented, and what it asks for. The terms were read on 2026-12-28 and can change.

### Jobs

| Source | Documentation or terms | What it asks for, and how it is read |
| --- | --- | --- |
| Greenhouse job board API | <https://docs.greenhouse.io/job-board.html> | Official public API, no key. Only companies on your watchlist. |
| Lever postings API | <https://github.com/lever/postings-api> | Official public API, no key. Only companies on your watchlist. |
| Ashby public job posting API | <https://developers.ashbyhq.com/docs/public-job-posting-api> | Official public API, no key. Only companies on your watchlist. |
| Arbeitnow | <https://www.arbeitnow.com/blog/job-board-api> · <https://www.arbeitnow.com/terms> | Free job board API. Its terms ask for a link back to arbeitnow.com. |
| Remote OK | <https://www.remoteok.com/faq> | Asks for a link to the job's address on Remote OK and that Remote OK is named as the source. |
| Himalayas | <https://himalayas.app/docs/remote-jobs-api> | Asks for a visible link to the job on Himalayas, a visible credit of the source and that the apply link is used unchanged. Forbids passing its jobs on to other job boards. |
| freehire | <https://freehire.me/jobs-api> · <https://freehire.me/terms> | Used without a key, for personal, non-commercial use. |
| WeAreDevelopers | <https://www.wearedevelopers.com/jobs.md> · <https://www.wearedevelopers.com/agents.md> | Pages offered to programs. Asks to cite with attribution and forbids bulk mirroring. |

Off until you switch them on:

| Source | Address | Why |
| --- | --- | --- |
| LinkedIn | <https://www.linkedin.com/legal/user-agreement> | Its terms do not allow programs to read its pages. |
| Landing.jobs | <https://landing.jobs/tos> | Its terms do not allow programs to read its pages. |
| Kariyer.net | <https://www.kariyer.net> | No feed for programs, and its terms give no permission for them. |
| Relocate.me | <https://relocate.me> | No feed for programs, and its terms say nothing about them. |

### Daily reading and News

| Source | Documentation or terms | What it asks for, and how it is used |
| --- | --- | --- |
| ZenQuotes | <https://docs.zenquotes.io/zenquotes-documentation/> | Asks for the visible credit "Inspirational quotes provided by ZenQuotes API" with a link to <https://zenquotes.io/>. |
| Ganjoor | <https://api.ganjoor.net> | Persian poems. No terms published; credited as a courtesy. |
| Hacker News, through the Hacker News Search API by Algolia | <https://hn.algolia.com/api> | Public API, no key. The source of the top stories. |
| News feeds in `content/news-sources.json` | Each feed's site | Named as the source of the links they give. |
| YouTube channel feeds | <https://www.youtube.com/t/terms> (YouTube's terms) | The app reads the feeds of the channels in `content/news-sources.json`. |

### Calendar

| Source | Documentation or terms | How it is used |
| --- | --- | --- |
| Google Calendar | <https://support.google.com/calendar/answer/37648?hl=en> | Your own private feed, only if you connect it. |

## Design

The AI settings screen is modelled on Orca's.

## Libraries

| Library | Used for | Licence |
|---|---|---|
| [FastAPI](https://github.com/fastapi/fastapi) | The web app | MIT |
| [Starlette](https://github.com/Kludex/starlette) | The base of the web app | BSD-3-Clause |
| [AnyIO](https://github.com/agronholm/anyio) | Running code across threads | MIT |
| [Uvicorn](https://uvicorn.dev/) | The local web server | BSD-3-Clause |
| [HTTPX2](https://github.com/pydantic/httpx2) | The tests | BSD-3-Clause |
| [certifi](https://github.com/certifi/python-certifi) | Certificates for online requests | MPL-2.0 |
| [icalendar](https://icalendar.readthedocs.io/) | Reading calendar feeds | BSD-2-Clause |
| [recurring-ical-events](https://recurring-ical-events.readthedocs.io/) | Repeating calendar events | LGPL-3.0-or-later |
| [ReportLab](https://www.reportlab.com/) | Writing résumé and cover letter PDFs | BSD |
| [pypdf](https://github.com/py-pdf/pypdf) | Reading PDFs | BSD-3-Clause |
| [pdfplumber](https://github.com/jsvine/pdfplumber) | Checking the layout of written PDFs | MIT |
