# Your role

Your role and the technologies you work with are one setting, stored on your computer in the `preferences` table under the key `role`. The roles you can choose from ship in `content/roles.json`.

## Fields

| Field | Rule |
| --- | --- |
| `role` | Empty, or the `id` of a role in `content/roles.json`. |
| `technologies` | Up to 30 entries, the most important first. Each is one line of 1 to 40 characters, without tabs or hidden characters. Spaces around an entry are removed, and an entry that repeats an earlier one is dropped, ignoring upper and lower case. |
| `years` | Years of professional experience, a whole number from 0 to 60. |
| `level` | Empty, `junior`, `mid`, `senior` or `lead`. |

## Routes

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/role` | The stored object with every field. Before the first save: an empty role, no technologies, `years` 0 and an empty level. |
| PUT | `/api/role` | Saves the whole object and returns it as stored. |
| GET | `/api/role/presets` | The list of roles in `content/roles.json`, in the order of the file. |
| GET | `/api/role/ai-technologies` | The list in `content/ai-technologies.json`, in the order of the file. |

```json
{"role": "devops", "technologies": ["Kubernetes", "Terraform", "Go"], "years": 5, "level": "senior"}
```

An unknown role, an unknown or missing field, a wrong type or a broken limit returns 400 with an `error` sentence that names the field. Nothing is saved then.

## AI technologies

Under **AI**, the page offers the same names for every role, beside the role's own suggestions. They are in `content/ai-technologies.json`. A name you pick is one of your `technologies` like any other, under the same limits: it scores jobs, makes searches and shapes Prep lessons. The app never makes a name you did not pick a gap by itself (one you write into `gap_terms`, under **Every rule (JSON)** in Search criteria, is one), and none of them counts for the 12 to 20 technologies of a role, so do not add them to a role's list.

To add one, add it to that file and restart the app. It has at most 40 characters. Check that it is found as a whole word and not inside another one; a name that is also an everyday English word belongs in `content/everyday-names.json` too.

## In the code

`src/next_chapter/jobs/role.py` has two functions for other modules:

- `read_role(conn)` returns the stored object, the same as `GET /api/role`.
- `preset(role_id)` returns the role's entry from the content file, or `None` for an empty or unknown id.

## Add a role

1. Add an object to the list in `content/roles.json`. Its place in the file is its place in the list people see.

   | Key | Value |
   | --- | --- |
   | `id` | A short name in lowercase letters that no other role uses. It is what gets stored, so do not change it later. |
   | `label` | The name people see, at most 40 characters. |
   | `summary` | One plain sentence of at most 90 characters that says what the person does. |
   | `titles` | 4 to 8 job titles that employers use, the most common first. |
   | `technologies` | 12 to 20 common technologies, the most common first, spelled the way their makers spell them. |

   A title or technology has at most 40 characters and appears once in its list. Keep both lists neutral: no single ecosystem dominates a role.
2. Give the role news sources in `content/news-sources.json`: at least 3 feeds and 2 channels. The channels carry its `id` in `roles`, so that people who list no technologies get them too. A feed carries its `id`, or one of its technologies in `technologies`: feeds that already do so count. [daily reading and News](news-and-reading.md#news) explains the fields.
3. Add the id and label to `test_shipped_roles` in `tests/test_role.py`, then run the tests.
4. Restart the app. It reads the file once, when a role is first needed. If the file is broken, the error in the terminal names the problem.

## Add a job word

A role word such as “Backend” or “Data” counts in a job's title only beside a job word, such as “Developer” or “Geliştirici”. Without that rule a “Data Entry Clerk” would fit the role Data. The last word of each title in `content/roles.json` is a job word already. The others are in `content/job-words.json`, by language.

1. Add the word to the list of its language, or add the language. Write one word of at least three letters, in lower case and with its accents. Upper case and spellings without accents are found by themselves.
2. Add each form that titles use as its own word, such as “uzman” and “uzmanı”, or “entwickler”, “entwicklerin” and “softwareentwickler”. A job word is found only as a whole word.
3. Leave out words that also name other kinds of work, such as “technician”, “operator” or “manager”.
4. Add a title with the new word to `test_job_words_in_other_languages` in `tests/test_role_matching.py`, then run the tests.
5. Restart the app. It reads the file when it starts. Save your role again to score the stored jobs with the new word.

## What the role changes in the job search

`src/next_chapter/jobs/role.py` hands the stored role to `src/next_chapter/jobs/criteria.py` when the app starts and after every save, and a save scores the stored jobs again. `src/next_chapter/jobs/criteria.py` makes the search rules from it:

| Field | What it changes |
| --- | --- |
| `role` | Which titles fit, which technologies count as a gap, and the words of the searches. Without a role nothing is searched or evaluated, and every job scores 0. |
| `technologies` | The points of a job. The first three are the main technologies: a job that names none of them stays at 59 points or below. The first two are also search words. |
| `years` | A job that asks for more than one year beyond this is a stretch. 0 means not set. |
| `level` | Which titles are a stretch, and whether entry-level jobs are hidden. |

So the order of `titles` and `technologies` matters when you add a role: the first two titles give the search queries, the first one gives the role word, the last word of every title is a [job word](#add-a-job-word), and every technology of the role's list that a user did not list shows up as a gap. A shipped technology that is also an everyday English word belongs in `content/everyday-names.json` too. [JOB_SEARCH.md](../JOB_SEARCH.md#your-role) has the points, the levels and the queries.
