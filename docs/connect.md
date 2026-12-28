# Connect

Open Connect from the sidebar or phone navigation. The previous Networking links redirect here. Applications still shows each application's linked contacts, and Weekly report counts invites by the day they were logged.

Connect prepares LinkedIn and Google search links, an invite note, a message for after acceptance, and one follow-up. You choose whom to contact and do the outreach yourself. Log an invite with **I sent the invite**, or use **Add a person** to log someone you found elsewhere. **Not now** hides that company for 30 days.

## Suggestions

Connect groups companies by recent applications, ranked roles you can take, and jobs that name one of your technologies. Companies appear in the first eligible group. Each group returns a company count and up to 12 targets. The third group stays empty until your technologies are stored (see [role.md](role.md)).

A technology matches only as a whole term, ignoring upper and lower case: `Go` is not in "Google" or "Go-to-market", and "PHP/Symfony Developer" names both. A hyphen may join it to other words, as in "Python-focused" or "Senior-PHP-Entwickler". For a name of one or two characters only a job word from `role_words` may follow the hyphen, as in "Go-Entwickler", and nothing may stand before it, as in "Objective-C". Jobs with a match in the title come first, then the newest.

The last tab, **Companies to know**, lists the `companies` of the content file that share a technology with you. Without one the tab is not shown.

## Where a draft comes from

The templates in `content/connect.json` hold no facts about a person. The app fills these parts:

| Placeholder | Comes from |
| --- | --- |
| `{hi}`, `{thanks}` | The greeting with the contact's first name. Every template starts with one of them and has none further on. |
| `{company}`, `{role}` | The job or the application. Without a title the role reads "open". |
| `{about}` | Your role's sentence in `roles`, with your first two technologies as `{tech}`. |
| `{pitch}` | Your own line. Messages may use it, notes may not. |
| `{location}` | One of the six sentences in `location`, chosen by the job's eligibility tag and by whether your profile has a city or country. They become `{place}`. Only a job tagged `sponsorship` gets the sentence about a visa. |

`{about}`, `{pitch}` and `{location}` are whole sentences, and each may be empty. Braces in your own text, a company or a name stay text.

An invite note that is longer than 300 characters with the name filled in drops its `{about}` sentence. That version is `short_note` in the response.

A prepared message can be reused if the newest finished résumé revision has outreach text without the words “year” or “years.” Connect uses the invite note from its templates. When a contact has an empty message or follow-up, Connect generates that draft on read, so it follows a change to your role, profile or pitch at once. That holds until you save the contact from its edit dialog: this stores the message and the follow-up as the dialog shows them, and a stored text never changes by itself. Empty the field and save to get a generated draft again.

## Your pitch

One line about your work, for example a result you are proud of. Write it under **Your pitch** on the Connect page. It is at most 200 characters, without line breaks, tabs or hidden characters, and it may be empty. In a message a comma, colon, semicolon or dash at its end is dropped and a missing full stop is added. A smiley such as `:)` stays as it is. A line without a letter or digit is left out. The pitch is stored in the `preferences` table under the key `connect_pitch`.

## Searches

The people searches use your first two technologies, the first two job titles of your role in `content/roles.json`, and the `manager_terms` of your role. The terms of an audience or a standing search may use `{tech_terms}`, `{engineer_terms}`, `{manager_terms}` and `{country}`, and the label of a standing search may also use `{tech}`. A standing search that needs a value you have not set is left out.

## Change the content

The templates, sentences, search terms, audiences and their order, the companies and the weekly invite goal live in `content/connect.json`. Braces may only hold a placeholder this page names for that text. Restart the app after a change. If this file or `content/roles.json` is broken, Connect answers 503 and the terminal names what it refused, for example `roles.devops.about_plain`. Then run the tests: they check the shipped file.

**A role's sentences.** Add an entry to `roles` with the role's `id` from `content/roles.json`. A key you leave out comes from `general`.

| Key | Value |
| --- | --- |
| `about` | One sentence with `{tech}`, such as "I'm a DevOps engineer working with {tech}." |
| `about_plain` | The same without technologies, such as "I'm a DevOps engineer." |
| `manager_terms` | LinkedIn search terms for the people who lead that kind of team, in brackets and joined with `OR`. |

**A company.** Add an object to `companies` with its `name`, its `technologies` and a short `why`. Spell the technologies the way people list them. A row without `technologies` is shown to nobody. The `why` text addresses nobody and names no person.

## Routes

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/connect` | Week counts, due reminders, contacts, company groups, audiences, standing searches, curated companies, and the pitch. This request is read-only. |
| PUT | `/api/connect/pitch` | Saves `{"pitch": "..."}` and returns it as stored. |
| POST | `/api/connect/people` | Creates an invited contact and returns it with HTTP 201. Requires `name`, `company`, and `audience`. Accepts `reason`, `application_id`, `job_id`, `profile_url`, `message`, `follow_up`, and `note`. |
| PUT | `/api/connect/people/<id>` | Updates and returns a contact. Accepts `name`, `company`, `audience`, `stage`, `profile_url`, `message`, `follow_up`, and `note`. |
| POST | `/api/connect/people/<id>/action` | Applies `accepted`, `not_yet`, `message_sent`, `follow_up_sent`, or `replied` and returns the contact. |
| POST | `/api/connect/skips` | Accepts `company` and returns its normalized ID and the date it becomes visible again. |

Errors return a JSON object with an `error` string. Invalid input returns 400, a missing or non-networking contact returns 404, and unavailable content returns 503.

## Contact stages

| Event | Stage | Stage date | Next check | Follow-ups |
| --- | --- | --- | --- | --- |
| Invite logged or Invited selected | Invited | Today | Today + 7 days | Reset to 0 |
| Accepted or Connected selected | Connected | Today | Today | Retained |
| Not yet | Invited | Retained | Today + 7 days | Retained |
| Message sent or Messaged selected | Messaged | Today | Today + 7 days | Reset to 0 |
| Follow-up sent | Messaged | Retained | Cleared | Set to 1 |
| Replied or Replied selected | Replied | Today | Cleared | Retained |
| Closed selected | Closed | Today | Cleared | Retained |

Saving a contact without changing its stage keeps the stage date, next check and follow-up count. A nonempty next check is due on or after its date. The page shows messages first, follow-ups second, and acceptance checks third, with the oldest next check first within each kind.

Contacts are networking activities in SQLite. Older contacts start as Invited with a next check seven days after the invite. Linked older contacts inherit the application company and use the applied draft. The `connect_skips` table holds normalized company IDs and their expiry dates.
