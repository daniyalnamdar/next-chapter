# Daily reading and News

## Daily reading

- **Motivational quote:** fetched from [ZenQuotes quote-of-the-day API](https://zenquotes.io/api/today), with the author's supplied attribution and the required ZenQuotes source link. The provider's daily selection changes on its own server timezone; it can differ from your local midnight. [Provider documentation](https://docs.zenquotes.io/zenquotes-documentation/).
- **Persian verse, off until you switch it on:** **A Persian verse on Home** in Settings → You adds the card **Verse for today** beside the quote. The verse comes from [Ganjoor](https://ganjoor.net/)'s public random-poem API, `https://api.ganjoor.net/api/ganjoor/poem/random?poetId=…`. The app takes Hafez, Rumi and Saadi in turn by the local date, shows the opening couplet and links to the whole poem on Ganjoor. It fetches once per local day, and at once when you first switch it on during a day, and keeps the verse in `data/reading-cache.json`; **Refresh reading** fetches again and may bring another poem. If that fails, the last saved verse stays; without one, a couplet of `content/poems.json` is shown (eight classical couplets with their source links). While the choice is off, the app sends nothing to Ganjoor.
- The app fetches the quote once per local day and caches it in `data/reading-cache.json`, so the selection stays stable all day. **Refresh reading** explicitly fetches again. A quote from ZenQuotes shows its credit and whether it was fetched today or is a saved one. A quote from `content/quotes.json` shows its author only. The verse card says where its verse came from. Open tabs check for a new date every minute and when you return to them, and on a new day fetch the reading again without a reload or a press.
- If the provider fails, the last successful online content remains. On a first run without internet, `content/quotes.json` provides 40 original snippets credited to Next Chapter. Add objects with `text`, `author`, and optional `work`/`source`. The starter array is used only as an offline fallback.

## News

Three tabs:

- **Top stories:** the stories with the most points on the Hacker News front page, from the public [Hacker News Search API powered by Algolia](https://hn.algolia.com/api).
- **Your stack:** the three newest posts of the last 30 days from each RSS or Atom feed chosen for you, 18 at most.
- **Watch:** the two newest videos of the last 30 days from each YouTube channel chosen for you, 18 at most, read from YouTube's public channel feeds.

No API key or sign-up is needed, and no personal tracker data is sent to a provider.

Your stored role and technologies ([role.md](role.md)) choose the feeds and channels, in this order:

1. sources for one of your technologies, in the order of your list, ignoring upper and lower case;
2. sources for your role;
3. general sources, which suit every developer;
4. for feeds, AI news: feeds with the topic “AI”, once you chose a role.

The first 8 feeds and the first 11 channels are used. Of the 8 feed places, 2 are kept for general feeds and, once you chose a role, 2 for AI feeds that are not chosen for you already, in the order of the file. An AI feed without `roles` and `technologies` is a general feed too, and takes one place, not two. General feeds also fill every place that is still free. A post that two feeds list is shown once. Without a role you get the sources for your technologies and the general ones. A role with no sources of its own gives those and the AI feeds. After a change of role or technologies, the next visit fetches again and drops what the old choice brought. Top stories are the same for everyone.

All sources are in `content/news-sources.json`. The file is read on every refresh, so an edit shows after **Refresh**:

- `top.count` is the number of top stories.
- A feed needs `name`, `topic` (its label and filter) and an `https` `url`.
- A channel needs `name`, `id` (the 24 characters that start with `UC`) and `group` (its filter). `quick` is optional: `true` marks the channel's videos as quick watches.
- `roles` and `technologies` say whom a feed or a channel is for. Both are optional lists of text, and a source with neither is general. `roles` holds role ids from `content/roles.json`: use it for a source that suits everyone in that role. `technologies` holds names, with the other spellings people use, such as `"Go"` and `"Golang"`.

To add an AI feed, give it the `topic` `AI`, exactly so, and in `technologies` the AI technologies it fits (`content/ai-technologies.json`), so that people who picked one get it among their own. Its place in the file is its turn for the 2 AI places.

To add a source, add a row. Its address must answer without a redirect. Give one technology at most two feeds, so that it cannot fill the page, then run the tests.

An entry with a missing or wrong field is skipped. A file that cannot be read gives empty tabs and a warning in the log.

Results live in `data/news-cache.json`. The app's page asks for News when it loads, also if you never open News. The first load of a day (in the computer's own time zone) fetches everything, also when an open page reaches a new day without a reload, and later loads use the file. **Refresh** fetches again. When a feed or a channel does not answer, its saved items stay while the others update, and the tab says how many did not answer. When nothing in a tab answers, the tab keeps its saved items and says so. Saved posts and videos older than 30 days are dropped. Requests use verified HTTPS with the certifi CA bundle next to the system trust, and an eight-second timeout per source. A feed that declares a DOCTYPE is refused.

Video thumbnails come from `i.ytimg.com`, and only when you open the Watch tab. Nothing else on the page loads from another site.

**Save to Prep** keeps a link as a note in the Prep notebook. It does not count as practice for the streak.
