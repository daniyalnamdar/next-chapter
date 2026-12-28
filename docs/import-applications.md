# Import older applications

`src/next_chapter/applications/application_import.py` records applications you sent before you used Next Chapter. It is a command-line tool. It reads a folder with one sub-folder per company, such as the place where you keep the CV you sent to each one.

A company is imported when its earliest PDF falls in the period you give. The date of a PDF is the day the file was last modified, in your computer's time zone. That day becomes the date of the application. The role is `Role unrecorded` and the status is `No response`; correct both in the app where you know better.

## The folder

```text
applications/
  Acme Corp/
    cv.pdf              12 April 2026
    cover-letter.pdf    14 April 2026
  Birch Studio/
    cv.pdf              3 June 2026
  Cedar Labs/
    notes.txt
  pdfs/
    cv.pdf              1 April 2026
```

The name of a sub-folder is the name of the company. Only PDF files directly inside it count. The tool never changes this folder.

It skips a company folder and gives the reason when:

- the company already has an application; upper and lower case, punctuation and extra spaces are ignored, but the words must split the same way: `Acme A.S.` and `Acme AS` stay two companies
- the earliest PDF is outside the period
- there is no PDF in the folder

It also skips a folder named `pdfs`, which is taken as a shared folder and not a company.

## 1. Dry run

Give the database, the folder and the period. Both dates are required, and both days are part of the period. The tool refuses a `--from` date after the `--to` date.

```sh
.venv/bin/python -m next_chapter.applications.application_import data/tracker.sqlite3 ~/Documents/applications \
  --from 2026-03-01 --to 2026-05-31 > data/import-plan.json
```

This changes nothing in the database. It writes the plan to `data/import-plan.json`. For the folder above and an empty tracker, the plan is:

```json
{
  "before": 0,
  "rows": [
    {
      "folder": "Acme Corp",
      "company": "Acme Corp",
      "date_applied": "2026-04-12",
      "status": "No response",
      "source": "imported"
    }
  ],
  "skipped": [
    {
      "folder": "Birch Studio",
      "reason": "Earliest PDF date 2026-06-03 is outside 2026-03-01 to 2026-05-31"
    },
    {
      "folder": "Cedar Labs",
      "reason": "No PDF in the company folder"
    },
    {
      "folder": "pdfs",
      "reason": "Shared PDF directory"
    }
  ]
}
```

`before` is the number of applications in the database now. Read `rows` and `skipped` before you go on. To leave a company out, move its folder away and repeat the dry run; do not edit the plan.

## 2. Apply

Run the same command with the plan you reviewed:

```sh
.venv/bin/python -m next_chapter.applications.application_import data/tracker.sqlite3 ~/Documents/applications \
  --from 2026-03-01 --to 2026-05-31 --apply-plan data/import-plan.json
```

The tool makes the plan again and compares the two. If the folder or the applications changed since the dry run, it stops and imports nothing; repeat the dry run then. Otherwise it saves a copy of the database in `backups/`, beside the database, and adds the applications. It prints the path of the copy and the number of applications before and after.

You can run the tool again at any time. A company that is already recorded is not imported twice.
