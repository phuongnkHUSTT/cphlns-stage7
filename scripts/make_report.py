#!/usr/bin/env python3
"""A8: sinh bảng thống kê từ thư mục kết quả của run_scenario.py (không tính tay).

Dùng:  python3 scripts/make_report.py results/<tên_kịch_bản>

Ghi vào thư mục đó:
  report.md                  tóm tắt (trạng thái, RPD, kiểm định, thời gian, bộ đếm PAR/JCAR)
  table_instance_means.csv   lợi nhuận trung bình theo seed cho từng (cấu hình, phương pháp, instance)
  table_rpd.csv              MeanRPD theo (cấu hình, phương pháp)
  table_wilcoxon.csv         kiểm định Wilcoxon ghép cặp giữa các phương pháp (trong từng cấu hình)
  table_wilcoxon_configs.csv kiểm định Wilcoxon ghép cặp giữa các cấu hình của cùng một phương pháp (mọi cặp cấu hình)

Quy tắc:
  * Nếu có lần chạy không ở trạng thái `ok`, báo cáo ghi rõ "KHÔNG DÙNG ĐỂ CÔNG BỐ", nêu tỉ lệ lỗi, và mọi bảng
    chỉ để chẩn đoán. Không lấy trung bình trên các lần chạy còn lại để công bố.
  * RPD theo Experiment.pdf: best_s = lợi nhuận trung bình (theo seed) tốt nhất trên instance s trong mọi (cấu hình,
    phương pháp); RPD = (best_s − P) / max{1, best_s} × 100.
  * Wilcoxon: lấy trung bình theo seed trên mỗi instance trước, rồi kiểm định ghép cặp trên tập instance (không coi
    các seed là instance độc lập). Giá trị p hai phía tính chính xác (có hiệu chỉnh hạng bằng nhau, bỏ cặp chênh 0).
"""
import csv
import itertools
import math
import os
import statistics
import sys
from collections import defaultdict


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def wilcoxon_exact(diffs):
    """Wilcoxon signed-rank hai phía, phân phối chính xác (quy hoạch động trên tổng hạng nhân đôi). Trả (W+, n, p)."""
    d = [x for x in diffs if x != 0]
    n = len(d)
    if n == 0:
        return 0.0, 0, 1.0
    order = sorted(range(n), key=lambda i: abs(d[i]))
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(d[order[j + 1]]) == abs(d[order[i]]):
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    r2 = [int(round(2 * r)) for r in ranks]
    w_plus2 = sum(r2[i] for i in range(n) if d[i] > 0)
    total = sum(r2)
    dist = {0: 1}
    for r in r2:
        nxt = defaultdict(int)
        for s, c in dist.items():
            nxt[s] += c
            nxt[s + r] += c
        dist = nxt
    count = 2 ** n
    lo = sum(c for s, c in dist.items() if s <= w_plus2) / count
    hi = sum(c for s, c in dist.items() if s >= w_plus2) / count
    return w_plus2 / 2, n, min(1.0, 2 * min(lo, hi))


