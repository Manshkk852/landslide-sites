# Landslide susceptibility sites

Author: Oliver Fletcher-Burgess

Cloudflare Workers static assets, deployed by Workers Builds on every push to `main`.

| Site | Worker | Deploy command | Status |
|---|---|---|---|
| Tajikistan demo | tjk-landslide | `npx wrangler deploy --config deploy/tjk.wrangler.jsonc` | Synthetic sample data, MapLibre basemap (no token) |

All map data in this demo is synthetic and labelled as such in the interface. Real-data plan: tajikistan-landslide/DATA-OPTIONS.md in the claude.ai Project.
