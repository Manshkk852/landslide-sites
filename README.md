# Tajikistan mountain hazard maps

Author: Oliver Fletcher-Burgess

Two research maps in English, Russian and Tajik: landslides and debris flows around Khorog and Rushon, and snow avalanches in the Varzob gorge. They list roads, bridges, schools, health sites and power facilities in places the terrain exposes. They are not a warning system.

- Landslide map: https://tjk-landslide.burjer.workers.dev
- Avalanche map: https://tjk-landslide.burjer.workers.dev/avalanche/
- User guide: https://tjk-landslide.burjer.workers.dev/help
- Methodology with drawings: https://tjk-landslide.burjer.workers.dev/methodology
- Running and updating the site: [HANDOVER.md](HANDOVER.md)

Every push to `main` is published by Cloudflare Workers Builds with `npx wrangler deploy --config deploy/tjk.wrangler.jsonc`.

| Folder | Content |
|---|---|
| `deploy/tjk` | The website (plain HTML and JavaScript, no build step). `avalanche/` holds only what differs from the landslide map |
| `processing` | Python scripts and `params.json` that produce the map data |
| `calibration` | Landslide samples, avalanche snow from satellite images, and earlier accuracy tests |
| `.github/workflows` | Data builds, started by hand under Actions |
