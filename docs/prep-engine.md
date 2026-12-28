# Prep engine API

Prep reads the curriculum in `content/prep/` at startup and stores lessons, progress, review history and notes in SQLite. The stored role and technologies decide which part of the curriculum a user sees. They are read on each request, so a change shows without a restart.

All dates used for practice are calendar dates in `YYYY-MM-DD` format, in the time zone of the tracker. Lesson and note write timestamps are UTC ISO 8601.

## Routes

Send JSON for POST and PUT requests, including an empty object for a lesson request. Successful responses are JSON with HTTP 200. On valid JSON requests, an unknown item returns 404 with `Prep item not found.`, and an invalid rating or note returns 400 with a plain-text message. If the curriculum fails to load, every Prep route returns 503 with `The Prep curriculum is unavailable.`

### `GET /api/prep/overview`

Returns the tracks of the user with their groups and items, the next new item per track, and the due items. Every count and list here holds only the items of these tracks. Due items are ordered by due date, with the order of the page breaking ties. This request queues each track's next item if it has no lesson record.

`counts.learned` includes mastered items. `streak` counts consecutive practice dates ending today or yesterday. Prep reviews and legacy LeetCode and system-design activity both count. `practiced_days` lists distinct Prep review dates from Monday through Sunday in ascending order. `practiced_days_this_week` is the length of that list.

This fresh-database response shows the first entry of each populated array. The full response includes every track of the user, with its groups and items.

```json
{
  "counts": {
    "due": 0,
    "learned": 0,
    "mastered": 0,
    "total": 147
  },
  "due": [],
  "next": [
    {
      "difficulty": "Easy",
      "due": null,
      "group": "arrays-hashing",
      "id": "lc-two-sum",
      "kind": "coding",
      "lesson": "queued",
      "rung": null,
      "state": "new",
      "title": "Two Sum",
      "track": "coding"
    }
  ],
  "practiced_days": [],
  "practiced_days_this_week": 0,
  "streak": 0,
  "today": "2026-12-23",
  "tracks": [
    {
      "blurb": "About 80 problems, grouped by the pattern that solves them.",
      "groups": [
        {
          "id": "arrays-hashing",
          "items": [
            {
              "difficulty": "Easy",
              "due": null,
              "group": "arrays-hashing",
              "id": "lc-two-sum",
              "kind": "coding",
              "lesson": "queued",
              "rung": null,
              "state": "new",
              "title": "Two Sum",
              "track": "coding"
            }
          ],
          "learned": 0,
          "name": "Arrays and hashing",
          "total": 8
        }
      ],
      "id": "coding",
      "learned": 0,
      "mastered": 0,
      "name": "Coding patterns",
      "total": 80
    }
  ]
}
```

List items use `new`, `learning` or `mastered` for `state`. `difficulty` is null for concepts and designs. `due` is null for new and mastered items. `rung` is null for new items and an interval index for items with progress.

### `GET /api/prep/items/<id>`

Returns the item with display names, resource links, the lesson object, progress and a note. The request queues a lesson if the item has no lesson record. A group's watch links override its track's links. A watch link searches for the item's `q` or title. `focus` is null for an item without one, and `links.leetcode` is null for an item without a LeetCode problem.

Every item of the curriculum opens here, also one that is outside the user's tracks. Such an item keeps its `group_name`, and its `track` and `track_name` are null. Its watch links are the ones it has when it is in view.

```json
{
  "difficulty": "Easy",
  "due": null,
  "focus": null,
  "group": "arrays-hashing",
  "group_name": "Arrays and hashing",
  "id": "lc-two-sum",
  "kind": "coding",
  "lesson": {
    "body": null,
    "error": null,
    "generated_at": null,
    "language": null,
    "status": "queued"
  },
  "links": {
    "leetcode": "https://leetcode.com/problems/two-sum/",
    "watch": [
      {
        "label": "NeetCode",
        "url": "https://www.youtube.com/@NeetCode/search?query=Two%20Sum"
      }
    ]
  },
  "note": "",
  "outcomes": {
    "again": {"due": "2026-12-24", "mastered": false},
    "hard": {"due": "2026-12-24", "mastered": false},
    "good": {"due": "2026-12-24", "mastered": false}
  },
  "progress": null,
  "rung": null,
  "state": "new",
  "title": "Two Sum",
  "track": "coding",
  "track_name": "Coding patterns"
}
```

