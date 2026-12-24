# VR Check

**Version 1.0.0** · plugin ID `vr-check`

Checks that scenes tagged *Virtual Reality* really are VR videos, and finds VR files that are missing the tag.

![Tasks](../../docs/screenshots/vr-check-1.png)
*Tasks*

## Features

- Looks at the frame shape (2:1, 1:1, side-by-side), spherical metadata (ffprobe), VR words in the file name and VR folders.
- Clearly flat files lose the tag; unclear ones get **Review VR**.
- Every decision goes to a CSV in the plugin's `logs/` folder. *Dry run* = log + CSV only.

## Requirements

- Python 3 on the Stash server (standard library only); ffprobe (bundled with Stash) for metadata.

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **VR Check** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/vr-check` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/vr-check` or `/config/plugins/vr-check` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Run **Check Virtual Reality scenes** with *Dry run* on, look at the CSV, then run it again with *Dry run* off.
2. **Report untagged VR scenes** lists VR files without the tag (and tags them with *Tag untagged VR scenes*).

### Tasks

Settings > Tasks > Plugin Tasks > VR Check:

| Task | What it does |
|---|---|
| **Check Virtual Reality scenes** | Every scene with the VR tag - flat files lose the tag, unclear ones get the review tag (Dry run = log + CSV only) |
| **Report untagged VR scenes** | Scenes WITHOUT the VR tag whose file is clearly VR (2:1, 1:1, side-by-side) - log + CSV; adds the tag when 'Tag untagged VR scenes' is on |

### Settings

Settings > Plugins > VR Check:

| Setting | Description |
|---|---|
| **Dry run** | Log and write the CSV without changing any scene |
| **VR tags** | Comma list of tags that mean VR. Default: Virtual Reality |
| **Review tag** | Tag for scenes with mixed signals (e.g. a 16:9 file named _180_LR). Default: Review VR. Removed again when a later check finds the file clearly VR. |
| **VR folders** | Comma list of Stash paths whose files count as a VR hint. Default: /data/media/vr,/data2/media/whisparr/vr |
| **Don't read file metadata** | Off (default) = before removing the tag, ffprobe checks the file for spherical / 3D metadata. On = judge by frame size and name only (faster). |
| **Tag untagged VR scenes** | On = 'Report untagged VR scenes' also adds the VR tag (first one in 'VR tags') to the clearly VR files it finds |

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
