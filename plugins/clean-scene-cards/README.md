# Clean Scene Cards

**Version 1.4.1** · plugin ID `clean-scene-cards`

Tidier scene cards: only the picture, title, release date, studio logo, and quality / duration at the bottom.

![Settings](../../docs/screenshots/clean-scene-cards-1.png)
*Settings*

![Scene cards (pictures and titles blurred)](../../docs/screenshots/tag-images-1.jpg)
*Scene cards (pictures and titles blurred)*

## Features

- Hides the file path, description and the icon row (tags, performers, markers, galleries, groups, O count, organized).
- Moves the studio logo under the date (falls back to the parent studio's logo) and quality / duration to a row at the bottom.
- Every part can be brought back in the settings.

## Requirements

- Nothing - CSS and JavaScript only.

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Clean Scene Cards** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/clean-scene-cards` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/clean-scene-cards` or `/config/plugins/clean-scene-cards` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Enable the plugin and reload the page. Adjust in Settings > Plugins > Clean Scene Cards.

### Settings

Settings > Plugins > Clean Scene Cards:

| Setting | Description |
|---|---|
| **Show file path** | On = the file path stays on scene cards |
| **Show description** | On = the description (details) stays on scene cards |
| **Show icon row** | On = the row with tag / performer / marker / gallery counts stays on scene cards |
| **Also hide picture overlays** | On = also hides the studio logo, the resolution / duration / size labels and the rating banner on the picture |
| **No studio logo under the date** | On = don't add the studio logo under the release date (v1.1.0 adds it by default) |
| **Don't use the parent studio's logo** | Off (default) = a studio without its own logo shows its parent studio's / network's logo under the date. On = show its name instead. |
| **Keep studio logo on the picture** | On = the studio logo also stays in the corner of the picture (by default it moves under the date) |
| **No quality / duration row** | On = don't add the quality (bottom left) and duration (bottom right) row at the bottom of the card |
| **Keep quality / duration on the picture** | On = resolution, duration and file size also stay on the picture (by default they move to the bottom row) |

## Logs

Messages go to the Stash log (Settings > Logs).

## License

MIT - see [LICENSE](../../LICENSE).
