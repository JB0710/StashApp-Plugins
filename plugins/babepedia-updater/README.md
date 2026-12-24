# Babepedia Updater

**Version 1.2.0** · plugin ID `babepedia-updater`

Updates the performers in your library from Babepedia using the Babepedia community scraper you already have installed.

## Features

- Finds each performer by their Babepedia link, by the link built from their name, or by a name search - and only accepts an exact name / alias match (and birthdate, if known).
- Fills empty fields only, unless *Overwrite* is on; can add Babepedia tags and images.
- Tag a performer with the trigger tag (*Babepedia Scrape*) to scrape them right away (hook). Not-found performers get a tag.
- Remembers who it checked; pauses after a Cloudflare block; writes not-found / mismatch CSVs.

## Requirements

- The Babepedia community scraper.
- Python 3 on the Stash server (standard library only).

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Babepedia Updater** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/babepedia-updater` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/babepedia-updater` or `/config/plugins/babepedia-updater` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Install the **Babepedia** scraper (Settings > Metadata Providers > Available Scrapers > Community).
2. Run **Update new performers**, then **Update all performers** from time to time.

### Tasks

Settings > Tasks > Plugin Tasks > Babepedia Updater:

| Task | What it does |
|---|---|
| **Scrape performers tagged "Babepedia Scrape"** | Scrapes every performer that still has the trigger tag (e.g. tagged while the plugin was off) |
| **Update new performers** | Performers this plugin has never checked (run this after adding performers) |
| **Update all performers** | Every performer not checked in the last 'Re-check after' days |
| **Update performers without a Babepedia link** | Only performers that have no babepedia.com URL yet |
| **Retry not found / errors** | Tries the performers that were not found, mismatched or failed last time |
| **Report** | Logs a summary and writes not-found / mismatch lists to the plugin's logs folder (CSV) |
| **Clear pause** | Resume right away after a Cloudflare/Babepedia block (normally waits 'Pause after a block' hours) |
| **Forget history** | Clears the list of checked performers so the next run checks everyone again |

### Hooks (automatic)

| Hook | When |
|---|---|
| **Babepedia Scrape tag** | Adding the tag "Babepedia Scrape" to a performer scrapes Babepedia for them right away (in the background), then removes the tag (Performer.Create.Post, Performer.Update.Post) |

### Settings

Settings > Plugins > Babepedia Updater:

| Setting | Description |
|---|---|
| **Dry run** | Log what would change without saving anything. Turn on for the first run. |
| **Overwrite existing values** | Off = only fill empty fields (safe). On = replace existing values with Babepedia's. |
| **Don't set images** | Off = set Babepedia's image when the performer has no image (or always, with Overwrite). |
| **Add Babepedia tags** | Adds the scraped tags that already exist in Stash (never creates new tags). |
| **Exact link only (no name search)** | Only use the performer's Babepedia link or the link built from the name. Safer for common names. |
| **Also check male performers** | Off = men are skipped (Babepedia only lists women - saves time and avoids wrong matches). |
| **Re-check after (days)** | 'Update all performers' skips anyone checked within this many days. Default 30. |
| **Delay between performers (seconds)** | Be gentle with Babepedia / FlareSolverr. Default 3. |
| **Max performers per run** | 0 or empty = no limit. Useful to work through a big library in chunks. |
| **Only performers with tag** | Optional. Limit runs to performers with this tag. |
| **Skip performers with tag** | Performers with this tag are never touched. Default: Babepedia skip |
| **Trigger tag** | Adding this tag to a performer scrapes them now; the tag is removed afterwards. Default: Babepedia Scrape |
| **Not-found tag** | Tag put on performers the trigger couldn't match (not found / birthdate mismatch / error). Default: Babepedia Not Found |
| **Pause after a block (hours)** | When Babepedia/Cloudflare refuses requests (IP blocked, rate limit, challenge not solved) the plugin stops at once and pauses tasks and the tag trigger this long. Default 24. |

### Running it on a schedule

Stash has no built-in scheduler for plugin tasks, so use cron with [`scripts/stash-run-task.sh`](../../scripts/stash-run-task.sh) (needs `STASH_URL` and, if Stash has a login, `STASH_API_KEY`):

```cron
# daily
41 2 * * * bash /path/to/stash-run-task.sh babepedia-updater "Update new performers" >> /path/to/babepedia-updater-cron.log 2>&1
```

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
