# Running and updating the site

Author: Oliver Fletcher-Burgess. Last updated: 23 December 2026.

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
| Pilot data build | All landslide map data. The classes come from the published map of Rosi et al. (2023); limits and the exposure rule are in `processing/params.json`, block `published_map` |
| Avalanche data build | All avalanche map data |

Run "Place names" after either of the other two. The site is published again when the workflow commits its result. The accuracy figures quoted in the texts (`meth.l1`, `meth.l6`, `meth.m5`) are typed in and must be checked by hand after a landslide data build.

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
```

Check: both print "tests passed". They cover missing or damaged translations, letters outside the Tajik alphabet, missing files, number and CSV handling, and the report calculations.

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
