# S0 diagnosis, pilot tile 37-38 N, 71-72 E

Inventory polygons: 51; random comparison polygons: 510.

Slope inside polygons: median 23.4 degrees; 12 % of cells below 10 degrees (all land: 8 %).

| Variant | AUC max | AUC upper mean | Polygons max class 4-5 | Random max class 4-5 |
|---|---|---|---|---|
| baseline_gate_10_30 | 0.546 [0.472, 0.618] | 0.384 [0.303, 0.476] | 0.843 | 0.802 |
| no_slope_gate | 0.543 [0.473, 0.617] | 0.576 [0.495, 0.65] | 0.902 | 0.839 |
| gate_5_25 | 0.577 [0.506, 0.645] | 0.429 [0.35, 0.51] | 0.902 | 0.814 |
| no_pga | 0.569 [0.499, 0.64] | 0.414 [0.333, 0.509] | 0.843 | 0.812 |
| no_precipitation | 0.442 [0.371, 0.515] | 0.334 [0.263, 0.424] | 0.843 | 0.855 |

SFRARR map on the same polygons: AUC max 0.949, upper mean 0.953; Spearman rho with this model's classes 0.102.
