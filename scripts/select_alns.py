#!/usr/bin/env python3
"""rc7: chọn cấu hình ALNS-DAOB-inspired từ kết quả calibration theo quy tắc định trước, rồi sinh các kịch bản quyết định.

Dùng:  python3 scripts/select_alns.py <kết_quả_calibration_alns> <thư_mục_ra> [số_phần_fixed_time=4]

Quy tắc (định trước, không chỉnh theo kết quả): với mỗi instance lấy trung bình lợi nhuận theo seed của từng cấu hình; RPD của cấu
hình = (tốt nhất trong lưới − cấu hình) / max(1, tốt nhất) × 100; chọn cấu hình có MeanRPD nhỏ nhất trên 12 instance; hoà (sai khác
≤ 1e-9) thì cấu hình đứng trước trong kịch bản. Thay các tham số ALNS đã chọn vào hai khuôn kịch bản
`scenarios/decision_fixed_iteration.template.toml` và `scenarios/decision_fixed_time.template.toml` (chỗ ghi "CHON"), chia kịch bản
fixed-time thành các phần theo instance (mọi phương pháp của một instance chạy tuần tự trên cùng máy), ghi `selection.md`.
"""
import csv
import os
import re
import statistics
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYS = ("alns_rho", "alns_segment", "alns_eta", "alns_delta", "alns_meta")


def main(res_dir, out_dir, parts=4):
    rows = [r for r in csv.DictReader(open(os.path.join(res_dir, "results.csv"))) if r["status"] == "ok"]
    order = list(dict.fromkeys(r["config"] for r in rows))
    prof = defaultdict(list)
    params = {}
    for r in rows:
        prof[(r["config"], r["instance"])].append(float(r["profit"]))
        params[r["config"]] = {k: r[f"cfg_{k}"] for k in KEYS if r.get(f"cfg_{k}", "") != ""}
    insts = sorted({i for _, i in prof})
    mean = {k: statistics.mean(v) for k, v in prof.items()}
    best = {i: max(mean[(c, i)] for c in order) for i in insts}
    rpd = {c: statistics.mean((best[i] - mean[(c, i)]) / max(1.0, abs(best[i])) * 100 for i in insts) for c in order}
    chosen = min(order, key=lambda c: (round(rpd[c], 9), order.index(c)))
    os.makedirs(out_dir, exist_ok=True)
    lines = ["# Chọn cấu hình ALNS-DAOB-inspired (calibration, quy tắc MeanRPD nhỏ nhất)", "",
             "| Cấu hình | " + " | ".join(KEYS) + " | Lợi nhuận TB | MeanRPD (%) |", "|---|" + "---|" * (len(KEYS) + 2)]
    for c in order:
        lines.append(f"| {c}{' **(chọn)**' if c == chosen else ''} | " + " | ".join(params[c].get(k, "") for k in KEYS)
                     + f" | {statistics.mean(mean[(c, i)] for i in insts):.1f} | {rpd[c]:.4f} |")
    top3 = sorted(order, key=lambda c: (round(rpd[c], 9), order.index(c)))[:3]
    lines += ["", "Ba cấu hình tốt nhất (kiểm tra thêm theo fixed-time trên calibration trước khi đóng băng): " + ", ".join(top3)]
    open(os.path.join(out_dir, "top3.txt"), "w").write("\n".join(top3) + "\n")
    open(os.path.join(out_dir, "selection.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))

    def fill(text):
        for k in KEYS:
            if k not in params[chosen]:
                sys.exit(f"LỖI: kết quả calibration thiếu {k}")
            text = re.sub(rf'^{k} = "CHON"$', f"{k} = {params[chosen][k]}", text, flags=re.M)
        if re.search(r"= \"CHON\"", text):
            sys.exit("LỖI: khuôn kịch bản còn chỗ CHON chưa thay")
        return text

    fi = fill(open(os.path.join(ROOT, "scenarios", "decision_fixed_iteration.template.toml")).read())
    open(os.path.join(out_dir, "decision_fixed_iteration.toml"), "w").write(fi)
    ft = fill(open(os.path.join(ROOT, "scenarios", "decision_fixed_time.template.toml")).read())
    open(os.path.join(out_dir, "decision_fixed_time.toml"), "w").write(ft)
    head, blocks = ft.split("[[instances]]", 1)[0], ["[[instances]]" + b for b in ft.split("[[instances]]")[1:]]
    size = -(-len(blocks) // parts)
    for k in range(parts):
        part = blocks[k * size:(k + 1) * size]
        if not part:
            continue
        h = head.replace('output_dir = "results/decision_fixed_time"', f'output_dir = "results/decision_fixed_time_part{k + 1}"')
        open(os.path.join(out_dir, f"decision_fixed_time_part{k + 1}.toml"), "w").write(
            f"# PHẦN {k + 1}/{parts} (theo instance) của decision_fixed_time.toml, sinh bởi select_alns.py\n" + h + "".join(part))
    print(f"\nĐã chọn {chosen}; kịch bản quyết định ghi ở {out_dir}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) == 4 else 4))
