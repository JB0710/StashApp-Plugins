# Similar Performers

**Version 1.1.0** · plugin ID `similar-performers`

Shows BabeWiki's **Similar Performers** in a panel on the right of every performer page.

![The panel on a performer page (pictures and names blurred)](../../docs/screenshots/similar-performers-1.jpg)
*The panel on a performer page (pictures and names blurred)*

## Features

- Reads `https://babewiki.com/performer/<name>` (then each alias) on the Stash server and lists the similar performers (up to 18) with picture and country.
- Performers already in your library get a green frame and their scene count (♥ = favourite) and open in Stash; the others are marked **BW** and open on BabeWiki in a new tab.
- The panel is as tall as the performer header (down to the Scenes / Galleries tabs), 3 pictures per row, no scroll bar; a picture that can't be shown is replaced by BabeWiki's, otherwise that performer is hidden.
- **only in Stash** checkbox hides the ones you don't have; ↻ reads BabeWiki again.
- Answers are cached for 7 days (not found: 1 day). Narrow windows show the panel under the details.

## Requirements

- Python 3 on the Stash server (standard library only) and internet access to babewiki.com.
- BabeWiki mostly covers OnlyFans models: performers without a BabeWiki page show *Not on BabeWiki*.

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Similar Performers** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/similar-performers` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/similar-performers` or `/config/plugins/similar-performers` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Open any performer page - the panel loads by itself.

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
