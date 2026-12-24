# Tag Images

**Version 1.0.0** · plugin ID `tag-images`

Gives your tags a picture from your own library - nothing is downloaded from websites.

![A tag page with the New image from library button (pictures blurred)](../../docs/screenshots/tag-images-1.jpg)
*A tag page with the New image from library button (pictures blurred)*

## Features

- Uses an animated marker preview for the tag when there is one, otherwise a marker screenshot, otherwise the cover of your best-rated scene with that tag.
- Finds *placeholder* images shared by many tags (a site's banner) and replaces them.
- **New image from library** button on tag pages cycles through the choices.

## Requirements

- Python 3 on the Stash server (standard library only).

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Tag Images** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/tag-images` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/tag-images` or `/config/plugins/tag-images` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Run **Add images to tags without one** (Settings > Tasks > Plugin Tasks > Tag Images).
2. On a tag page, click **New image from library** until you like it.

### Tasks

Settings > Tasks > Plugin Tasks > Tag Images:

| Task | What it does |
|---|---|
| **Add images to tags without one** | Every tag that has scenes or markers but no picture yet |
| **Replace placeholder images** | Tags whose picture is the same image as on many other tags (e.g. a site's "Hot Content" banner) |
| **Replace all tag images** | Gives every tag (except the skip list) a new picture from the library |
| **Report** | Counts of tags with animated previews, marker screenshots and scene covers |

### Settings

Settings > Plugins > Tag Images:

| Setting | Description |
|---|---|
| **Dry run** | Log what each tag would get without changing anything. |
| **Static images only** | Off = animated marker previews where available (needs Generate &gt; Marker previews). On = still pictures only. |
| **Don't use markers** | Only scene covers. |
| **Max image size (MB)** | Bigger animated previews are skipped (the still is used). Default 4. |
| **Placeholder = image shared by this many tags** | Used by "Replace placeholder images". Default 5. |
| **Tags to skip** | Comma-separated. Default: Whisparr Exclude, Babepedia Scrape, Babepedia Not Found, Babepedia skip, Monitor, Delete, Block |

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
