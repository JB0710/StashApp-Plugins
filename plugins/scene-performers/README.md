# Scene Performers

**Version 1.2.0** · plugin ID `scene-performers`

Finds scenes without performers and adds the performers StashDB lists for them (fingerprint lookup, like the Scene Tagger).

![Tasks](../../docs/screenshots/scene-performers-1.png)
*Tasks*

## Features

- One StashDB match = performers added; missing performers are created with their StashDB link.
- Several matches with different performers = tag **Review Scene Performers** for you to check.
- Female performers only by default (setting *Genders to add*). Optional: link the scene to StashDB too.

## Requirements

- StashDB configured under Settings > Metadata Providers (with API key).
- Python 3 on the Stash server (standard library only).

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Scene Performers** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/scene-performers` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/scene-performers` or `/config/plugins/scene-performers` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Run **Add performers to scenes without performers**.
2. Check scenes tagged *Review Scene Performers*; **Re-check** removes the tag when fixed.

### Tasks

Settings > Tasks > Plugin Tasks > Scene Performers:

| Task | What it does |
|---|---|
| **Add performers to scenes without performers** | Scenes with no performers that weren't checked in the last 'Re-check after' days (the 12-hour job runs this) |
| **Check all scenes without performers** | Same, but ignores the history (re-checks every scene without performers) |
| **Re-check scenes tagged Review Scene Performers** | Removes the review tag from tagged scenes that have performers, then looks the rest up on StashDB again (adds performers + removes the tag when the matches now agree) |
| **Remove review tag from fixed scenes** | Removes 'Review Scene Performers' from scenes that have performers now (also done after every run) |
| **Report** | Logs a summary and writes the review / no-performer list to the plugin's logs folder (CSV) |
| **Forget history** | Clears the checked list |

### Settings

Settings > Plugins > Scene Performers:

| Setting | Description |
|---|---|
| **Dry run** | Log what would change without saving anything |
| **Don't create performers** | Off = performers StashDB lists that aren't in Stash yet are created (with their StashDB link and image). On = only performers already in Stash are added. |
| **Also link the scene to StashDB** | On = with a single match, the scene also gets its StashDB scene ID (helps Whisparr Sync and later tagging) |
| **Re-check after (days)** | Scenes without a match are tried again after this many days. Default 7. |
| **Scenes per run** | Maximum scenes checked per run (newest first). Default 500. |
| **Review tag** | Tag for scenes with several different StashDB matches. Default: Review Scene Performers |
| **Genders to add** | Comma list of genders to add/create. Default FEMALE. Others: MALE, TRANSGENDER_FEMALE, TRANSGENDER_MALE, INTERSEX, NON_BINARY. Performers with no gender on StashDB or in Stash are not added. |

### Running it on a schedule

Stash has no built-in scheduler for plugin tasks, so use cron with [`scripts/stash-run-task.sh`](../../scripts/stash-run-task.sh) (needs `STASH_URL` and, if Stash has a login, `STASH_API_KEY`):

```cron
# every 12 hours
23 */12 * * * bash /path/to/stash-run-task.sh scene-performers "Add performers to scenes without performers" >> /path/to/scene-performers-cron.log 2>&1
```

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
