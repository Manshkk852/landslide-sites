# S2 fit and test

Rows 171997, presence 28192, polygons 2830. Factors: plan_curvature, profile_curvature, contributing_area, land_cover, soil, precip_mean, precip_p99, pga.

| Model | Spatial CV AUC mean | 2.5 to 97.5 % of folds |
|---|---|---|
| M0 Expert index (current) | 0.54 | 0.498 to 0.592 |
| M1 Fitted weights, slope gate kept | 0.582 | 0.541 to 0.619 |
| M2 Fitted weights, additive slope | 0.59 | 0.545 to 0.619 |
| M3 Frequency ratio | 0.681 | 0.582 to 0.742 |
| M4 Random forest (comparison) | 0.801 | 0.764 to 0.842 |

Website model: M2. Target spatial AUC 0.75 with lower bound above 0.70: not met. Random minus spatial gap (M1): 0.007.

Fitted weights (M2): plan_curvature 0.0, profile_curvature 0.323, contributing_area 0.0, land_cover 0.3815, soil 0.0, precip_mean 0.0834, precip_p99 0.0, pga 0.1054, slope_score_10_45 0.1066

Leave-one-district-out: 37 districts, median AUC 0.594, minimum 0.129.

Inventory polygons: apparent travel angle 10th, 50th, 90th percentile [12.6, 24.4, 34.9] degrees; 125 elongated polygons (length to width above 4) with 10th and 50th percentile [9.8, 21.9] degrees.
