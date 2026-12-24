# Running and updating the site

Author: Oliver Fletcher-Burgess. Last updated: 24 December 2026.

## 1. Correct a translation

1. Open https://tjk-landslide.burjer.workers.dev/review?check=tg (or `check=ru`).
2. Correct the texts, tick the ones that are right and press the download button. Repeat for "Avalanche map" in the second list.
3. Copy the files over the ones in the repository:

   | Downloaded file | Goes to |
   |---|---|
   | `landslide-tg.json` | `deploy/tjk/i18n/tg.json` |
   | `avalanche-tg.json` | `deploy/tjk/avalanche/i18n/tg.json` |
   | `landslide-ru.json` | `deploy/tjk/i18n/ru.json` |
   | `avalanche-ru.json` | `deploy/tjk/avalanche/i18n/ru.json` |

4. Run the checks in section 4, then commit to `main`.

Check: when every text of both files is ticked, the brown "draft" line disappears in that language.

## 2. Refresh the data

On GitHub open Actions, choose a workflow, press "Run workflow".

| Workflow | What it renews |
|---|---|
| Place names | Settlement names, and Tajik, Russian and English names of roads and facilities, from OpenStreetMap |
| Pilot data build | All landslide map data: landslide classes, debris-flow zones, avalanche paths, exposed roads and sites, test results. Took 3 minutes on 24 December 2026 with stored downloads. It also starts by itself when a data script or `processing/params.json` changes on `main` |
| Avalanche data build | All avalanche map data |

Run "Place names" after either of the other two. The site is published again when the workflow commits its result.

What each script does, in the order of the build (folder `processing/python`):

| Script | Result |
|---|---|
| `prep_pilot.py` | Downloads the open data and cuts them to the map area |
| `01_published_map.py` | Published landslide map of Rosi et al. (2023), shown as a second layer |
| `01_terrain_model.py` | Landslide classes 1 to 5, learned from landslides outside the map area |
| `02_runout.py` | Debris-flow main and other zones |
| `02b_avalanche.py`, `avalanche_model.py` | Avalanche main and other paths (landslide map, avalanche map) |
| `03_exposure.py` | Roads, bridges, sites and population in each class and zone |
| `04_validate.py`, `04b_road_bias.py` | Test results |
| `05_build_web_data.py`, `pilot_post.py` | Files for the website |

Every setting is in `processing/params.json` with its source and a status (cited, partly cited or UNVERIFIED). The method is described with drawings at https://tjk-landslide.burjer.workers.dev/methodology.

Two inputs are stored in the repository and are renewed by hand on one computer:

| File | Made by |
|---|---|
| `calibration/terrain_samples.parquet` | `terrain_features.py` (terrain measures of the past landslides) |
| `calibration/deposits/*.tif` | `satellite_deposits.py` (old avalanche snow in Sentinel-2 images of 2017 to 2026) |

Test results on the methodology page are read from the data. These texts are typed in and must be checked by hand after a change of settings: the thresholds in `meth.df1` to `meth.df4` and `meth.av1` to `meth.av4`, the 91 % in `meth.l1`, and the count of settings in `meth.params_note`.

## 3. Run it on one computer (Windows, PowerShell)

Needs Python 3.

```powershell
git clone https://github.com/Manshkk852/landslide-sites
cd landslide-sites\deploy\tjk
python -m http.server 8000
```

Check: http://localhost:8000 shows the landslide map. No internet is needed after the clone. Stop with Ctrl+C.

## 4. Checks before publishing

Needs Node.js.

```powershell
cd deploy\tjk
node tests\static.test.js
node tests\report.test.js
node tests\records.test.js
```

Check: all three print "tests passed". They cover missing or damaged translations, letters outside the Tajik alphabet, missing files, number and CSV handling, the report calculations, and the comparison with own records.

## 5. Move the site to another owner

1. Transfer the repository on GitHub (Settings, General, Transfer ownership) or let the new owner fork it.
2. In the new owner's Cloudflare account: Workers & Pages, Create, Import a repository, choose `landslide-sites`, deploy command `npx wrangler deploy --config deploy/tjk.wrangler.jsonc`.
3. Replace the old address in this file and in README.md.

Check: the new `workers.dev` address shows both maps. The steps in the Cloudflare dashboard are UNVERIFIED; compare them with https://developers.cloudflare.com/workers/ci-cd/builds/.

## 6. Problems

| What you see | Cause and remedy |
|---|---|
| "The map could not be started" | The browser has no WebGL, or lost it. Restart the browser, or use another one. Tables and reports still work |
| CSV opens in one column in Excel | The file was downloaded in a different interface language than the computer uses. Switch the site to English for a comma-separated file, to Russian or Tajik for a semicolon-separated one |
| A number field turns red | The number was not understood. English uses 1.5, Russian and Tajik accept 1,5 |
| Offline copy is old | Press "Save for offline use" on the help page again while online |
| Workflow "Place names" fails with exit code 7 | The OpenStreetMap download server did not answer. Run it again later |