`lesson.status` is `queued`, `running`, `ready` or `failed`. List items also use `none` for items without a lesson record. Poll the item endpoint while a lesson is queued or running. `body` contains the generated lesson when ready. `error` contains the message when the latest write failed, including when an earlier body is still ready. `generated_at` is the last successful write timestamp, or null before a successful write. The values in a lesson body are plain text. Coding lessons put code in `solution`. `language` is the language that solution was written in. It is null for the other kinds, and for a lesson written before Prep stored it. A change of role leaves written lessons as they are. Concept and design lessons put optional example code in `example.code`.

- Coding lesson text fields are `summary`, `pattern`, `recognise`, `brute_force`, `solution`, `walkthrough`, `say_it` and `remember`. The text arrays are `hints`, `steps`, `mistakes`, `variations`, `key_points` and `recall`. The `complexity` object has `time`, `space` and `why`.
- Concept and design lesson text fields are `one_liner`, `why` and `remember`. The text arrays are `mistakes`, `key_points` and `recall`. The `example` object has `title`, `body` and `code`. The object arrays are `sections` with `heading` and `body`, `flow` with `step` and `detail`, `tradeoffs` with `option`, `good` and `cost`, `questions` with `q` and `a`, and `terms` with `term` and `meaning`.

`progress` is null until the first rating. Once a rating is saved, it follows the same object shape returned by the rating route. `outcomes` previews the due date and mastery status for each of the three review ratings. The preview calculation leaves progress and review history untouched. `note` defaults to an empty string.

### `POST /api/prep/items/<id>/lesson`

Send `{}` to write, retry, or rewrite a lesson. If the status is already queued or running, the response returns that status and the existing write continues. A failed lesson is retried only through this route. A failed or interrupted rewrite restores `ready` with the previous body and records the error. A failed or interrupted first write becomes `failed`. On startup, interrupted writes record `Writing was interrupted. Press Retry.` A successful write clears the error.

```json
{
  "status": "queued"
}
```

### `POST /api/prep/items/<id>/rating`

Send `{"rating":"good"}`, or use `again`, `hard` or `known`. This works at any lesson status. `next` is the new item at the head of this track after the rating, or null when the track is complete or the item is outside the user's tracks. When the head advances, the route queues its lesson if it has no lesson record. `due_count` is the current number of due items across the user's tracks.

```json
{
  "due_count": 0,
  "next": {
    "difficulty": "Easy",
    "due": null,
    "group": "arrays-hashing",
    "id": "lc-contains-duplicate",
    "kind": "coding",
    "lesson": "queued",
    "rung": null,
    "state": "new",
    "title": "Contains Duplicate",
    "track": "coding"
  },
  "progress": {
    "due": "2026-12-24",
    "lapses": 0,
    "learned_on": "2026-12-23",
    "reviews": 1,
    "rung": 0,
    "state": "learning"
  }
}
```

### `PUT /api/prep/items/<id>/note`

Send `{"note":"Look up the complement before inserting."}`. Notes accept up to 20,000 characters. Sending an empty or whitespace-only string clears the note and returns an empty string. Notes can be saved before any rating.

```json
{
  "note": "Look up the complement before inserting."
}
```

### `GET /api/prep/notebook`

Returns a card for each item with a review or a saved note, also when the item is outside the user's tracks. `track` and `track_name` are null then. The newest learning date comes first. Notes on unrated items follow dated cards. When a saved lesson body exists, the headline is its `one_liner` or `pattern` and the coding card's `code` field contains its `solution`, written in `language`. Cards use the saved body while a rewrite is queued or running. When a body has yet to be saved, `headline`, `remember` and `code` are empty strings and `key_points` is an empty array.

