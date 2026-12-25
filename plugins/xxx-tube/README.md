# XXX Tube

**Version 2.15.2** · plugin ID `xxx-tube`

A YouTube-style browsing tab for your Stash scenes, plus an optional purple theme for the whole Stash UI.

![The XTUBE page (pictures blurred)](../../docs/screenshots/xxx-tube-1.jpg)
*The XTUBE page (pictures blurred)*

![Suggest groups on the Tags page](../../docs/screenshots/xxx-tube-2.jpg)
*Suggest groups on the Tags page*

## Features

- **XTUBE** button in the navbar opens a video site-style page: sidebar with search, Home / VR / Movies / Performers / Studios, sort shortcuts (Recently added, Most viewed, Top rated, Random) and your featured Performers, Studios and Categories.
- Video grid with hover previews, quality / duration badges, performer and studio lines, endless scrolling. **Back** returns you to the same scroll position.
- **Shorts**: TikTok-style - random scenes of 15 minutes or less (setting *Shorts - max minutes*), one per screen. Swipe up / down, mouse wheel, arrow keys or the side buttons move one scene; it plays looping (starts muted - tap the speaker for sound), tap = pause. VR scenes are left out.
- Featured items come from a custom field (default `Sidebar` = true). `SidebarAlias` sets the display name; items with the same alias are merged into one entry (e.g. several tags into one *Category*).
- **Categories / Performers / Studios** buttons on the Tags, Performers and Studios pages to pick featured items.
- **Categories** picker (Tags page): lists every scene tag, including Stash-only tags that aren't on StashDB (marked *local*; tick *StashDB only* to hide them). Check a tag to make it a category; give several the same alias to group them.
- **Suggest groups** (Tags page): suggests groups of similar tags - by shared words (Blowjob, Blowjob - POV ...) and by StashDB tag categories (Hair Color, Clothing ...). Untick, rename, **Save group**. Nothing changes until you save.
- Theme (on by default, setting *Keep Stash's own look* turns it off): purple gradient buttons, glowing pink favourite heart, *Breasts* label instead of *Fake Tits*, a green **Active** / orange **Not Active** badge next to Career Length, long performer *Details* shortened to 10 lines with **Show more**.

## Requirements

- A recent Stash build with custom fields on performers, studios and tags (tested on the develop build, database schema 86).
- Python 3 on the Stash server for *Suggest groups* (standard library only). StashDB configured under Settings > Metadata Providers for the StashDB category groups (optional).

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **XXX Tube** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/xxx-tube` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/xxx-tube` or `/config/plugins/xxx-tube` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Click **XTUBE** in the navbar.
2. On the Tags page click **Suggest groups** (or **Categories**) to choose what appears in the sidebar.
3. Optional: create saved performer filters whose name starts with the *Performer category saved-filter prefix* to get performer categories.

### Settings

Settings > Plugins > XXX Tube:

| Setting | Description |
|---|---|
| **Videos per load** | How many scenes are loaded at a time (more load when you scroll down). Default 40. |
| **Category = exact tag only** | Off (default) = a category also shows scenes with its sub-tags. On = only scenes with that exact tag. |
| **Sidebar custom field name** | Tag custom field that puts a tag in Categories. Default: Sidebar (value True / true / yes / 1). |
| **Hide the navbar button** | On = no XXX Tube button in the top bar (the page is still at /plugins/xxx-tube). |
| **Show empty / blocked sidebar items** | Off (default) = the sidebar hides performers / studios / categories without scenes, and tags blocked in Whisparr (tag exclusions, via the Whisparr Sync plugin). On = show every tag marked Sidebar. |
| **All genders in performer lists** | Off (default) = 'All performers' and the performer picker show female performers (picker: tick 'show male / other'). On = everyone. |
| **Performer category saved-filter prefix** | Saved performer filters named &lt;prefix&gt;&lt;Name&gt; become Performer categories ("sidebar-Americans" -&gt; Americans; - and _ become spaces). Default: sidebar- |
| **VR folders** | Comma-separated Stash paths whose scenes count as VR (VR tab, left out of Home and the feeds). Default: /data/media/vr,/data2/media/whisparr/vr |
| **VR tag** | Scenes with this tag (or its sub-tags) also count as VR. Default: Virtual Reality. Put a single space to use only the folders. |
| **VR only in the VR tab** | Off (default) = VR scenes are left out of Home, the feeds and categories, but still show in search and on performer / studio / favorite pages. On = VR scenes only in the VR tab. |
| **Movies tag** | Scenes with this tag (or its sub-tags) are listed under Movies. Default: Movie (name or alias, upper/lower case doesn't matter) |
| **Shorts - max minutes** | The Shorts page plays random scenes up to this long. Default 15. |
| **Suggest groups - min scenes** | The 'Suggest groups' dialog (Tags page) only looks at tags used in at least this many scenes. Default 10. |
| **Keep Stash's own look** | Off (default) = all of Stash uses the XXX Tube colours (dark, red/orange accent, rounded cards). On = only the tube page has them. |

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
