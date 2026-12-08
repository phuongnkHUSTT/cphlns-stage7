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
import json, os, sys
def load(p):
    out = {}
    for line in open(p):
        d = json.loads(line)
        key = (os.path.basename(d["file"]), d["method"], d["seed"], d["iters"], d["epochs"])
        if key in out:
            sys.exit(f"LỖI: lần chạy trùng {key} trong {p}")
        out[key] = d
    return out
cur, ref = load(sys.argv[1]), load(sys.argv[2])
missing, extra = sorted(set(ref) - set(cur)), sorted(set(cur) - set(ref))
for k in missing:
    print("THIẾU lần chạy:", k)
for k in extra:
    print("THỪA lần chạy:", k)
same = {}
for k in sorted(set(ref) & set(cur)):
    s, n = same.get(k[1], (0, 0))
    a, b = dict(cur[k]), dict(ref[k])
    a.pop("file"), b.pop("file")
    same[k[1]] = (s + (a == b), n + 1)
print(f"Đối chiếu {len(set(ref) & set(cur))}/{len(ref)} lần chạy theo (instance, phương pháp, seed, iters, H)")
for m, (s, n) in sorted(same.items()):
    print(f"{m:14s} giống hệt v1.0: {s}/{n}")
ok = not missing and not extra and same.get("Greedy-PAR", (0, 1))[0] == same.get("Greedy-PAR", (0, 1))[1]
sys.exit(0 if ok else 1)
PY
