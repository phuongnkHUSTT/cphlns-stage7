#!/usr/bin/env python3
"""Stage 6 (đặc tả Stage 6 v1.0, Mục 7.3): đo chi phí thời gian của bộ đếm Stage 6 so với bản dịch Stage 5 đóng băng.

Dùng:  python3 scripts/stage6_overhead.py <vrp_stage5_dong_bang> <vrp_stage6> <thư_mục_ra> [--reps 5] [--iters 300] [--ft-seeds 1]
                                           [--threshold 2.0] [--skip-ft]

Phần A — fixed-iteration (tiêu chí nghiệm thu): 6 instance pilot × hai thuật toán gốc (V0 ALNS-DAOB, V5 CP-HLNS; cấu hình Stage 5)
× seed 1 × `reps` lần lặp, mỗi lần chạy CẢ HAI bản dịch trên cùng runner, cùng seed, cùng số vòng; thứ tự xen kẽ ABBA (lần lặp lẻ:
đóng băng trước; chẵn: Stage 6 trước) để triệt xu hướng nhiệt / tần số. Thời gian = tổng thời gian tìm kiếm trong mọi epoch
(`search_seconds` của summary, không gồm khởi động tiến trình và ghi tệp). Lời giải hai bản phải trùng (đã kiểm ở hồi quy; ở đây kiểm
lại số vòng và lợi nhuận). Overhead của mỗi (thuật toán) = tổng thời gian Stage 6 / tổng thời gian đóng băng − 1 trên mọi cặp; kèm
trung vị của tỉ số từng cặp. ĐẠT khi overhead tổng của CẢ HAI thuật toán ≤ `threshold` % (mặc định 2 %).

Phần B — fixed-time (chỉ báo cáo, không có ngưỡng): 6 pilot × V0, V5 × `ft-seeds`, τ = 1,0 s, hai bản dịch xen kẽ; báo số vòng
mỗi epoch thực hiện được của từng bản và tỉ lệ chênh.

Ghi <thư_mục_ra>/stage6_overhead.json và .md; thoát 1 nếu phần A không đạt.

Quy tắc đo lại (Stage 7 v1.2, chốt trước): lần đo đầu 5 lần lặp. Nếu KHÔNG ĐẠT, được đo thêm ĐÚNG MỘT lần, 10 lần lặp, cùng runner,
bằng `--pool <stage6_overhead.json của lần đầu> --reps 10`; kết luận tính trên MỌI cặp của hai lần gộp lại (15 lần lặp), không
chọn lần đo thuận lợi hơn. `--pool` từ chối nếu lần đầu đã đạt, đã là lần gộp, khác bản dịch, khác số vòng hoặc khác ngưỡng. Mọi
log (cả lần không đạt) được giữ và báo cáo.
"""
import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stage6_regress import COMMON, METHODS, PILOTS, ROOT  # noqa: E402


