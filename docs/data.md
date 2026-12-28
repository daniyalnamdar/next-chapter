# Your data and backup

Everything that belongs to you is in `data/`, which Git ignores.

`data/tracker.sqlite3` stores applications, linked interviews, prep, connections, task snapshots, completion and notes. `data/calendar-settings.json` contains the private Google feed credential; treat a backup containing it as private. Paths are relative to the project, not the shell's working directory. Data and caches are excluded from Git. No examples are inserted into your real database.

To back up, stop the local server and copy the entire `data/` folder and `content/`. Restart afterward. Restore by stopping the server and replacing those files with your backup. To back up only the database while the app is running, use SQLite's backup command if the `sqlite3` CLI is installed:

```sh
sqlite3 data/tracker.sqlite3 ".backup '/absolute/path/to/tracker-backup.sqlite3'"
```

## Other places for the files

These variables override the local paths, for example for an isolated test copy:

| Variable | What it names |
| --- | --- |
| `TRACKER_DATABASE` | The SQLite database. The news and reading caches are kept beside it. |
| `TRACKER_CALENDAR` | `calendar-data.json` |
| `JOB_CAREER_WORKSPACE` | The folder with your profile, CV and documents |
| `JOB_CRITERIA_FILE` | The search criteria |
| `JOB_PROVIDERS_FILE` | The AI settings |
| `PORT` | The port, 5055 by default |
