# Library Cleaner

**Version 1.0.0** · plugin ID `library-cleaner`

Removes what Stash doesn't need from its library folders: artwork / NFO sidecar files, OS junk, partial downloads and empty folders.

![Tasks](../../docs/screenshots/library-cleaner-1.png)
*Tasks*

## Features

- Artwork / NFO: `*.nfo`, `-poster`, `-background`, `-fanart`, `-thumb`, `-Performer-<Name>-image`, `poster.jpg`, `folder.jpg` ... Optionally only *orphans* (whose video is gone).
- OS junk / partial files: Thumbs.db, desktop.ini, .DS_Store, `._*`, `*.part`, `*.!qB`, `*.crdownload` ...
- Empty folders (never a library root).
- **Never touched:** videos, gallery archives, files Stash has as images or galleries, ordinary images in libraries where Stash imports images, excluded paths, anything changed in the last 24 hours, NAS system folders.
- Nothing is deleted straight away: files move to `<library>/.stash-trash/<date>/` (same disk, instant) and are deleted for good after 14 days. **Restore last cleanup** puts the newest run back. `/.stash-trash/` is added to Stash's scan excludes.

## Requirements

- Python 3 on the Stash server (standard library only).
- Stash needs write access to its library folders.

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Library Cleaner** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/library-cleaner` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/library-cleaner` or `/config/plugins/library-cleaner` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Run **Preview cleanup** first - it changes nothing and writes the full list to the plugin's `logs/` folder.
2. Then **Clean up library** (by hand or weekly from cron).

### Tasks

Settings > Tasks > Plugin Tasks > Library Cleaner:

| Task | What it does |
|---|---|
| **Preview cleanup** | Lists what would be removed (Stash log + report in the plugin's logs folder) - changes nothing |
| **Clean up library** | Moves artwork/NFO, junk and partial files to .stash-trash, removes empty folders, empties trash older than the set days (the weekly job runs this) |
| **Empty old trash** | Deletes cleanup runs older than 'Days to keep the trash' for good |
| **Restore last cleanup** | Moves the files of the newest cleanup back to where they were |

### Settings

Settings > Plugins > Library Cleaner:

| Setting | Description |
|---|---|
| **Days to keep the trash** | Removed files stay in &lt;library&gt;/.stash-trash for this many days, then they're deleted for good. Default 14. |
| **Keep artwork / NFO next to existing videos** | On = only artwork/NFO whose video is gone (orphans) is removed - turn on if Jellyfin/Kodi/Plex reads this library. Off (default) = all artwork/NFO goes; Stash doesn't use it. |
| **Don't remove artwork / NFO** | On = posters, backgrounds, performer images and .nfo files are left alone. |
| **Don't remove OS junk / partial files** | On = Thumbs.db, desktop.ini, .DS_Store, ._ files, *.part, *.!qB ... are left alone. |
| **Don't remove empty folders** | On = empty folders are left alone. |
| **Skip paths** | Comma-separated text; any folder whose path contains one of these is left alone (e.g. /data/media/whisparr/performers). |

### Running it on a schedule

Stash has no built-in scheduler for plugin tasks, so use cron with [`scripts/stash-run-task.sh`](../../scripts/stash-run-task.sh) (needs `STASH_URL` and, if Stash has a login, `STASH_API_KEY`):

```cron
# weekly, Sunday 08:43
43 8 * * 0 bash /path/to/stash-run-task.sh library-cleaner "Clean up library" >> /path/to/library-cleaner-cron.log 2>&1
```

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
