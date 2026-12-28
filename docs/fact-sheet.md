# Your CV and your fact sheet

The app writes résumés, letters and answers from facts you have confirmed. Those facts live in the fact sheet: one Markdown file, `profile.md`, in the workspace folder. Your main CV is stored next to it as `cv.pdf`. The workspace folder is `data/workspace/`, or the folder in `JOB_CAREER_WORKSPACE`.

**Only your own save makes a text the source of facts.** The AI can draft a fact sheet from your CV. The draft stays in memory: it is not written to `profile.md`, and your profile is not changed. Read it, correct it, then save it.

## Routes

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/cv` | `{"present": false}`, or `present`, `pages`, `size` in bytes and `updated`. |
| PUT | `/api/cv` | Takes `{"content": "<the PDF, base64>"}`, stores the CV and returns the same details. |
| DELETE | `/api/cv` | Removes the CV and returns `{"present": false}`. |
| GET | `/api/fact-sheet` | `text` and `updated`. Without a fact sheet, `text` is empty and `updated` is `null`. |
| PUT | `/api/fact-sheet` | Takes `{"text": "..."}`, saves the fact sheet and returns it. |
| POST | `/api/fact-sheet/draft` | Starts a draft from the CV in the background. Returns HTTP 202. |
| GET | `/api/fact-sheet/draft` | The latest draft: `status`, `text`, `questions`, `suggested_profile`, `error` and `generated_by`. |

Errors return a JSON object with an `error` string. Invalid input returns 400. A `profile.md` that is not UTF-8 returns 409. Asking for a draft returns 400 when there is no CV and 409 while another draft is being written. Every write must be sent as `application/json`, including a DELETE or POST without a body of its own: send `{}`.

## The CV

The CV is a PDF of at most 1,400,000 bytes with 1 to 10 pages and at most 100,000 characters of text. A scan is refused, because it has no text to read. The new file replaces the old one only after it has passed every check, so a failed upload leaves the CV you had.

If you put `cv.pdf` in the folder yourself and it breaks one of the rules for pages or text, `pages` is `null`.

## The fact sheet

The fact sheet holds up to 60,000 characters and cannot be empty. Saving a changed text keeps the version before as `profile.md.bak`.

If you edit `profile.md` yourself, save it as UTF-8, with or without a byte-order mark. The app does not show or replace a file in another encoding: convert it to UTF-8 first.

## The draft

`status` is `idle`, `running`, `done` or `failed`. The result is kept until the next draft starts or the app stops.

The AI gets the text of the CV as data and may write only what the CV states, one fact per line. Contact details stay out of the text. Whatever is unclear or looks contradictory is in `questions`.

`suggested_profile` has the shape of `GET /api/profile`. It is a suggestion for the profile form and is saved nowhere. A value the profile would refuse is left empty, and a link it would refuse is left out.

`generated_by` names the AI account that wrote the draft. `error` is one sentence when a draft has failed.
