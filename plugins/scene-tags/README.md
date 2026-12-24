# Scene Tags

**Version 1.0.1** · plugin ID `scene-tags`

Adds tags to scenes that have none, from StashDB and ThePornDB.

![Tasks](../../docs/screenshots/scene-tags-1.png)
*Tasks*

## Features

- Looks scenes up by StashDB / ThePornDB ID, otherwise by fingerprints (like the Scene Tagger).
- StashDB first, then ThePornDB for scenes StashDB had no tags for (*Always ask both sites* to merge both).
- A site with no tags for a scene adds a marker tag (*No-Tags-StashDB* / *No-Tags-ThePornDB*); **Re-check No-Tags scenes** asks again later.

## Requirements

- StashDB and / or ThePornDB configured under Settings > Metadata Providers (with API keys).
- Python 3 on the Stash server (standard library only).

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Scene Tags** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/scene-tags` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/scene-tags` or `/config/plugins/scene-tags` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Run **Add tags to scenes without tags** (a batch of *Scenes per run*).

### Tasks

Settings > Tasks > Plugin Tasks > Scene Tags:

| Task | What it does |
|---|---|
| **Add tags to scenes without tags** | Scenes with no tags (newest first, 'Scenes per run' at a time) - StashDB first, then ThePornDB for scenes StashDB had no tags for (the 6-hour job runs this) |
| **Re-check No-Tags scenes** | Asks StashDB / ThePornDB again for scenes tagged No-Tags-StashDB / No-Tags-ThePornDB; tags found -&gt; added and the marker removed (weekly from cron) |
| **Report** | Logs how many scenes have no tags and how many carry each marker tag |

### Settings

Settings > Plugins > Scene Tags:

| Setting | Description |
|---|---|
| **Dry run** | Log what would change without saving anything (no tags created, no scenes changed) |
| **Don't create tags** | Off = tags StashDB / ThePornDB list that aren't in Stash yet are created. On = only tags already in Stash (matched by name or alias) are added. |
| **Always ask both sites** | Off (default) = ThePornDB is only asked for scenes StashDB had no tags for. On = tags from both sites are added for every scene. |
| **Scenes per run** | Maximum scenes checked per run (newest first). Default 500. |
| **Pause between batches (seconds)** | Pause after each batch of 20 scenes per site, to go easy on the sites. Default 1. |
| **StashDB marker tag** | Tag for scenes StashDB has no tags for. Default: No-Tags-StashDB |
| **ThePornDB marker tag** | Tag for scenes ThePornDB has no tags for. Default: No-Tags-ThePornDB |

### Running it on a schedule

Stash has no built-in scheduler for plugin tasks, so use cron with [`scripts/stash-run-task.sh`](../../scripts/stash-run-task.sh) (needs `STASH_URL` and, if Stash has a login, `STASH_API_KEY`):

```cron
# every 6 hours
11 */6 * * * bash /path/to/stash-run-task.sh scene-tags "Add tags to scenes without tags" >> /path/to/scene-tags-cron.log 2>&1
```

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
