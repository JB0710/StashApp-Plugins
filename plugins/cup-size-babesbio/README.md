# Cup Size & Stats from Babesbio

**Version 1.1.0** · plugin ID `cup-size-babesbio`

Reads performers' stats from babesbio.com and adds a cup-size tag, fills empty Stash fields and saves every stat as a custom field.

![Tasks](../../docs/screenshots/cup-size-babesbio-1.png)
*Tasks*

## Features

- Stats: age, gender, career, country, height, hair, eyes, ethnicity, measurements, breast type, cup size, tattoos, piercings, birth date / birthplace.
- Adds a cuptag-style tag `[Cup]: <size>` under the parent `[Cup]: Size` (DD = E/DD ...).
- Fills **empty** fields only (unless *Overwrite Stash fields*); saves everything as `babesbio_*` custom fields.
- Remembers who it read and re-reads after *Re-check after (days)*.

## Requirements

- Python 3 on the Stash server (standard library only) and internet access to babesbio.com.
- A Stash build with performer custom fields.

## Install

**From the plugin source (recommended)**

1. In Stash go to **Settings > Plugins > Available Plugins > Add Source** and add `https://jb0710.github.io/StashApp-Plugins/main/index.yml` (name it e.g. *JB0710*).
2. Find **Cup Size & Stats from Babesbio** in that source, tick it and click **Install**.
3. Reload the page (Ctrl+F5).

**By hand**

Copy the `plugins/cup-size-babesbio` folder into Stash's `plugins` folder (e.g. `~/.stash/plugins/cup-size-babesbio` or `/config/plugins/cup-size-babesbio` in Docker), then **Settings > Plugins > Reload Plugins** and Ctrl+F5.

## How to use

1. Run **Test the page reader** with *Test performer* set to check the page format.
2. Run **Update performers from Babesbio** (a batch of *Performers per run* each time).

### Tasks

Settings > Tasks > Plugin Tasks > Cup Size & Stats from Babesbio:

| Task | What it does |
|---|---|
| **Update performers from Babesbio** | Female performers (no cup tag first, then most scenes), 'Performers per run' at a time; each is re-read after 'Re-check after (days)' |
| **Test the page reader** | Reads the babesbio page of 'Test performer', logs every stat and what would change; saves the page to the plugin's logs folder |
| **Forget history** | Clears the list of read performers so the next runs read everyone again |

### Settings

Settings > Plugins > Cup Size & Stats from Babesbio:

| Setting | Description |
|---|---|
| **Dry run** | Log what would change without saving anything |
| **Overwrite Stash fields** | Off (default) = only EMPTY Stash fields are filled (measurements also when they have no cup letter). On = babesbio's values replace Stash's. |
| **Don't save custom fields** | Off (default) = every babesbio stat is saved on the performer as a custom field babesbio_&lt;stat&gt; (babesbio_platform, babesbio_tattoos, babesbio_birthplace ...) |
| **Page address** | Babesbio page for a performer; {slug} = name in lower case with dashes (Riley Reid -&gt; riley-reid). Default: https://babesbio.com/model/{slug} - babesbio's search is tried when that page doesn't exist |
| **All genders** | Off (default) = female performers only |
| **Performers per run** | Default 200 |
| **Pause between performers (seconds)** | Default 3 - keep it slow so babesbio.com doesn't block the server |
| **Re-check after (days)** | Each performer is read again after this many days (also those not found). Default 30. |
| **Test performer** | Name used by 'Test the page reader'. Default: Riley Reid |

### Running it on a schedule

Stash has no built-in scheduler for plugin tasks, so use cron with [`scripts/stash-run-task.sh`](../../scripts/stash-run-task.sh) (needs `STASH_URL` and, if Stash has a login, `STASH_API_KEY`):

```cron
# every 4 hours
29 */4 * * * bash /path/to/stash-run-task.sh cup-size-babesbio "Update performers from Babesbio" >> /path/to/cup-size-babesbio-cron.log 2>&1
```

## Logs

Messages go to the Stash log (Settings > Logs). Plugins with a `logs/` folder also keep a monthly log and reports there.

## License

MIT - see [LICENSE](../../LICENSE).
