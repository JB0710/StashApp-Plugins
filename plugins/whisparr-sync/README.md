# Whisparr Sync

**Version 1.12.0** · plugin ID `whisparr-sync`

Connects Stash with [Whisparr](https://github.com/Whisparr/Whisparr) v3: what you delete or block in Stash stays out of Whisparr, and Whisparr's monitored performers show up in Stash.

![MONITORED banners on performer cards (pictures and names blurred)](../../docs/screenshots/whisparr-sync-1.jpg)
*MONITORED banners on performer cards (pictures and names blurred)*

![Exclude in Whisparr on a tag page](../../docs/screenshots/tag-images-1.jpg)
*Exclude in Whisparr on a tag page*

## Features

- Deleting a scene in Stash unmonitors it in Whisparr and adds a list exclusion, so it is never downloaded again. A **Delete & Block** action does both in one step; scenes tagged *Delete* can be processed in bulk.
- Studios tagged **Block** are added to Whisparr's studio exclusions (and removed again when untagged).
- Performers / studios tagged **Monitor** are monitored in Whisparr; Whisparr-monitored performers get a green **MONITORED** banner on their cards and page and can be imported into Stash.
- Tag exclusions: tags under the *Whisparr Exclude* parent are pushed to Whisparr's tag exclusions; tag pages get an **Exclude in Whisparr** button.

## Requirements

- Whisparr v3 reachable from the Stash server, with its API key.
- StashDB IDs on scenes / performers / studios (Whisparr uses StashDB IDs).

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Whisparr Sync** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/whisparr-sync` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/whisparr-sync` or `/config/plugins/whisparr-sync` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Set **Whisparr URL** and **Whisparr API key** in Settings > Plugins > Whisparr Sync and run **Check Whisparr connection**.
2. Run **Build scene map** once; the hooks keep it current.
3. Use the tags *Block*, *Monitor* and *Delete* (names configurable) on studios, performers and scenes.

### Tasks

Settings > Tasks > Plugin Tasks > Whisparr Sync:

| Task | What it does |
|---|---|
| **Build scene map** | Records StashDB ID + file path for every scene (run once after installing; hooks keep it current) |
| **Sync blocked studios** | Excludes every studio tagged Block in Whisparr, and removes exclusions this plugin made for studios no longer tagged |
| **Import Whisparr-monitored performers** | Creates Stash performers for everyone monitored in Whisparr (linked to StashDB), links a same-name Stash performer that has no StashDB link (if exactly one and birthdate/gender agree) and fills empty fields. Never overwrites. Dry run setting applies. |
| **Tag Whisparr-monitored performers** | Adds the Monitor tag (or 'Tag for monitored performers') to every performer monitored in Whisparr, and the Monitor tag to every studio monitored in Whisparr (also done automatically with every banner refresh). With the Monitor tag nothing is removed. |
| **Monitor tagged performers in Whisparr** | Monitors every performer AND studio that has the Monitor tag (for ones tagged before the plugin was installed). Dry run setting applies. |
| **Delete & block scenes tagged Delete** | Blocks in Whisparr and deletes (with the file) every scene that has the Delete tag. Dry run setting applies. |
| **Read Whisparr tag exclusions** | Reads the tags Whisparr excludes and puts the matching Stash tags under "Whisparr Exclude" (logs exclusions with no Stash tag) |
| **Push tag exclusions to Whisparr** | Adds every tag under "Whisparr Exclude" to Whisparr's tag exclusions (looks up StashDB IDs for tags without one) |
| **Check Whisparr connection** | Tests the Whisparr URL and API key and logs the result |

### Hooks (automatic)

| Hook | When |
|---|---|
| **Whisparr - scene deleted** | Unmonitor in Whisparr + add list exclusion (Scene.Destroy.Post) |
| **Whisparr - scene saved (map + Delete tag)** | Remembers each scene's StashDB ID and file path (needed after a delete); when the Delete tag is added, blocks the scene in Whisparr and deletes it with its file (Scene.Create.Post, Scene.Update.Post) |
| **Whisparr - performer tagged Monitor** | Runs automatically when the Monitor tag is added to a performer (edit page or bulk edit) - monitors them in Whisparr, adding them if needed (Performer.Create.Post, Performer.Update.Post) |
| **Whisparr - tag exclusion** | A tag put under "Whisparr Exclude" is added to Whisparr's tag exclusions; taken out -&gt; removed (Tag.Create.Post, Tag.Update.Post) |
| **Whisparr - studio tagged Block / Monitor** | Block tag added/removed -&gt; Whisparr studio exclusion added/removed. Monitor tag added -&gt; studio monitored in Whisparr (added if needed) (Studio.Create.Post, Studio.Update.Post) |

### Settings

Settings > Plugins > Whisparr Sync:

| Setting | Description |
|---|---|
| **Whisparr URL** | Default http://whisparr-v3:6969 (same Docker network as Stash) |
| **Whisparr API key** | Whisparr &gt; Settings &gt; General &gt; API Key (install script fills this in) |
| **Also when the file is kept** | Off = only act when "Delete file" was ticked. On = also when only the Stash entry is removed. |
| **Remove from Whisparr instead of unmonitoring** | Deletes the scene from Whisparr (files untouched) with an import exclusion, instead of keeping it unmonitored. |
| **Don't add list exclusion** | Only unmonitor. Performer/studio monitoring may then add the scene again. |
| **Dry run** | Log what would be done in Whisparr without changing anything. |
| **Studio block tag** | Stash tag that blocks a studio in Whisparr. Default: Block |
| **Also block child studios** | Tagging a network/parent studio also excludes all its child studios. |
| **Unmonitor existing scenes of blocked studios** | Also unmonitors the studio and its scenes already in Whisparr (they are not re-monitored when untagged). |
| **Keep studio exclusions when untagged** | Off = removing the Block tag removes the Whisparr exclusion this plugin added. |
| **Whisparr address for your browser** | Used for the banner link, e.g. http://192.168.1.10:6969 (not the container name) |
| **Also mark unmonitored performers** | Performers and studios in Whisparr but not monitored get a grey "In Whisparr" banner. |
| **Hide the "No StashDB ID" banner** | Performers and studios without a StashDB ID get a yellow "Unmatched" banner on their cards (performers above the rating banner, studios as a strip across the top) and a "No StashDB ID" label on their page. Tick to turn it off. |
| **Tag for monitored performers** | Empty = the Monitor tag (recommended): the task tags every Whisparr-monitored performer with it, and never removes it. |
| **Monitor: tag** | Stash performer tag that monitors the performer in Whisparr. Default: Monitor |
| **Monitor: quality profile** | Whisparr quality profile name (spaces ignored). Default: HD - 1080p/4K |
| **Monitor: root folder** | Whisparr root folder for the performer. Default: /data/media/whisparr/performers |
| **Monitor: studio root folder** | Whisparr root folder for studios tagged Monitor. Default: /data/media/whisparr/studios (must exist as a Whisparr root folder) |
| **Monitor: no Search on Add** | Off = Search on Add is on (Whisparr searches for the performer's scenes as they are added). |
| **Monitor: unmonitor when the tag is removed** | Only for performers/studios this plugin monitored. Their scenes are left as they are. |
| **Import: don't link same-name performers** | Off = the import links a single same-name Stash performer without a StashDB link to the Whisparr performer (checks birthdate, gender, disambiguation). On = only report them (CHECK). |
| **Delete: tag** | Scene tag that blocks the scene in Whisparr and deletes it in Stash WITH its file. Default: Delete |
| **Delete: switch the Delete tag off** | On = adding the tag does nothing (the Delete & Block button still works). |
| **Tag exclusions: parent tag** | Stash tags under this parent are on Whisparr's tag exclusion list. Default: Whisparr Exclude |
| **Tag exclusions: don't use the parent tag** | On = only the button on the tag page and the red label; Stash's tag tree is left alone. |
| **Tag exclusions: keep when taken out of the parent** | Off = taking a tag out of "Whisparr Exclude" removes its Whisparr exclusion. |

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
