# Performer Image Search

**Version 1.5.1-kljw.13** · plugin ID `performerImageSearch`

Search many sites for performer images from the performer page and set one as the performer image with a click. **A fork of [carrotwaxr's Performer Image Search](https://github.com/carrotwaxr/stash-plugins)** (MIT) with extra sources and filters.

![Search results (pictures blurred)](../../docs/screenshots/performerImageSearch-1.jpg)
*Search results (pictures blurred)*

## Features

- Changes in this fork (`-kljw` versions): sources StashDB, ThePornDB, GlamFap, HotPornPhotos, PornPicturesHQ, Pics-X (BabeSource / Pics-X off by default because they block bots); JavDatabase removed.
- Gallery filters: minimum image size, portrait only, single person only (*allow other people* setting).
- Boobpedia: "If you like", filmography and logo images are skipped. Results whose full-size image can't be loaded are dropped.
- Quick links with site logos (PornPics, HDPornPics, Pics-X, HotPornPhotos, AuntMia) next to **Search Images**, placed under the Edit buttons.

## Requirements

- Python 3.9+ on the Stash server (no packages) and internet access.
- StashDB / ThePornDB sources use the stash-box endpoints and API keys from Settings > Metadata Providers.

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Performer Image Search** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/performerImageSearch` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/performerImageSearch` or `/config/plugins/performerImageSearch` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Open a performer and click **Search Images** - the search starts by itself. To search other words, edit the box and press Enter.
2. Click a picture to preview it; **Set as Performer Image** saves it.

### Settings

Settings > Plugins > Performer Image Search:

| Setting | Description |
|---|---|
| **Default Search Suffix** | Text added after the performer's name in the query box (e.g., "pornstar solo"). Only DuckDuckGo uses the query box. Default is "pornstar". |
| **Default Layout** | Default aspect ratio filter. All, Portrait (ratio below 0.9), Landscape (above 1.1) or Square (0.9 to 1.1). Default is "All" (the installer sets Portrait). With Portrait, the gallery sources also drop landscape photos before sending them. |
| **Enable Babepedia** | Female performers only. Curated photos. Enabled by default. |
| **Enable PornPics** | Mainstream performers. Has male performers. Enabled by default. |
| **Enable FreeOnes** | Large database with male and trans performers. Enabled by default. |
| **Enable EliteBabes** | Female performers only. High-quality photosets. Enabled by default. |
| **Enable Boobpedia** | Female performers only. Wiki-style database. Enabled by default. |
| **Enable StashDB** | StashDB performer images (uses the StashDB stash-box set up in Stash). The performer's StashDB link is used when it has one, otherwise an exact name / alias match. Enabled by default. |
| **Enable ThePornDB** | ThePornDB performer images (uses the ThePornDB stash-box set up in Stash). The performer's ThePornDB link is used when it has one, otherwise an exact name / alias match. Enabled by default. |
| **Enable HDPornPics** | hdpornpics.com galleries (PornPics sister site), 1280px photos. Enabled by default. |
| **Enable HotPornPhotos** | hotpornphotos.com galleries, full-size photos. Enabled by default. |
| **Enable PornPicturesHQ** | pornpictureshq.com - photos of its own galleries plus gallery covers (up to 1200px). Enabled by default. |
| **Enable GlamFap** | glamfap.com - the performer's galleries, 1280px photos (filtered by the gallery settings below). Enabled by default. |
| **Enable BabeSource** | babesource.com - the performer's galleries, full-size photos (filtered by the gallery settings below). Off by default - on 2026-12-23 the site refused requests from the Stash server (HTTP 410) although it loads in a browser, so it reports 'blocked'. |
| **Enable Pics-X** | pics-x.com - refused every visitor (HTTP 418) on 2026-12-23, so it only reports "blocked". Off by default. |
| **Gallery photos - minimum size (px)** | HD only: GlamFap, BabeSource and HotPornPhotos photos whose long side is smaller are left out. Default 1080; 0 = any size. |
| **Gallery photos - allow other people** | Off (default) = GlamFap, BabeSource and HotPornPhotos only use galleries of this performer alone (no other models, no sex / lesbian / couple / blowjob ... tags). On = all her galleries. |
| **Enable DuckDuckGo Images** | Web image search with SafeSearch off. It often gets rate-limited, so it is off by default. |

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - Copyright (c) carrotwaxr and contributors; see [LICENSE](LICENSE).
