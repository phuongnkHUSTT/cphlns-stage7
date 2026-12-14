# CP-HLNS Benchmark V3 — fixed 48-instance dataset
Freeze date: 2026-12-08. Master seed 20261207, scenario index 1.
The six pilot JSON files are byte-identical to the six used in the 72-run budget pilot and 54-run v1.1 pilot. No requests were regenerated differently.
The 42 additional instances use the same C++ generator; only the list of source names and split metadata were changed.

## Splits
For each family C1, C2, R1, R2, RC1, RC2:
- pilot: suffix 01 (6);
- calibration: suffix 02, 05 (12);
- benchmark: suffix 03, 04, 06, 07, 08 (30).
Disjoint Solomon base instances. Use pilot and calibration for development/tuning; reserve benchmark for final evaluation. No selection by algorithm performance.

## Input convention
Native generator JSON accepted by CP-HLNS v1.1 A5. Coordinates are translated relative to depot and scaled by 150 m per original unit. Original time-window endpoints are proportionally rescaled by the original depot horizon to T=14400 s, with lower bound rounded up and upper bound rounded down. Original customer demand and service duration are NOT retained: synthetic mass, 120 s service. Each instance has 100 requests, exactly 60 released dynamically, 40 at t=0. Weighted release sampling favors later windows; release is constrained by earliest/latest feasible observation for Delta=120,300,600,900 s. Advance ranges from -15 to +60 minutes relative to window opening. Prices use common truck solo-distance reference and three beta groups (20% U[.25,.40], 20% U[.60,.98], 60% U[1.05,1.75] in expectation).
Default truck/drone counts 2/2; speeds 30/80.4672 km/h; payloads 300/5 kg; turnaround 60/30 s; drone endurance 1800 s; drone radius 6000 m; LW 3600 s; cost 1/0.4 per metre; Delta 300 s.
Generator checks travel using ceil(d/v); solver and solution checker use continuous d/v. Individual feasibility is NOT a guarantee of simultaneous fleet feasibility.

## Source provenance
The original Solomon text input files are copied byte-for-byte from the previously obtained Solomon_56_instances_CVRPLIB.zip archive (56 standard 100-customer instances). The six pilot numeric inputs in the earlier JSON mirror and these .txt files generate identical pilot outputs. The standard Solomon instances are static VRPTW; the dynamic truck-drone pickup extension here is synthetic, not an official Solomon benchmark. Before publication, cite Solomon (1987) and the actual source archive; verify provenance against the canonical distribution. No new source download was performed in this generation run.

## Reproduce
Use C++17 (standard library only) and Python 3:
```sh
g++ -std=c++17 -O2 -Wall -Wextra generator.cpp -o generate
./generate --input source_solomon --out raw_new
python3 organize.py raw_new
python3 verify_dataset.py
sha256sum -c SHA256SUMS.txt
```
Use a fresh working copy; organize.py overwrites split JSON/manifest/audit with the generated version. Default options reproduce this dataset. For sensitivity studies create a separate output directory; do not overwrite the frozen base. DOD near 1 may be impossible for some original windows under the exact four-grid singleton feasibility guarantee; generator rejects such configurations rather than silently changing the design.

## Delivery / reproducibility
- pilot/, calibration/, benchmark/: only solver JSON inputs.
- audit/: one row per original customer, mapping and generation audit.
- source_solomon/: the selected 48 original source TXT files.
- manifest.csv: structural diagnostics, split, relative path and SHA-256.
- verify_dataset.py: independent input checks. This is not the A6 solution checker.
- SHA256SUMS.txt: integrity of all packaged files (except the checksum list itself).
- pins/: TOML fragments with relative paths assuming the three data directories are copied into the solver repo under dataset/solomon_v3/. These are NOT complete experiment scenario files.
