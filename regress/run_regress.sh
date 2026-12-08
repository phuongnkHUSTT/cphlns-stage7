#!/bin/bash
# So dấu vân tay hồi quy với bản v1.0 trên 18 instance Benchmark × 3 phương pháp (iters=200, seed=7, lưới cũ H = 40).
# Kể từ A1 (nhiệt SA mới), Std và Full được phép khác v1.0; Greedy-PAR phải giống hệt. Trước A1 mọi dòng phải giống hệt.
set -e
cd "$(dirname "$0")/.."
cargo build --release --locked -q
OUT=$(mktemp)
for stem in 10.10.1 10.20.3 12.5.2 20.10.2 50.10.1 50.20.3 100.10.2 100.20.1 100.30.4; do
 for r in 0 1; do
  for m in greedy std full; do
   target/release/vrp --fingerprint dataset/Benchmark/${stem}_r$r.json method=$m iters=200 seed=7 >> $OUT
  done
 done
done
python3 - "$OUT" regress/v1.0_fingerprint.jsonl <<'PY'
import json, sys
cur = [json.loads(l) for l in open(sys.argv[1])]
ref = [json.loads(l) for l in open(sys.argv[2])]
same = {m: [0, 0] for m in ("Greedy-PAR", "CP-HLNS-Std", "Full CP-HLNS")}
for a, b in zip(cur, ref):
    same[a["method"]][1] += 1
    same[a["method"]][0] += a == b
for m, (s, n) in same.items():
    print(f"{m:14s} giống hệt v1.0: {s}/{n}")
sys.exit(0 if same["Greedy-PAR"][0] == same["Greedy-PAR"][1] else 1)
PY