def run(binary, inst, margs, budget, seed):
    cmd = [binary, "--run", inst] + margs + COMMON + budget + [f"seed={seed}"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"LỖI chạy: {' '.join(cmd)}\n{r.stderr[-500:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("frozen")
    ap.add_argument("new")
    ap.add_argument("out")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--iters", type=int, default=300)
    ap.add_argument("--ft-seeds", default="1")
    ap.add_argument("--threshold", type=float, default=2.0)
    ap.add_argument("--skip-ft", action="store_true")
    ap.add_argument("--pool", default="", help="stage6_overhead.json của lần đo đầu KHÔNG ĐẠT (đo lại một lần, gộp mọi cặp)")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    bins = {"frozen": a.frozen, "new": a.new}
    prior = None
    if a.pool:
        prior = json.load(open(a.pool))
        why = [m for m, bad in (("lần đầu đã ĐẠT, không đo lại", prior.get("pass")),
                                ("lần đầu đã là lần gộp; chỉ được đo lại một lần", prior.get("pooled_from")),
                                ("khác bản dịch", (prior["frozen_vrp_sha256"], prior["new_vrp_sha256"]) != (sha(a.frozen), sha(a.new))),
                                ("khác số vòng", prior["iters"] != a.iters), ("khác ngưỡng", prior["threshold_pct"] != a.threshold)) if bad]
        if why:
            raise SystemExit(f"LỖI --pool: {'; '.join(why)}")
    insts = {f: os.path.join(ROOT, "dataset", "pilot_v3", f"{f}_s1_d60_P1_t2_d2_e300_c0.4_L1800.json") for f in PILOTS}

    # Phần A
    pairs = list(prior["pairs"]) if prior else []
    off = prior["reps"] if prior else 0
    for rep in range(off + 1, off + a.reps + 1):
        order = ["frozen", "new"] if rep % 2 else ["new", "frozen"]
        for fam, inst in insts.items():
            for label, margs in METHODS.items():
                t = {}
                for tag in order:
                    s = run(bins[tag], inst, margs, [f"iters={a.iters}"], 1)
                    t[tag] = s
                if (t["frozen"]["iterations"], t["frozen"]["profit"]) != (t["new"]["iterations"], t["new"]["profit"]):
                    raise SystemExit(f"LỖI: {label} {fam}: hai bản dịch khác lời giải ở fixed-iteration (xem hồi quy)")
                pairs.append({"rep": rep, "order": order[0], "config": label, "instance": fam,
                              "frozen_s": t["frozen"]["search_seconds"], "new_s": t["new"]["search_seconds"]})
                print(f"A rep {rep} {label:10s} {fam:6s}: đóng băng {t['frozen']['search_seconds']:.3f} s, "
                      f"Stage 6 {t['new']['search_seconds']:.3f} s", flush=True)
    def summarize(ps_all):
        out = {}
        for label in METHODS:
            ps = [p for p in ps_all if p["config"] == label]
            tf, tn = sum(p["frozen_s"] for p in ps), sum(p["new_s"] for p in ps)
            out[label] = {"pairs": len(ps), "overhead_pct": 100 * (tn / tf - 1)}
        return out

    summary_a = {}
    for label in METHODS:
        ps = [p for p in pairs if p["config"] == label]
        tf, tn = sum(p["frozen_s"] for p in ps), sum(p["new_s"] for p in ps)
        ratios = [p["new_s"] / p["frozen_s"] - 1 for p in ps if p["frozen_s"] > 0]
        summary_a[label] = {"pairs": len(ps), "frozen_total_s": tf, "new_total_s": tn, "overhead_pct": 100 * (tn / tf - 1),
                            "median_pair_overhead_pct": 100 * statistics.median(ratios),
                            "q1_pair_overhead_pct": 100 * statistics.quantiles(ratios, n=4)[0],
                            "q3_pair_overhead_pct": 100 * statistics.quantiles(ratios, n=4)[2]}
    ok = all(v["overhead_pct"] <= a.threshold for v in summary_a.values())

    # Phần B
    ft = []
    if not a.skip_ft:
        for seed in [int(s) for s in a.ft_seeds.split(",")]:
            for k, (fam, inst) in enumerate(insts.items()):
                for label, margs in METHODS.items():
                    order = ["frozen", "new"] if k % 2 == 0 else ["new", "frozen"]
                    res = {tag: run(bins[tag], inst, margs, ["time=1.0"], seed) for tag in order}
                    row = {"config": label, "instance": fam, "seed": seed}
                    for tag in ("frozen", "new"):
                        row[f"{tag}_iter_per_epoch"] = res[tag]["iterations"] / max(1, res[tag]["epochs"])
                        row[f"{tag}_profit"] = res[tag]["profit"]
                    ft.append(row)
                    print(f"B {label:10s} {fam:6s} s{seed}: vòng/epoch đóng băng {row['frozen_iter_per_epoch']:.1f}, "
                          f"Stage 6 {row['new_iter_per_epoch']:.1f}", flush=True)
    summary_b = {}
    for label in METHODS:
        rs = [r for r in ft if r["config"] == label]
        if rs:
            f, n = sum(r["frozen_iter_per_epoch"] for r in rs), sum(r["new_iter_per_epoch"] for r in rs)
            summary_b[label] = {"runs": len(rs), "frozen_iter_per_epoch": f / len(rs), "new_iter_per_epoch": n / len(rs),
                                "change_pct": 100 * (n / f - 1)}

    rounds = []
    if prior:
        rounds.append({"reps": prior["reps"], "pass": prior["pass"], "fixed_iteration": summarize(prior["pairs"])})
        new_pairs = [p for p in pairs if p["rep"] > off]
        sub = summarize(new_pairs)
        rounds.append({"reps": a.reps, "pass": all(v["overhead_pct"] <= a.threshold for v in sub.values()), "fixed_iteration": sub})
    res = {"frozen_vrp_sha256": sha(a.frozen), "new_vrp_sha256": sha(a.new), "threshold_pct": a.threshold, "reps": off + a.reps,
           "pooled_from": a.pool or None, "rounds": rounds,
           "iters": a.iters, "cpu": open("/proc/cpuinfo").read().split("model name")[1].split("\n")[0].strip("\t: ")
           if os.path.exists("/proc/cpuinfo") else "", "fixed_iteration": summary_a, "fixed_time": summary_b, "pass": ok,
           "pairs": pairs, "fixed_time_runs": ft}
    json.dump(res, open(os.path.join(a.out, "stage6_overhead.json"), "w"), indent=1, ensure_ascii=False)
    L = ["# Đo overhead bộ đếm Stage 6", "", f"Máy: {res['cpu']}", f"Bản đóng băng: `{res['frozen_vrp_sha256']}`",
         f"Bản Stage 6: `{res['new_vrp_sha256']}`", "",
         f"## A. Fixed-iteration ({a.iters} vòng/epoch, 6 pilot × seed 1 × {off + a.reps} lần lặp"
         f"{f' GỘP: {off} lần đầu (KHÔNG ĐẠT) + {a.reps} lần đo lại' if prior else ''}, xen kẽ ABBA) — ngưỡng {a.threshold:g} %", "",
         "| Thuật toán | Số cặp | Tổng đóng băng (s) | Tổng Stage 6 (s) | Overhead tổng | Trung vị từng cặp | Q1–Q3 | Kết luận |",
         "|---|---|---|---|---|---|---|---|"]
    for k, v in summary_a.items():
        L.append(f"| {k} | {v['pairs']} | {v['frozen_total_s']:.2f} | {v['new_total_s']:.2f} | {v['overhead_pct']:+.2f} % | "
                 f"{v['median_pair_overhead_pct']:+.2f} % | {v['q1_pair_overhead_pct']:+.2f} … {v['q3_pair_overhead_pct']:+.2f} % | "
                 f"{'ĐẠT' if v['overhead_pct'] <= a.threshold else 'KHÔNG ĐẠT'} |")
    if rounds:
        L += ["", "Từng lần đo (báo cáo đủ; kết luận theo dòng gộp ở bảng trên):", "", "| Lần | Lần lặp | " + " | ".join(METHODS) + " | Kết luận lần đó |",
              "|---|---|" + "---|" * len(METHODS) + "---|"]
        for k, r in enumerate(rounds, 1):
            L.append(f"| {k} | {r['reps']} | " + " | ".join(f"{r['fixed_iteration'][m]['overhead_pct']:+.2f} %" for m in METHODS)
                     + f" | {'ĐẠT' if r['pass'] else 'KHÔNG ĐẠT'} |")
    if summary_b:
        L += ["", "## B. Fixed-time (τ = 1,0 s; chỉ báo cáo)", "", "| Thuật toán | Số lần | Vòng/epoch đóng băng | Vòng/epoch Stage 6 | Chênh |",
              "|---|---|---|---|---|"]
        for k, v in summary_b.items():
            L.append(f"| {k} | {v['runs']} | {v['frozen_iter_per_epoch']:.1f} | {v['new_iter_per_epoch']:.1f} | {v['change_pct']:+.2f} % |")
    L += ["", f"**Kết luận phần A: {'ĐẠT' if ok else 'KHÔNG ĐẠT'}**"]
    open(os.path.join(a.out, "stage6_overhead.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
