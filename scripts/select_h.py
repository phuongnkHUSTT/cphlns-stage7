#!/usr/bin/env python3
"""rc8: chọn H theo quy tắc định trước (đặc tả RC8 v1.2.1, Mục 12, Giai đoạn 3), trên kết quả rc8_stage3 ĐÃ NGHIỆM THU.

Dùng:  python3 scripts/select_h.py <kết_quả_rc8_stage3> [tệp_ra.md]

- Chỉ dùng 6 cấu hình nhánh M5/M2/M4 × H ∈ {27, 100} (không dùng Full hay ALNS-DAOB).
- Tham chiếu instance k: R_k = lợi nhuận trung bình theo seed lớn nhất trong 6 cấu hình. R_k ≤ 0 ở bất kỳ k: "KHÔNG CHỐT H".
- RPD(c, k) = (R_k − P̄_c,k) / R_k; MeanRPD(c) = trung bình 12 instance.
- Với mỗi H: trung bình cộng MeanRPD của ba biến thể. Chọn H nhỏ hơn; hoà (chênh ≤ 1e-8 theo phân số) thì H = 27.
Thiếu hoặc thừa lần chạy, lần chạy chưa đạt, khác tập seed: từ chối.
"""
import csv
import json
import os
import statistics
import sys
from collections import defaultdict

H_VALUES = (27, 100)
CORES = ("M5", "M2", "M4")
TIE = 1e-8


def decide(rows):
    labels = [f"{m}_H{h}_std" for h in H_VALUES for m in CORES]
    prof = defaultdict(dict)
    for r in rows:
        if r["config"] not in labels:
            continue
        if r["status"] != "ok" or str(r.get("check_errors", "0")) not in ("0", "0.0"):
            raise SystemExit(f"LỖI: {r['config']} {r['instance']} s{r['seed']} chưa đạt")
        r = dict(r, seed=str(r["seed"]))
        if r["seed"] in prof[(r["config"], r["instance"])]:
            raise SystemExit(f"LỖI: trùng {r['config']} {r['instance']} s{r['seed']}")
        prof[(r["config"], r["instance"])][r["seed"]] = float(r["profit"])
    insts = sorted({i for _, i in prof})
    if len(insts) != 12:
        raise SystemExit(f"LỖI: cần 12 instance, có {len(insts)}")
    seeds = None
    for c in labels:
        for i in insts:
            s = set(prof.get((c, i), {}))
            if not s:
                raise SystemExit(f"LỖI: thiếu {c} trên {i}")
            seeds = seeds or s
            if s != {"1", "2", "3", "4", "5"}:
                raise SystemExit(f"LỖI: {c} {i} có tập seed {sorted(s)}, cần đúng seed 1–5")
            if s != seeds:
                raise SystemExit(f"LỖI: {c} {i} có tập seed {sorted(s)} khác {sorted(seeds)}")
    mean = {(c, i): statistics.mean(prof[(c, i)].values()) for c in labels for i in insts}
    ref = {i: max(mean[(c, i)] for c in labels) for i in insts}
    bad = [i for i in insts if ref[i] <= 0]
    if bad:
        return None, {"reason": f"lợi nhuận tham chiếu ≤ 0 ở {bad}"}
    rpd = {c: statistics.mean((ref[i] - mean[(c, i)]) / ref[i] for i in insts) for c in labels}
    avg = {h: statistics.mean(rpd[f"{m}_H{h}_std"] for m in CORES) for h in H_VALUES}
    h = 100 if avg[100] < avg[27] - TIE else 27
    return h, {"mean_rpd": rpd, "avg": avg, "seeds": sorted(seeds, key=int), "instances": len(insts)}


def main(res_dir, out=None, verify=True):
    if verify:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import rc8_stage
        rows = rc8_stage.require_verified(os.path.join(rc8_stage.OUT, "rc8_stage3.toml"), res_dir)
    else:
        with open(os.path.join(res_dir, "results.csv")) as f:
            rows = list(csv.DictReader(f))
    h, info = decide(rows)
    if h is None:
        print(f"KHÔNG CHỐT H: {info['reason']}")
        return 1
    lines = ["# RC8: chọn H (quy tắc định trước, Mục 12 Giai đoạn 3)", "",
             f"{info['instances']} instance × seed {', '.join(info['seeds'])}; tham chiếu = tốt nhất trong 6 cấu hình nhánh.", "",
             "| Cấu hình | MeanRPD (%) |", "|---|---|"]
    for c, v in info["mean_rpd"].items():
        lines.append(f"| {c} | {100 * v:.4f} |")
    lines += ["", "| H | Trung bình MeanRPD ba biến thể (%) |", "|---|---|"]
    for k, v in info["avg"].items():
        lines.append(f"| {k} | {100 * v:.6f} |")
    lines += ["", f"**H chọn: {h}** (hoà trong 1e-8 theo phân số thì giữ 27)."]
    text = "\n".join(lines) + "\n"
    print(text)
    if out:
        open(out, "w").write(text)
        json.dump({"H": h, **{k: v for k, v in info.items()}}, open(os.path.splitext(out)[0] + ".json", "w"), indent=1)
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        sys.exit(2)
    sys.exit(main(*sys.argv[1:]))
