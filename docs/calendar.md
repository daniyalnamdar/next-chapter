# Calendar

The calendar is optional. It puts your tasks on Home.

## Connect your Google Calendar

1. Open [Google Calendar settings](https://calendar.google.com/calendar/u/0/r/settings).
2. Under **Settings for my calendars**, choose your calendar, then **Integrate calendar**.
3. Copy **Secret address in iCal format**.
4. In the app, on Home, click **Connect Google Calendar**, paste that URL into the local form, and click **Save & sync calendar**.

The app fetches your calendar immediately. **Refresh from Google** downloads the latest feed directly from Google, updates `data/calendar-data.json`, and updates your checkable tasks. There is no need to run an export script. Page loads automatically fetch once per local day; manual Refresh always requests a new copy. Google may briefly cache its feed, so changes can take a little time to appear.

This connection is read-only. Edit your plan in Google Calendar; mark tasks done and add notes here. The app expands recurring events, observes exclusions/cancellations, and uses event UIDs plus original occurrence IDs to preserve completion when individual events move or are renamed. It imports the current Monday through the next 14 days; prior imported task history stays in SQLite.

Your private URL is stored in `data/calendar-settings.json` with user-only file permissions (0600), excluded from git. The API never returns the URL. It is sent only to Google over verified HTTPS. Do not share it or put it in screenshots; Google explains how to reset it in its [calendar feed instructions](https://support.google.com/calendar/answer/37648?hl=en). Some work/school accounts do not offer this link; the administrator controls availability. This version connects one calendar feed. Use Update connection to replace it.

Missing connectivity, invalid feeds or server errors preserve your last saved schedule and checkoffs and display a warning. Recurring calendar sync requires the `icalendar` and `recurring-ical-events` packages included in pyproject.toml.

## Optional manual calendar export

Without a Google feed configured, Home can still read **`data/calendar-data.json`**. In that mode, Refresh rereads the file. With a feed configured, Refresh downloads Google Calendar first and replaces that local snapshot.

The exporter normalizes JSON from your calendar connection. It **does not automatically inherit Codex/Claude connector access** and does not contact Google itself. Use an available calendar connection to retrieve a complete event snapshot, then save the returned events locally. No calendar plugin is installed or authorized by this app.

1. Ask your calendar-connected assistant for all events from today through the next 14 days. Include every page, expand recurring events into individual occurrences, include stable event IDs, title, start, end, description, and offsets/timezones. If calling Google Calendar directly, use `singleEvents=true`; combine all pages first.
2. Save the returned JSON as `data/calendar-export.json` (or a file elsewhere). An array in the format below works, as does a Google Calendar response with an `items` array or a connector response with an `events` array.
3. Run:

```sh
python3 scripts/export_calendar.py --input data/calendar-export.json
```

4. Click **Refresh** in Home → Today. Check off tasks with one click. A note is saved when you add it, with Enter or **Add**. Until then it is only a draft in the open page.

The export command also accepts stdin and an output path:

```sh
python3 scripts/export_calendar.py --input - --days 14 --output data/calendar-data.json < data/calendar-export.json
```

Example output (replace the sample date with your actual schedule):

```json
[
  {
    "id": "stable-calendar-event-id",
    "title": "Gym",
    "start": "2026-09-23T18:00:00+03:00",
    "end": "2026-09-23T19:00:00+03:00",
    "description": "Strength training",
    "category": "gym"
  }
]
```

`id` and `category` are optional; the four original fields remain supported. IDs are recommended: completion and notes survive title, time and date moves. Without IDs, matching uses local date + exact title; a time move is preserved, but renaming/moving to another date creates a new task. Same-day duplicate titles use start time as a tie-breaker, so stable IDs are particularly useful for those. When merging several calendars, namespace IDs by calendar to avoid collisions.

An export is a **complete replacement snapshot for today and upcoming days**. Events removed from that snapshot disappear from current/future task lists and report denominators, while prior-day snapshots are retained as history when the export window advances. An empty valid `[]` clears the present/future schedule. Missing or malformed files keep saved tasks and show a warning. Files last modified before today show a stale warning. Export validation completes before the previous file is replaced.

The app syncs the local file on page load and when you press Refresh. It only records schedules that have been fetched or imported; it cannot reconstruct weeks never imported. Overnight/multi-day events belong to the local date they start. All-day Google events are labeled “All day.” Times use the computer's timezone; explicit offsets are recommended for manual exports. Gym is detected from `category: "gym"` or titles containing gym, workout, fitness, باشگاه, or ورزش.
