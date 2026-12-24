# Big Girls

**Version 1.0.0** · plugin ID `big-girls`

Tags the performers of chosen studios with a tag (default **Big Girls**, studios Plumper Pass, Pure BBW, Jeff's Models). Change the studios and tag to use it for anything else.

![Tasks](../../docs/screenshots/big-girls-1.png)
*Tasks*

## Features

- Studios matched by name or alias, ignoring case, spaces and punctuation; sub-studios count too.
- Female performers only by default (their male co-stars are left alone).
- **Report** shows what would change; **Dry run** setting logs only.

## Requirements

- Python 3 on the Stash server (standard library only).

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Big Girls** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/big-girls` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/big-girls` or `/config/plugins/big-girls` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Set *Studios*, *Tag* and *Genders* in Settings > Plugins > Big Girls.
2. Run **Tag performers**.

### Tasks

Settings > Tasks > Plugin Tasks > Big Girls:

| Task | What it does |
|---|---|
| **Tag performers** | Adds the tag to every matching performer of the studios that doesn't have it yet (the 6-hour job runs this) |
| **Report** | Logs the studios found, how many performers match and how many already carry the tag - changes nothing |

### Settings

Settings > Plugins > Big Girls:

| Setting | Description |
|---|---|
| **Studios** | Comma-separated studio names (or aliases; case, spaces and punctuation don't matter, so Plumperpass = Plumper Pass). Sub-studios count too. Default: Plumper Pass, Pure BBW, Jeff's Models |
| **Tag** | Tag added to the performers (created if missing). Default: Big Girls |
| **Genders** | Comma-separated performer genders to tag. Default: FEMALE. Others: TRANSGENDER_FEMALE, MALE, TRANSGENDER_MALE, INTERSEX, NON_BINARY |
| **Include performers without a gender** | Off (default) = performers whose gender isn't set are skipped (they can be male co-stars). |
| **Dry run** | Log what would be tagged without changing anything |

### Running it on a schedule

Stash has no built-in scheduler for plugin tasks, so use cron with [`scripts/stash-run-task.sh`](../../scripts/stash-run-task.sh) (needs `STASH_URL` and, if Stash has a login, `STASH_API_KEY`):

```cron
# every 6 hours
17 */6 * * * bash /path/to/stash-run-task.sh big-girls "Tag performers" >> /path/to/big-girls-cron.log 2>&1
```

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
