# StashApp Plugins

Plugins for [Stash](https://github.com/stashapp/stash).

## Add this source to Stash

1. **Settings > Plugins > Available Plugins > Add Source**
2. Source URL: `https://jb0710.github.io/StashApp-Plugins/main/index.yml` - name: anything (e.g. *JB0710*)
3. Pick the plugins you want and click **Install**, then reload the page (Ctrl+F5).

Updates show up in the same place when a plugin changes.

## Plugins

| Plugin | Version | What it does |
|---|---|---|
| [Babepedia Updater](plugins/babepedia-updater/README.md) | 1.2.0 | Updates the performers in your library from Babepedia using the Babepedia community scraper you already have installed. |
| [Big Girls](plugins/big-girls/README.md) | 1.0.0 | Tags the performers of chosen studios with a tag (default **Big Girls**, studios Plumper Pass, Pure BBW, Jeff's Models). |
| [Clean Scene Cards](plugins/clean-scene-cards/README.md) | 1.4.1 | Tidier scene cards: only the picture, title, release date, studio logo, and quality / duration at the bottom. |
| [Cup Size & Stats from Babesbio](plugins/cup-size-babesbio/README.md) | 1.1.0 | Reads performers' stats from babesbio.com and adds a cup-size tag, fills empty Stash fields and saves every stat as a custom field. |
| [Library Cleaner](plugins/library-cleaner/README.md) | 1.0.0 | Removes what Stash doesn't need from its library folders: artwork / NFO sidecar files, OS junk, partial downloads and empty folders. |
| [Performer Image Search](plugins/performerImageSearch/README.md) | 1.5.1-kljw.13 | Search many sites for performer images from the performer page and set one as the performer image with a click. |
| [Scene Performers](plugins/scene-performers/README.md) | 1.2.0 | Finds scenes without performers and adds the performers StashDB lists for them (fingerprint lookup, like the Scene Tagger). |
| [Scene Tags](plugins/scene-tags/README.md) | 1.0.1 | Adds tags to scenes that have none, from StashDB and ThePornDB. |
| [Similar Performers](plugins/similar-performers/README.md) | 1.1.0 | Shows BabeWiki's **Similar Performers** in a panel on the right of every performer page. |
| [StashDB Favorites](plugins/stashdb-favorites/README.md) | 1.0.0 | Syncs the performers you favourite (heart) in Stash to your StashDB account's favourites. |
| [Tag Images](plugins/tag-images/README.md) | 1.0.0 | Gives your tags a picture from your own library - nothing is downloaded from websites. |
| [VR Check](plugins/vr-check/README.md) | 1.0.0 | Checks that scenes tagged *Virtual Reality* really are VR videos, and finds VR files that are missing the tag. |
| [Whisparr Sync](plugins/whisparr-sync/README.md) | 1.12.0 | Connects Stash with [Whisparr](https://github.com/Whisparr/Whisparr) v3: what you delete or block in Stash stays out of Whisparr, and Whisparr's monitored performers show up in Stash. |
| [XXX Tube](plugins/xxx-tube/README.md) | 2.15.2 | A YouTube-style browsing tab for your Stash scenes, plus an optional purple theme for the whole Stash UI. |

Every plugin's README has its features, requirements, install steps, tasks and settings.

## Running tasks on a schedule

[`scripts/stash-run-task.sh`](scripts/stash-run-task.sh) starts a plugin task through Stash's API, for cron:

```bash
STASH_URL=http://localhost:9999 STASH_API_KEY=xxxx bash scripts/stash-run-task.sh big-girls "Tag performers"
```

## Requirements

- Plugins with a Python backend need Python 3 on the Stash server - standard library only, nothing to `pip install`.
- Some talk to StashDB / ThePornDB (configure them under Settings > Metadata Providers) or other websites; see each README.

## How the source is built

`build_site.py` (run by `.github/workflows/deploy.yml` on every push to `main`) zips each `plugins/<id>` folder and writes `index.yml`, published with GitHub Pages under `/main/`.

## License

MIT - see [LICENSE](LICENSE). `plugins/performerImageSearch` is a fork of [carrotwaxr/stash-plugins](https://github.com/carrotwaxr/stash-plugins) (MIT).
