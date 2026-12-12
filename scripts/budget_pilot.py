#!/usr/bin/env python3
"""rc7.1: phân tích pilot fixed-time và chọn hai ngân sách theo quy tắc định trước.

Dùng:  python3 scripts/budget_pilot.py <thư_mục_kết_quả_pilot> <tệp_ra.md> [ngưỡng_vòng=1000]

Đọc bản ghi từng lần họp trong lời giải (`solutions/*.json`). Với mỗi (phương pháp, τ): số vòng tìm kiếm mỗi lần họp (TB, P10, P50,
P90), tỉ lệ lần họp đạt ≥ ngưỡng trong số lần họp KHÔNG dừng sớm, tỉ lệ dừng sớm (hết yêu cầu gỡ được), số phân đoạn ALNS hoàn thành,
lần họp vượt ngân sách và mức vượt, thời gian khởi tạo / tìm kiếm của solver, thời gian xử lý cả lần họp của bộ mô phỏng.

QUY TẮC CHỌN (ghi trước khi xem lợi nhuận; chỉ dùng số vòng của Full CP-HLNS, gộp mọi instance và seed của pilot):
- Standard budget: τ nhỏ nhất mà ít nhất 90% lần họp không dừng sớm đạt ≥ ngưỡng vòng.
- Short budget: τ lớn nhất mà dưới 50% lần họp không dừng sớm đạt ≥ ngưỡng vòng (vùng phần lớn lần họp chưa đạt ngưỡng).
- Phải có Short < Standard. Không có mức nào thoả một quy tắc, có mức τ không có lần họp không dừng sớm nào để tính tỉ lệ, hoặc
  Short không nhỏ hơn Standard thì ghi "KHÔNG CHỐT NGÂN SÁCH" kèm lý do và dừng để thống nhất cách xử lý; không tự chọn thay.
Phần lợi nhuận được tính và in SAU phần chọn ngân sách, không tham gia quy tắc.
"""
import csv
import json
import math
import os
import statistics
import sys
from collections import defaultdict


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return math.nan
    k = (len(xs) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def main(res_dir, out, threshold=1000):
    rows = [r for r in csv.DictReader(open(os.path.join(res_dir, "results.csv"))) if r["status"] == "ok"]
    ep = defaultdict(list)
    runs = defaultdict(list)
    for r in rows:
        tau = float(r["time_limit"])
        key = (r["method_label"], tau)
        runs[key].append(r)
        base = f"{r['config']}__{os.path.splitext(os.path.basename(r['instance']))[0]}__{r['method']}__s{r['seed']}"
        sol = json.load(open(os.path.join(res_dir, "solutions", base + ".json")))
        for e in sol["epochs"]:
            if e.get("stop_reason") == "greedy":
                continue
            ep[key].append(e)
    keys = sorted(runs, key=lambda k: (k[0], k[1]))
    lines = ["# Pilot ngân sách fixed-time", "", f"Ngưỡng vòng: {threshold}. Số vòng = vòng tìm kiếm thực sự (`search_iterations`) mỗi lần họp; số vòng, P10/P50/P90 và "
             "phân đoạn tính trên các lần họp KHÔNG dừng sớm (dừng sớm = hết yêu cầu gỡ được, báo ở cột riêng).", "",
             "| Phương pháp | τ (s) | Lần họp | Vòng TB | P10 | P50 | P90 | Đạt ≥ ngưỡng (không dừng sớm) | Dừng sớm | Phân đoạn ALNS TB | "
             "Lần họp chưa xong phân đoạn đầu | Vượt ngân sách: lần (> 1 ms) / TB / max (ms) | Khởi tạo TB (ms) | Tìm kiếm TB (ms) | Bộ mô phỏng TB (ms) |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    share = {}
    for k in keys:
        es = ep[k]
        normal = [e for e in es if e["stop_reason"] != "no_destroy"]
        # Thống kê số vòng và phân đoạn trên các lần họp không dừng sớm (lần họp dừng sớm vì hết yêu cầu gỡ được báo riêng).
        its = [e.get("search_iterations", e["iterations"]) for e in normal] or [0]
        # Không có lần họp không dừng sớm nào thì tỉ lệ không tính được (None), không coi là 0%.
        reach = (sum(e.get("search_iterations", e["iterations"]) >= threshold for e in normal) / len(normal)) if normal else None
        share[k] = reach
        early = 1 - len(normal) / max(1, len(es))
        segs = [e.get("alns_segments", 0) for e in normal] or [0]
        no_seg = sum(s == 0 for s in segs) / max(1, len(segs))
        over = [e["seconds"] - k[1] for e in es if e["seconds"] > k[1]]
        over1 = sum(x > 1e-3 for x in over)
        init = [e.get("init_seconds", 0.0) for e in es]
        search = [e["seconds"] - e.get("init_seconds", 0.0) for e in es]
        sim = [e.get("sim_seconds", 0.0) for e in es]
        alns = "ALNS" in k[0]
        lines.append(f"| {k[0]} | {k[1]} | {len(es)} | {statistics.mean(its):.0f} | {pct(its, .1):.0f} | {pct(its, .5):.0f} | {pct(its, .9):.0f} | "
                     f"{'—' if reach is None else f'{100 * reach:.1f}%'} | {100 * early:.1f}% | {statistics.mean(segs):.2f}" if alns else
                     f"| {k[0]} | {k[1]} | {len(es)} | {statistics.mean(its):.0f} | {pct(its, .1):.0f} | {pct(its, .5):.0f} | {pct(its, .9):.0f} | "
                     f"{'—' if reach is None else f'{100 * reach:.1f}%'} | {100 * early:.1f}% | —")
        lines[-1] += (f" | {100 * no_seg:.1f}%" if alns else " | —") + \
            f" | {len(over)} ({over1}) / {1000 * statistics.mean(over) if over else 0:.2f} / {1000 * max(over) if over else 0:.2f} | " \
            f"{1000 * statistics.mean(init):.1f} | {1000 * statistics.mean(search):.1f} | {1000 * statistics.mean(sim):.1f} |"
    full = sorted([(k[1], share[k]) for k in keys if k[0] == "Full CP-HLNS"])
    issues = []
    missing = [t for t, s in full if s is None]
    if not full:
        issues.append("không có kết quả Full CP-HLNS")
    if missing:
        issues.append(f"không có lần họp không dừng sớm nào để tính tỉ lệ ở τ = {', '.join(map(str, missing))}")
    valid = [(t, s) for t, s in full if s is not None]
    standard = next((t for t, s in valid if s >= 0.90), None)
    short = max((t for t, s in valid if s < 0.50), default=None)
    if standard is None:
        issues.append("Standard: không mức nào đạt 90%")
    if short is None:
        issues.append("Short: mọi mức đều có ≥ 50% lần họp đạt ngưỡng")
    if standard is not None and short is not None and not short < standard:
        issues.append(f"Short ({short}) không nhỏ hơn Standard ({standard})")
    lines += ["", "## Chọn ngân sách (quy tắc định trước, chỉ dựa trên số vòng của Full CP-HLNS)", "",
              "| τ (s) | Tỉ lệ lần họp không dừng sớm đạt ≥ ngưỡng |", "|---|---|"]
    lines += [f"| {t} | {'không tính được' if s is None else f'{100 * s:.1f}%'} |" for t, s in full]
    if issues:
        lines += ["", "**KHÔNG CHỐT NGÂN SÁCH** — cần thống nhất cách xử lý trước khi đi tiếp:"] + [f"- {x}" for x in issues]
        lines += [f"- (tham khảo) Standard theo quy tắc: {standard}; Short theo quy tắc: {short}", ""]
    else:
        lines += ["", f"- **Standard budget:** {standard} s mỗi lần họp", f"- **Short budget:** {short} s mỗi lần họp", ""]
    # Lợi nhuận: tính sau, không tham gia quy tắc chọn.
    prof = defaultdict(list)
    for k in keys:
        for r in runs[k]:
            prof[(k, r["instance"])].append(float(r["profit"]))
    insts = sorted({i for (_, i) in prof})
    mean = {kk: statistics.mean(v) for kk, v in prof.items()}
    best = {i: max(mean[(k, i)] for k in keys if (k, i) in mean) for i in insts}
    lines += ["## Lợi nhuận (chỉ để tham khảo; không dùng để chọn ngân sách)", "", "| Phương pháp | τ (s) | Lợi nhuận TB | MeanRPD (%) |", "|---|---|---|---|"]
    for k in keys:
        lines.append(f"| {k[0]} | {k[1]} | {statistics.mean(mean[(k, i)] for i in insts):.1f} | "
                     f"{statistics.mean((best[i] - mean[(k, i)]) / max(1.0, abs(best[i])) * 100 for i in insts):.3f} |")
    open(out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) == 4 else 1000))
