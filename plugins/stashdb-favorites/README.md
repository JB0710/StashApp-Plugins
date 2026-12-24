# StashDB Favorites

**Version 1.0.0** · plugin ID `stashdb-favorites`

Syncs the performers you favourite (heart) in Stash to your StashDB account's favourites.

## Features

- Right away when you click the heart (hook), plus a full **Sync favorites with StashDB** task.
- Optional: also un-favourite on StashDB, and pull StashDB favourites into Stash.
- Only performers linked to StashDB (with a StashDB ID) can be synced.

## Requirements

- StashDB configured under Settings > Metadata Providers with your API key.
- Python 3 on the Stash server (standard library only).

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **StashDB Favorites** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/stashdb-favorites` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/stashdb-favorites` or `/config/plugins/stashdb-favorites` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Run **Report** to see what differs, then **Sync favorites with StashDB**. After that, just use the heart.

### Tasks

Settings > Tasks > Plugin Tasks > StashDB Favorites:

| Task | What it does |
|---|---|
| **Sync favorites with StashDB** | Every Stash favorite linked to StashDB is favorited on StashDB (+ the optional remove / pull settings) |
| **Report** | Logs how many favorites are on StashDB, in Stash, and which Stash favorites aren't on StashDB yet |

### Hooks (automatic)

| Hook | When |
|---|---|
| **StashDB Favorites - heart clicked** | Favorites / un-favorites the performer on StashDB when its heart changes in Stash (Performer.Update.Post) |

### Settings

Settings > Plugins > StashDB Favorites:

| Setting | Description |
|---|---|
| **Dry run** | Log what would change without changing StashDB or Stash |
| **Also remove on StashDB** | On = performers you un-favorite in Stash are un-favorited on StashDB too (only performers in your Stash; other StashDB favorites stay). Off (default) = only adds. |
| **Also pull from StashDB** | On = performers favorited on StashDB get the heart in Stash too (full sync only). Takes precedence over 'Also remove on StashDB' in the full sync. |

### Running it on a schedule

Stash has no built-in scheduler for plugin tasks, so use cron with [`scripts/stash-run-task.sh`](../../scripts/stash-run-task.sh) (needs `STASH_URL` and, if Stash has a login, `STASH_API_KEY`):

```cron
# daily catch-up
53 3 * * * bash /path/to/stash-run-task.sh stashdb-favorites "Sync favorites with StashDB" >> /path/to/stashdb-favorites-cron.log 2>&1
```

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