```json
{
  "cards": [
    {
      "code": "class Solution:\n    def twoSum(self, nums, target):\n        seen = {}\n        for i, n in enumerate(nums):\n            if target - n in seen:\n                return [seen[target - n], i]\n            seen[n] = i",
      "difficulty": "Easy",
      "due": "2026-12-24",
      "group_name": "Arrays and hashing",
      "headline": "Hash map lookup",
      "id": "lc-two-sum",
      "key_points": [
        "Look up the complement.",
        "Store an index.",
        "Check before inserting."
      ],
      "kind": "coding",
      "language": "Python",
      "learned_on": "2026-12-23",
      "note": "Look up the complement before inserting.",
      "remember": "Look for the missing piece of the sum.",
      "state": "learning",
      "title": "Two Sum",
      "track": "coding",
      "track_name": "Coding patterns"
    }
  ]
}
```

## Review ladder

The curriculum defines the intervals as 1, 3, 7, 14 and 30 days. Rungs start at zero. Learning dates stay fixed after the first rating. Each rating other than `known` records a review, adds one to the review count and updates the last review date. A first `again` starts the ladder with zero lapses.

| Progress | Rating | Result |
| --- | --- | --- |
| First rating | `again`, `hard`, `good` | Learning at rung 0, due tomorrow, one review |
| First rating | `known` | Mastered at rung 0, no due date, zero reviews |
| Existing, rung 0–3 | `good` | Advance one rung and schedule from today using the new rung's interval |
| Existing, rung 4 | `good` | Mastered, no due date |
| Existing, any rung | `hard` | Learning at the same rung and schedule from today using that rung's interval |
| Existing, any rung | `again` | Learning at rung 0, due tomorrow, add one lapse |
| Existing, any rung | `known` | Mastered, no due date, review count stays the same |

Good ratings on the due date lead to reviews 1, 4, 11, 25 and 55 days after learning. The fifth good review after learning marks the item mastered.

## The tracks of a user

1. The role is the stored one, as `docs/role.md` describes it. Its entry under `roles` lists its tracks. An empty role, an unknown role and a role without an entry get the tracks of `general`.
2. Inside a track, a group with `technologies` is left out unless the user lists one of them. Upper and lower case do not matter.
3. A track without any group left is left out.

Progress, lessons, reviews and notes belong to the item id. A change of role deletes nothing: items that go out of view return with their progress when the role or the technology returns.

## Lessons

The prompt holds what the user has stored about their work: role, level, years and technologies, each only when it is set. It is handed over as data that the model must not follow as instructions.

An item with its own `language` keeps it. For the other coding items the first of these steps that finds a language decides. All names come from `languages` in the curriculum folder, and upper and lower case do not matter.

1. The first of the user's technologies that is in `coding`.
2. The first of the user's technologies that is in `frameworks`: React points to JavaScript.
3. The first of the user's technologies that is in `tools`: Xcode points to Swift. A tool counts only here, because people also use Xcode for an app in Flutter.
4. The language of the user's role in `roles`.
5. The first name in `coding`.

SQL is in the first of the user's technologies that is in `sql`, or in the first name of that list.

## The curriculum folder

Prep reads every `*.json` file in `content/prep/` in the order of the file names and merges them. `shared.json` holds what several roles use. Each role has its own file, named after the role. A file is an object with any of these keys:

| Key | Value |
| --- | --- |
| `intervals` | The five review intervals in days, starting at 1. Exactly one file holds it. |
| `languages` | `{"coding": [...], "sql": [...]}`: programming languages and SQL databases, as people write them in their technologies. The first name of each list is the default. Optional are `frameworks` and `tools`, objects that point from a technology to a name in `coding`, and `roles`, an object that points from a role id to one. Exactly one file holds it. |
| `groups` | A list of groups. |
| `tracks` | A list of tracks. |
| `roles` | An object. A key is a role id of `content/roles.json`, or `general`. Its value lists the track ids of that role, in the order of the page. |

