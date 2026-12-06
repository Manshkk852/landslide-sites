# Calibration of the Tajikistan landslide model

Author: Oliver Fletcher-Burgess

Plan: claude.ai Project doc tajikistan-landslide/CALIBRATION-PLAN.md (started 6 December 2026).

| Stage | Workflow | Trigger | Output in this folder |
|---|---|---|---|
| S0 diagnose | Calibration S0 diagnose | Manual | s0_report.json, S0-REPORT.md |
| S1 samples | Calibration S1 samples | Every 3 hours at minute 17, one tile and up to 48 rainfall points per run | tiles.csv, samples/, polygons/, rain_points.csv, s1_status.json |
| S2 fit | Calibration S2 fit | Started by S1 when every tile and rainfall point is done | s2_report.json, S2-REPORT.md, params_candidate_v0.2.0.json |
| S3 runout, S4 rebuild | not yet built | after S2 results and the fan KML | |

Data: SFRARR inventory and PGA (World Bank, CC BY 4.0), Copernicus DEM GLO-30, ESA WorldCover (CC BY 4.0), SoilGrids (CC BY 4.0), Open-Meteo historical API (CC BY 4.0 per its terms, UNVERIFIED for this use).
