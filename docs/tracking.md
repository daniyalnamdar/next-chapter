# Home, applications and the weekly report

## Home

- Select a date in the month view of **Week at a glance** to load its schedule and Notes list.
- **Notes:** type a note and press Enter or **Add**. Check each item off on its own, and remove it with its **×**. **Reflection complete** is a separate mark for the day. Only added items are saved.
- **Week** shows Monday to Sunday from the same calendar tasks as **Today**, so a checkbox changes in both and in the weekly report. Browse with the arrows or **This week**. **Refresh** in **Today** fetches calendar changes. See [calendar.md](calendar.md).
- The app starts in dark mode. The button at the foot of the left sidebar switches between dark and light, and the choice is saved. In a window 560 pixels wide or narrower it is not shown.
- **Log gym session** in Prep completes today's first unfinished gym task, or creates a completed one if there is none. Uncheck it in today's schedule to undo. These sessions survive calendar refreshes and count in the weekly totals.

## Applications and activity logs

- Applications: add/edit company, role, posting URL, applied date, status, last contact date and note. Use **No response** to close an application without a reply. For rejections, record the stage (CV screen, after interview, or unknown) and an optional reason. Search company/role/notes, filter status, and click column headings to sort. Unknown last contact is shown as “No contact yet.”
- Response rate means applications in Screening, Interview or Offer divided by all recorded applications. **No response** is a separate status, and is not counted as a reply.
- Home → **Due today** shows follow-up drafts after 10 days without a response, a second draft at least 10 days later (maximum two), and a one-click No response suggestion at day 60. Imported applications are excluded. Mark drafts sent only after sending them yourself.
- Changing an application to Screening or Interview queues an interview prep pack for the round. Review packs and request one on demand from the application; replacing a saved pack asks first. Report → **Job search review** shows the funnel and small-sample warnings, plus criteria changes that require your approval.
- Interviews: add a round, date, optional time, interviewer notes and reflection. Every interview must link to an existing application.
- Prep: **Add a note** in the Prep notebook saves a system design entry: topic, confidence from 1 to 5, resource link and notes. Older LeetCode and system design entries can still be edited. The streak counts consecutive days with a review or such an entry, not links saved from News, and keeps yesterday's count until today is over.
- Contacts: under an application, **Add contact** takes a name, and **Edit** adds date, platform and note. On the [Connect](connect.md) page, **Add a person** takes name, company, their role, profile link and your note.
- Applications and activity entries can be edited. They cannot be deleted in this version.

## Weekly report

Weeks run Monday through Sunday in the computer's local timezone. Use arrows for adjacent weeks, the dropdown for weeks containing data, or This week. The report calculates:

- applications by date applied;
- networking entries by logged date;
- interviews dated today or earlier within the selected week (a date-based “had” approximation; update dates if rescheduled);
- LeetCode sessions and topic counts;
- system design sessions;
- completed/scheduled gym tasks;
- completed/scheduled tasks overall, with seven daily progress bars.

Future tasks imported for the current week are included in the scheduled denominator. An empty week shows zeros. Task history and completion come from the same SQLite tables as Today. Returning to the report or pressing Refresh report recalculates it; there is no separate report entry form.