A track has `id`, `name`, `blurb`, `watch` and `groups`, the group ids in the order of the page. `watch` is a list of links with `label` and `url`, and each URL holds `{q}` where the search words go.

A group has `id`, `name` and `items`, and optionally:

- `technologies`: a list of names. Only a user who lists one of them sees the group.
- `sections`: exactly six headings for the answers to its design questions. Without it they are Requirements, Scale estimate, API, Data model, High-level design and Deep dives.
- `watch`: links that replace the links of the track.

An item has `id`, `title` and a `kind` of `coding`, `concept` or `design`. Set `q` if the watch links need other search words than the title.

- A concept or design needs a `focus` that says what the lesson covers.
- A coding item needs a `difficulty`. `leetcode` is the slug of its LeetCode problem. Without `leetcode` it needs a `focus` that describes the task.
- `language` on a coding item fixes the language of the solution. `SQL` means the SQL database of the user. Any other name is used as written, for example `Bash`.

These rules hold for all files together:

- Ids of groups, tracks and items are 1 to 64 lowercase ASCII letters, digits or hyphens. No two groups, no two tracks and no two items share an id.
- A role is in one file only. `general` must exist.
- A track names only existing groups, and a role only existing tracks.
- A group may be in tracks of several roles, but only once among the tracks of one role.

A file that breaks a rule makes the whole curriculum unavailable, and the log says why. Unknown keys are ignored. Restart the tracker after a change to the folder.

### Add an item

Add it to the `items` of a group. The order of the items is the order in which Prep teaches them. Keep the ids of existing items, because saved progress and notes hang on them.

### Add a role

1. The role needs an entry in `content/roles.json`. Its `id` is the key to use here.
2. Create `content/prep/<role>.json` with the groups and tracks that only this role has. The example below is for a role with the id `qa`.
3. Add `roles` with the list of its tracks. The shared tracks `coding` and `design` can be part of it, and a track of your own can hold shared groups such as `interview-basics`.

```json
{
 "groups": [
  {
   "id": "qa-planning",
   "name": "Test planning",
   "items": [
    {"id": "qa-risk", "kind": "concept", "title": "Choosing what to test first", "focus": "Risk, the cost of a bug, the time that is left."}
   ]
  }
 ],
 "tracks": [
  {
   "id": "qa-craft",
   "name": "Testing craft",
   "blurb": "Interview basics and the daily work of a tester.",
   "watch": [{"label": "YouTube", "url": "https://www.youtube.com/results?search_query={q}"}],
   "groups": ["interview-basics", "qa-planning"]
  }
 ],
 "roles": {"qa": ["coding", "design", "qa-craft"]}
}
```

### Add a technology group

Add a group with `technologies`, for example `"technologies": ["Django"]`, and put its id in the `groups` of a track. Give it items that make sense only with that technology. A general item belongs in a group without `technologies`.

### Point a technology or a role to a language

Add a line to `languages` in `content/prep/shared.json`, with the exact name from `languages.coding`:

- `"Django": "Python"` in `frameworks`, for a technology that is used in one language.
- `"Android Studio": "Kotlin"` in `tools`, for a program that only hints at a language.
- `"mobile": "Kotlin"` in `roles`, for a role whose users should not get the first name of `coding`.

Write a second line for another spelling that people use, such as `ReactJS`.

### Add a language

Add the name to `languages.coding` or `languages.sql`. The page marks strings, comments and keywords only in languages it knows, so add the name to `comments` in `src/next_chapter/web/static/prep.js` too, and its keywords to `keywords`. Code in any other language is shown plain. Code that does not say its language, such as the example of a concept lesson, gets its strings, comments and numbers marked, and its keywords when it starts like SQL.
