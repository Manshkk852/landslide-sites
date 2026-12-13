# S2b random forest checks

Rows 171997, presence 28192. Forest: 150 trees, min_samples_leaf 20, max_samples 0.3, balanced class weights.

| Model | Inputs | Spatial CV AUC (2.5 to 97.5 %) | Leave-one-district-out median (min to max) | Districts above 0.7 |
|---|---|---|---|---|
| RF ALL | slope, plan, profc, log_area, landcover, soil, precip_mean, precip_p99, pga | 0.801 (0.764 to 0.842), from S2 | 0.712 (0.481 to 0.922) | 60 % of 37 |
| RF LOCAL | slope, plan, profc, log_area, landcover, soil | 0.693 (0.659 to 0.717) | 0.692 (0.531 to 0.803) | 43 % of 37 |
| RF LOCATION | lon, lat | 0.808 (0.77 to 0.842) | 0.658 (0.446 to 0.94) | 38 % of 37 |
| M2 fitted index (S2) | expert scores | 0.59 | 0.594 (min 0.129) | |

Importance in the ALL forest: pga 0.3061, precip_p99 0.1889, precip_mean 0.1774, slope 0.0885, landcover 0.0639, profc 0.063, soil 0.0473, plan 0.0456, log_area 0.0193.