def main(out_dir):
    path = os.path.join(out_dir, "results.csv")
    rows = list(csv.DictReader(open(path)))
    if not rows:
        print("results.csv rỗng")
        return 1
    lines = [f"# Báo cáo kịch bản {rows[0]['scenario']}", ""]
    status = defaultdict(lambda: defaultdict(int))
    for r in rows:
        status[(r["config"], r["method"])][r["status"]] += 1
    bad = [r for r in rows if r["status"] != "ok"]
    if bad:
        lines += [f"**KHÔNG DÙNG ĐỂ CÔNG BỐ:** {len(bad)}/{len(rows)} lần chạy không ở trạng thái `ok` "
                  f"({100 * len(bad) / len(rows):.1f}%). Phải tìm nguyên nhân, sửa và chạy lại; các bảng dưới chỉ để chẩn đoán.", ""]
    lines += ["## Trạng thái các lần chạy", "", "| Cấu hình | Phương pháp | " + " | ".join(sorted({r["status"] for r in rows})) + " |",
              "|---|---|" + "---|" * len({r["status"] for r in rows})]
    sts = sorted({r["status"] for r in rows})
    for (cfg, m), c in sorted(status.items()):
        lines.append(f"| {cfg} | {m} | " + " | ".join(str(c.get(s, 0)) for s in sts) + " |")
    lines.append("")

    ok = [r for r in rows if r["status"] == "ok"]
    by = defaultdict(list)
    for r in ok:
        by[(r["config"], r["method"], r["instance"])].append(fnum(r["profit"]))
    means = {k: statistics.mean(v) for k, v in by.items()}
    with open(os.path.join(out_dir, "table_instance_means.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["config", "method", "instance", "n_seeds", "mean_profit", "sd_profit"])
        for k, v in sorted(by.items()):
            w.writerow([*k, len(v), f"{statistics.mean(v):.6f}", f"{statistics.stdev(v):.6f}" if len(v) > 1 else ""])

    instances = sorted({k[2] for k in means})
    combos = sorted({(k[0], k[1]) for k in means})
    best = {s: max(means[(c, m, s)] for c, m in combos if (c, m, s) in means) for s in instances}
    rpd = {}
    for c, m in combos:
        vals = [(best[s] - means[(c, m, s)]) / max(1.0, best[s]) * 100 for s in instances if (c, m, s) in means]
        complete = len(vals) == len(instances)
        rpd[(c, m)] = (statistics.mean(vals) if vals else math.nan, complete)
    with open(os.path.join(out_dir, "table_rpd.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["config", "method", "mean_rpd_pct", "all_instances_ok"])
        for (c, m), (v, complete) in sorted(rpd.items()):
            w.writerow([c, m, f"{v:.4f}", complete])
    lines += ["## MeanRPD (%) theo cấu hình và phương pháp", "", "| Cấu hình | Phương pháp | MeanRPD (%) |", "|---|---|---|"]
    for (c, m), (v, complete) in sorted(rpd.items(), key=lambda kv: kv[1][0]):
        lines.append(f"| {c} | {m} | {v:.3f}{'' if complete else ' (thiếu instance)'} |")
    lines.append("")

    # Bảng chéo khi kịch bản quét hai tham số (Bảng 1: γ x n_JCAR, Bảng 2: n_anc x K).
    cfg_params = defaultdict(dict)
    for r in rows:
        for k, v in r.items():
            if k.startswith("cfg_") and v not in ("", None):
                cfg_params[r["config"]][k[4:]] = v
    varying = [k for k in sorted({k for p in cfg_params.values() for k in p}) if len({p.get(k) for p in cfg_params.values()}) > 1]
    methods = sorted({m for _, m in combos})
    if len(varying) == 2:
        a, b = varying
        av = sorted({p[a] for p in cfg_params.values()}, key=fnum)
        bv = sorted({p[b] for p in cfg_params.values()}, key=fnum)
        for m in methods:
            lines += [f"## Bảng chéo MeanRPD (%): {a} × {b} ({m})", "", f"| {a} \\ {b} | " + " | ".join(bv) + " | TB hàng |", "|---" * (len(bv) + 2) + "|"]
            col = defaultdict(list)
            for x in av:
                cells = []
                for y in bv:
                    cfg = next((c for c, p in cfg_params.items() if p.get(a) == x and p.get(b) == y), None)
                    v = rpd.get((cfg, m), (math.nan, False))[0]
                    cells.append(v)
                    col[y].append(v)
                lines.append(f"| {x} | " + " | ".join(f"{v:.3f}" for v in cells) + f" | {statistics.mean(cells):.3f} |")
            lines.append("| TB cột | " + " | ".join(f"{statistics.mean(col[y]):.3f}" for y in bv) + " | |")
            lines.append("")

    # Wilcoxon ghép cặp giữa các phương pháp, trong từng cấu hình, trên trung bình theo seed của mỗi instance.
    lines += ["## Kiểm định Wilcoxon ghép cặp (trên trung bình theo seed của mỗi instance)", "",
              "| Cấu hình | A | B | n instance | A thắng / hoà / thua | W+ | p hai phía |", "|---|---|---|---|---|---|---|"]
    with open(os.path.join(out_dir, "table_wilcoxon.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["config", "method_a", "method_b", "n_instances", "wins_a", "ties", "losses_a", "w_plus", "p_two_sided"])
        for c in sorted({c for c, _ in combos}):
            for ma, mb in itertools.combinations(methods, 2):
                common = [s for s in instances if (c, ma, s) in means and (c, mb, s) in means]
                diffs = [means[(c, ma, s)] - means[(c, mb, s)] for s in common]
                if not diffs:
                    continue
                wp, n, p = wilcoxon_exact(diffs)
                wins, ties = sum(d > 0 for d in diffs), sum(d == 0 for d in diffs)
                w.writerow([c, ma, mb, len(common), wins, ties, len(diffs) - wins - ties, wp, f"{p:.6f}"])
                lines.append(f"| {c} | {ma} | {mb} | {len(common)} | {wins} / {ties} / {len(diffs) - wins - ties} | {wp:g} | {p:.4f} |")
    # Wilcoxon giữa các cấu hình của cùng một phương pháp (đánh giá biến thể, ablation). Cấu hình tham chiếu = cấu hình đầu tiên
    # trong kịch bản; báo cáo so mọi cấu hình với nó, CSV chứa mọi cặp cấu hình.
    cfg_order = list(dict.fromkeys(r["config"] for r in rows))
    if len(cfg_order) > 1:
        ref = cfg_order[0]
        lines += ["", f"## Kiểm định Wilcoxon giữa các cấu hình (so với `{ref}`, trên trung bình theo seed của mỗi instance)", "",
                  "| Phương pháp | Cấu hình | n instance | chênh TB (%) | thắng / hoà / thua so với tham chiếu | p hai phía |", "|---|---|---|---|---|---|"]
        with open(os.path.join(out_dir, "table_wilcoxon_configs.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["method", "config_a", "config_b", "n_instances", "mean_rel_diff_pct", "wins_a", "ties", "losses_a", "w_plus", "p_two_sided"])
            for m in methods:
                for ca, cb in itertools.combinations(cfg_order, 2):
                    common = [s for s in instances if (ca, m, s) in means and (cb, m, s) in means]
                    if not common:
                        continue
                    diffs = [means[(cb, m, s)] - means[(ca, m, s)] for s in common]
                    rel = statistics.mean((means[(cb, m, s)] - means[(ca, m, s)]) / max(1.0, abs(means[(ca, m, s)])) * 100 for s in common)
                    wp, n, p = wilcoxon_exact(diffs)
                    wins, ties = sum(d > 0 for d in diffs), sum(d == 0 for d in diffs)
                    w.writerow([m, ca, cb, len(common), f"{rel:.4f}", wins, ties, len(diffs) - wins - ties, wp, f"{p:.6f}"])
                    if ca == ref:
                        lines.append(f"| {m} | {cb} | {len(common)} | {rel:+.3f} | {wins} / {ties} / {len(diffs) - wins - ties} | {p:.4f} |")
        lines.append("")
        lines.append("Chênh TB và thắng/hoà/thua tính cho cấu hình ở cột thứ hai so với tham chiếu. Mọi cặp cấu hình: table_wilcoxon_configs.csv.")
    if len(instances) < 10:
        lines += ["", f"Chỉ có {len(instances)} instance: kiểm định chỉ mang tính tham khảo (với 6 instance, p hai phía nhỏ nhất đạt được là 0,031)."]
    lines.append("")

    # Thời gian và lý do dừng.
    lines += ["## Thời gian và ngân sách", "",
              "| Cấu hình | Phương pháp | vòng/lần họp TB | dừng: hết vòng / hết giờ / hết phá huỷ | giây/lần họp TB | P95 | max | vượt ngân sách max (s) | số lần họp bị vượt |",
              "|---|---|---|---|---|---|---|---|---|"]
    for c, m in combos:
        rs = [r for r in ok if r["config"] == c and r["method"] == m]
        it = sum(fnum(r["iterations"]) for r in rs) / max(1, sum(fnum(r["epochs"]) for r in rs))
        stops = [sum(int(fnum(r.get(k, 0)) or 0) for r in rs) for k in ("stop_iterations", "stop_time", "stop_no_destroy")]
        lines.append(f"| {c} | {m} | {it:.1f} | {stops[0]} / {stops[1]} / {stops[2]} | "
                     f"{statistics.mean(fnum(r['epoch_sec_mean']) for r in rs):.4f} | {max(fnum(r['epoch_sec_p95']) for r in rs):.4f} | "
                     f"{max(fnum(r['epoch_sec_max']) for r in rs):.4f} | {max(fnum(r.get('overrun_max', 0)) for r in rs):.6f} | "
                     f"{sum(int(fnum(r.get('overrun_epochs', 0)) or 0) for r in rs)} |")
    lines.append("")

    # Bộ đếm PAR-SP-R và JCAR (tổng trên mọi lần chạy ok).
    keys = ["pair_accepted", "pair_econ_accepted", "pair_feas_accepted", "jcar", "jcar_success", "jcar_accepted", "jcar_new_gain", "jcar_best", "jcar_rollback",
            "jcar_target_inserted", "jcar_target_kept", "jcar_target_accepted", "jcar_pair_insertions", "jcar_net_served", "jcar_net_served_accepted",
            "jcar_profit_gain_accepted", "jcar_seconds"]
    lines += ["## Bộ đếm PAR-SP-R và JCAR (trung bình mỗi lần chạy)", "",
              "| Cấu hình | Phương pháp | " + " | ".join(keys) + " |", "|---|---|" + "---|" * len(keys)]
    for c, m in combos:
        rs = [r for r in ok if r["config"] == c and r["method"] == m]
        lines.append(f"| {c} | {m} | " + " | ".join(f"{statistics.mean(fnum(r.get(k, 0)) for r in rs):.2f}" for k in keys) + " |")
    lines.append("")
    lines.append("Cộng hưởng kinh tế (econ): cả hai đơn chèn riêng khả thi nhưng lỗ. Mở khả thi (feas): ít nhất một đơn không có vị trí chèn riêng khả thi.")
    lines.append("jcar_target_inserted: số lần gọi mà đơn mục tiêu từng được chèn; _kept: JCAR trả lời giải có đơn mục tiêu; _accepted: ứng viên có đơn mục tiêu được SA chấp nhận; "
                 "jcar_pair_insertions: số lần chèn cặp trong JCAR; jcar_net_served(_accepted): thay đổi ròng số đơn phục vụ; jcar_profit_gain_accepted: tổng thay đổi lợi nhuận của ứng viên JCAR được chấp nhận; jcar_seconds: thời gian trong JCAR.")

    # rc6: phương thức phục vụ, tái phân công cam kết (giữa kế hoạch công bố / so với lúc nhận / trong tìm kiếm), JCAR M1–M4, PAR.
    keys6 = ["served_truck", "served_drone", "plan_reassign_vehicle", "plan_truck_to_drone", "plan_drone_to_truck",
             "final_reassign_vehicle", "final_truck_to_drone", "final_drone_to_truck",
             "search_reassign_vehicle", "search_truck_to_drone", "search_drone_to_truck",
             "jcar_dead_end", "jcar_reassign_vehicle", "jcar_reassign_mode", "par_pair_evals", "par_pair_insertions",
             "exp_trials", "exp_success", "exp_accepted"]
    if ok and all(k in ok[0] for k in keys6):
        lines += ["## Bộ đếm rc6 (trung bình mỗi lần chạy)", "",
                  "| Cấu hình | Phương pháp | policy | jcar_mode | " + " | ".join(keys6) + " |", "|---|---|---|---|" + "---|" * len(keys6)]
        for c, m in combos:
            rs = [r for r in ok if r["config"] == c and r["method"] == m]
            lines.append(f"| {c} | {m} | {rs[0].get('policy', '')} | {rs[0].get('jcar_mode', '')} | "
                         + " | ".join(f"{statistics.mean(fnum(r.get(k, 0)) for r in rs):.2f}" for k in keys6) + " |")
        lines.append("")
        lines.append("plan_*: tái phân công thực sự giữa hai kế hoạch công bố liên tiếp (cộng dồn theo epoch); final_*: kế hoạch cuối so với "
                     "phương tiện được gán lúc nhận (số cam kết); search_*: trong tìm kiếm, ở mỗi ứng viên được SA chấp nhận (cộng dồn); "
                     "vehicle = đổi xe cùng loại, truck_to_drone / drone_to_truck = đổi phương thức. jcar_dead_end: lần gọi JCAR bị huỷ vì cam kết "
                     "hết chỗ. par_pair_evals / par_pair_insertions: cặp được đánh giá / được chèn trong PAR (mọi lời giải trung gian). "
                     "exp_*: PAR-S-EXP (lần chèn thử, lần giữ lại, đơn được nhận trong kế hoạch công bố nhờ chèn thử).")
        lines.append("")

    open(os.path.join(out_dir, "report.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
