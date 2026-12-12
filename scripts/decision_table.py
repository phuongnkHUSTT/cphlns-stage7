#!/usr/bin/env python3
"""rc7: bảng quyết định trước khi mở tập test (chỉ calibration).

Dùng:  python3 scripts/decision_table.py <tệp_ra.md> <tiêu_đề> <results.csv hoặc thư mục> [...]

Mỗi lần chạy được gán nhãn phương pháp: Greedy-PAR, CP-HLNS-Std (method std, hoặc cấu hình khong_JCAR), CP-HLNS-Full (M4),
CP-HLNS-M5 (jcar_mode = 5), ALNS-DAOB. Với mỗi (phương pháp, instance) lấy trung bình trên các seed CHUNG của mọi phương pháp ở
instance đó. Cột: lợi nhuận TB, MeanRPD (%) (tham chiếu = tốt nhất trong bảng), số đơn nhận, tỉ lệ vòng lặp sinh được ứng viên khả
thi (%) (không áp dụng cho Greedy-PAR), số vòng lặp mỗi lần chạy, thời gian (s). Kiểm định Wilcoxon ghép cặp theo instance của mọi
phương pháp so với CP-HLNS-Full (M4) và so với ALNS-DAOB, kèm p hiệu chỉnh Holm trong từng nhóm so sánh.
"""
import csv
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_report import wilcoxon_exact  # noqa: E402

ORDER = ["Greedy-PAR", "CP-HLNS-Std", "CP-HLNS-Full (M4)", "CP-HLNS-M5", "ALNS-DAOB"]


def label(r):
    m, c = r.get("method"), r.get("config")
    if m == "greedy":
        return "Greedy-PAR"
    if m == "alns":
        return "ALNS-DAOB"
    if m == "std" or c == "khong_JCAR":
        return "CP-HLNS-Std"
    if str(r.get("jcar_mode", "")) == "5" or str(r.get("cfg_jcar_mode", "")) == "5" or c == "M5":
        return "CP-HLNS-M5"
    if c in ("full_goc", "base", "M4", "M4_full_goc"):
        return "CP-HLNS-Full (M4)"
    return None


def holm(ps):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    out, run = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - rank) * ps[i]))
        out[i] = run
    return out


def main(out, title, sources):
    rows = []
    for s in sources:
        path = os.path.join(s, "results.csv") if os.path.isdir(s) else s
        for r in csv.DictReader(open(path)):
            if r.get("status", "ok") == "ok" and label(r):
                rows.append(r)
    runs = defaultdict(dict)
    for r in rows:
        runs[(label(r), r["instance"])][r["seed"]] = r
    methods = [m for m in ORDER if any(k[0] == m for k in runs)]
    insts = sorted({k[1] for k in runs if all((m, k[1]) in runs for m in methods)})
    seeds = {i: sorted(set.intersection(*[set(runs[(m, i)]) for m in methods]), key=int) for i in insts}
    f = lambda m, i, k: statistics.mean(float(runs[(m, i)][s].get(k) or 0) for s in seeds[i])
    mean = {(m, i): f(m, i, "profit") for m in methods for i in insts}
    best = {i: max(mean[(m, i)] for m in methods) for i in insts}
    lines = [f"# {title}", "", f"{len(insts)} instance; seed chung mỗi instance: "
             + ", ".join(sorted({",".join(seeds[i]) for i in insts})), "",
             "| Phương pháp | Lợi nhuận TB | MeanRPD (%) | Đơn nhận | Vòng lặp có ứng viên khả thi (%) | Vòng lặp / lần chạy | Thời gian (s) |",
             "|---|---|---|---|---|---|---|"]
    for m in methods:
        rpd = statistics.mean((best[i] - mean[(m, i)]) / max(1.0, abs(best[i])) * 100 for i in insts)
        acc = statistics.mean(f(m, i, "accepted") for i in insts)
        it = statistics.mean(f(m, i, "iterations") for i in insts)
        succ = "—" if m == "Greedy-PAR" else f"{100 * statistics.mean(f(m, i, 'candidates') for i in insts) / max(1e-9, it):.1f}"
        tm = statistics.mean(f(m, i, "wall_time") for i in insts)
        lines.append(f"| {m} | {statistics.mean(mean[(m, i)] for i in insts):.1f} | {rpd:.3f} | {acc:.2f} | {succ} | {it:.0f} | {tm:.1f} |")
    for ref in ("CP-HLNS-Full (M4)", "ALNS-DAOB"):
        if ref not in methods:
            continue
        others = [m for m in methods if m != ref]
        stats = []
        for m in others:
            d = [mean[(m, i)] - mean[(ref, i)] for i in insts]
            rel = statistics.mean(d[j] / max(1.0, abs(mean[(ref, insts[j])])) * 100 for j in range(len(insts)))
            w, t = sum(x > 1e-6 for x in d), sum(abs(x) <= 1e-6 for x in d)
            stats.append((m, rel, w, t, len(d) - w - t, wilcoxon_exact(d)[2]))
        adj = holm([s[5] for s in stats])
        lines += ["", f"## So với {ref} (Wilcoxon ghép cặp theo instance, Holm trong nhóm)", "",
                  "| Phương pháp | Chênh TB (%) | Thắng / hoà / thua | p | p (Holm) |", "|---|---|---|---|---|"]
        for (m, rel, w, t, l, p), pa in zip(stats, adj):
            lines.append(f"| {m} | {rel:+.3f} | {w} / {t} / {l} | {p:.4f} | {pa:.4f} |")
    lines += ["", "Chênh TB: trung bình trên instance của (phương pháp − tham chiếu) / tham chiếu. Thời gian chỉ so được giữa các lần "
              "chạy trên cùng máy (bảng fixed-time); ở bảng fixed-iteration các phương pháp lấy từ nhiều lần chạy khác nhau."]
    open(out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
