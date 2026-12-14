#!/usr/bin/env python3
"""Stage 5: bảng kết quả (đặc tả Stage 5 v1.1.2, Mục 7), viết và kiểm thử TRƯỚC khi mở tập benchmark.

Dùng:  python3 scripts/stage5_report.py <kết_quả_std> <kết_quả_short> <kết_quả_greedy> [tệp_ra.md]

Chế độ (production/smoke) đọc từ `stage5_mode` trong scenario.toml đã lưu cùng kết quả; KHÔNG có tuỳ chọn ép chế độ.
  - Mỗi thư mục phải PASS verify_results.py với đúng kịch bản tương ứng (scenarios/stage5/ hoặc scenarios/stage5_smoke/), và cả ba
    thư mục cùng một chế độ.
  - production: đúng 30 instance benchmark của manifest gốc, seed 1–10, đủ 2.100 + 1.800 + 30 = 3.930 lần chạy; thiếu là dừng.
  - smoke: mọi tiêu đề gắn nhãn "SMOKE — KHÔNG PHẢI KẾT QUẢ CHÍNH THỨC"; không bao giờ ra bảng chính thức từ dữ liệu smoke.
Thống kê (chốt trước khi mở test): đơn vị là trung bình theo seed của từng instance; so sánh ghép cặp trên các instance.
  - Kiểm định chính: Wilcoxon hai phía (scipy, zero_method="wilcox") trên chênh lệch TƯƠNG ĐỐI d_i = (P̄_A,i − P̄_B,i) / P̄_B,i;
    Holm trong từng họ giả thuyết định trước. Lợi nhuận trung bình của phương pháp mốc B phải dương ở mọi instance (không thì dừng).
  - Phân tích độ nhạy (Phụ lục A): cùng các họ, Wilcoxon trên chênh lệch TUYỆT ĐỐI P̄_A,i − P̄_B,i; không đổi kết luận chính.
  - Thắng/hoà/thua theo dấu của d_i, dung sai 1e-9. Không có bước chọn hay tinh chỉnh nào dựa trên kết quả.
  - Môi trường: scipy 1.14.1 (ghim; bảng production từ chối phiên bản khác vì p-value khi có hoà/0 phụ thuộc phiên bản).
Lưu ý diễn giải: Short và Standard dùng cấu hình ALNS hiệu chỉnh riêng cho từng ngân sách; chênh lệch giữa hai mức ngân sách KHÔNG
phải tác dụng thuần của việc kéo dài thời gian tính.
"""
import contextlib
import csv
import io
import math
import os
import statistics as st
import sys
import tomllib
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402
import stage5  # noqa: E402
import verify_results  # noqa: E402

TOL = 1e-9
# Môi trường tính thống kê đóng băng (cùng bản cài trong workflow): kết quả Wilcoxon khi có hoà/0 phụ thuộc phiên bản scipy.
SCIPY_PIN = "1.14.1"
CLASSES = ("C1", "C2", "R1", "R2", "RC1", "RC2")
SMOKE = "SMOKE — KHÔNG PHẢI KẾT QUẢ CHÍNH THỨC"
BUDGET_NAME = {"std": "Standard (1,0 s)", "short": "Short (0,2 s)"}


class ReportError(Exception):
    pass


def num(r, col):
    v = r.get(col, "")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ReportError(f"{r.get('config')}/{os.path.basename(r.get('instance', ''))}/s{r.get('seed')}: cột {col} = {v!r} thiếu hoặc sai định dạng")
    if not math.isfinite(x):
        raise ReportError(f"cột {col} không hữu hạn")
    return x


def wilcoxon_p(d):
    from scipy.stats import wilcoxon
    if all(abs(x) <= TOL for x in d):
        return 1.0
    return float(wilcoxon(d, zero_method="wilcox").pvalue)


def holm(ps):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    adj, run = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - rank) * ps[i]))
        adj[i] = run
    return adj


def mode_of(res_dir):
    p = os.path.join(res_dir, "scenario.toml")
    if not os.path.exists(p):
        raise ReportError(f"{res_dir}: thiếu scenario.toml")
    with open(p, "rb") as f:
        sc = tomllib.load(f)
    mode = sc.get("stage5_mode")
    if mode not in stage5.MODES:
        raise ReportError(f"{res_dir}: không phải kết quả Stage 5 v1.1.2 (stage5_mode = {mode!r})")
    return mode, sc["name"]


def load(res_dir, scenario, verify=True):
    if verify:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = verify_results.main(scenario, res_dir)
        if code != 0:
            print(buf.getvalue()[-2000:])
            raise ReportError(f"KHÔNG LẬP BẢNG: {res_dir} chưa nghiệm thu được với {os.path.relpath(scenario, rs.ROOT)}")
    with open(os.path.join(res_dir, "results.csv")) as f:
        return list(csv.DictReader(f))


def table(rows):
    """{nhãn: {instance: [dòng theo seed]}}"""
    t = defaultdict(lambda: defaultdict(list))
    for r in rows:
        t[r["config"]][r["instance"]].append(r)
    return t


def mean(t, lab, inst, col="profit"):
    return st.mean(num(r, col) for r in t[lab][inst])


def sd(t, lab, inst, col="profit"):
    xs = [num(r, col) for r in t[lab][inst]]
    return st.stdev(xs) if len(xs) > 1 else 0.0


def inst_class(path):
    name = os.path.basename(path).split("_")[0]
    for c in sorted(CLASSES, key=len, reverse=True):
        if name.startswith(c):
            return c
    return "?"


def short_name(path):
    return os.path.basename(path).split("_")[0]


def compare(t, a, b, insts, absolute=False):
    for i in insts:
        if mean(t, b, i) <= 0:
            raise ReportError(f"lợi nhuận trung bình của phương pháp mốc {b} trên {short_name(i)} không dương ({mean(t, b, i)}); dừng")
    rel = [(mean(t, a, i) - mean(t, b, i)) / mean(t, b, i) for i in insts]
    d = [mean(t, a, i) - mean(t, b, i) for i in insts] if absolute else rel
    w = sum(x > TOL for x in rel)
    z = sum(abs(x) <= TOL for x in rel)
    return {"delta": st.mean(d), "median": st.median(d), "w": w, "t": z, "l": len(d) - w - z, "p": wilcoxon_p(d), "d": d}


def fmt_cmp(name, c, padj=None, absolute=False):
    pa = f" | {padj:.4f}" if padj is not None else " | —"
    if absolute:
        return f"| {name} | {c['delta']:+,.1f} | {c['median']:+,.1f} | {c['w']}/{c['t']}/{c['l']} | {c['p']:.4f}{pa} |"
    return f"| {name} | {100 * c['delta']:+.3f}% | {100 * c['median']:+.3f}% | {c['w']}/{c['t']}/{c['l']} | {c['p']:.4f}{pa} |"


def families(T):
    """Các họ giả thuyết định trước: [(tên họ, [(tên so sánh, ngân sách, A, B)])]."""
    F = [("Bảng 1 (H-A): ALNS-DAOB vs Full, họ {Std, Short}", [(f"{BUDGET_NAME[b]}: ALNS-DAOB vs Full", b, f"DAOB_FF_{b}", f"FULL_{b}")
                                                              for b in ("std", "short")])]
    for b in ("std", "short"):
        F.append((f"Bảng 2 (RQ1), {BUDGET_NAME[b]}", [(n, b, f"DAOB_{x}_{b}", f"DAOB_{y}_{b}")
                                                     for n, x, y in (("FF vs MF", "FF", "MF"), ("FF vs VF", "FF", "VF"), ("MF vs VF", "MF", "VF"))]))
    for b in ("std", "short"):
        have = [m for m in ("M5", "M2", "M4") if f"{m}_H100_{b}" in T[b]]
        cs = [(f"ALNS-{'JCAR' if m == 'M4' else m} vs ALNS-DAOB", b, f"{m}_H100_{b}", f"DAOB_FF_{b}") for m in have]
        if "M2" in have and "M5" in have:
            cs.append(("ALNS-M2 vs ALNS-M5", b, f"M2_H100_{b}", f"M5_H100_{b}"))
        if "M2" in have and "M4" in have:
            cs.append(("ALNS-JCAR vs ALNS-M2", b, f"M4_H100_{b}", f"M2_H100_{b}"))
        if cs:
            F.append((f"Bảng 4 (ablation, thăm dò), {BUDGET_NAME[b]}", cs))
    return F


def same_commit(rows, mode, head=None):
    """Cả ba thí nghiệm cùng một commit; production: đúng commit đang lập bảng (commit đã đăng ký, không commit thêm, không sửa)."""
    revs = {r.get("git_rev") for e in rows for r in rows[e]}
    if len(revs) != 1 or None in revs or "" in revs:
        raise ReportError(f"Standard, Short và Greedy không chạy trên cùng một commit: {sorted(map(str, revs))}")
    rev = next(iter(revs))
    if mode == "production":
        import subprocess
        if head is None:
            head = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=rs.ROOT, capture_output=True, text=True).stdout.strip()
            if subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=rs.ROOT, capture_output=True, text=True).stdout.strip():
                head += "+dirty"
        if rev != head:
            raise ReportError(f"kết quả chạy trên commit {rev}, khác commit đang lập bảng {head}; lập bảng trên đúng commit production đã đăng ký")
    return rev


def run_family(T, insts, fam, absolute=False):
    res = [compare(T[b], a, c, insts, absolute) for _, b, a, c in fam]
    return list(zip(fam, res, holm([r["p"] for r in res])))


def main(std_dir, short_dir, greedy_dir, out=None, verify=True):
    modes = {mode_of(d) for d in (std_dir, short_dir, greedy_dir)}
    if len({m for m, _ in modes}) != 1:
        raise ReportError(f"ba thư mục không cùng chế độ: {sorted(modes)}")
    mode = next(iter(modes))[0]
    M = stage5.MODES[mode]
    import scipy
    if mode == "production" and scipy.__version__ != SCIPY_PIN:
        raise ReportError(f"bảng chính thức cần scipy {SCIPY_PIN} (đang có {scipy.__version__}); dùng workflow stage5 (report)")
    names = {n for _, n in modes}
    if names != {f"{M['prefix']}_{e}" for e in stage5.EXPERIMENTS}:
        raise ReportError(f"thư mục kết quả không đúng ba thí nghiệm {M['prefix']}_std/short/greedy: {sorted(names)}")
    S5 = os.path.join(rs.ROOT, M["dir"])
    rows = {"std": load(std_dir, os.path.join(S5, f"{M['prefix']}_std.toml"), verify),
            "short": load(short_dir, os.path.join(S5, f"{M['prefix']}_short.toml"), verify),
            "greedy": load(greedy_dir, os.path.join(S5, f"{M['prefix']}_greedy.toml"), verify)}
    n = {k: len(v) for k, v in rows.items()}
    if n != M["runs"]:
        raise ReportError(f"số lần chạy {n} khác thiết kế {mode} {M['runs']}")
    rev = same_commit(rows, mode)
    want = sorted(i["path"] for i in stage5.check_data(mode))
    T = {"std": table(rows["std"]), "short": table(rows["short"])}
    G = table(rows["greedy"])
    insts = sorted(T["std"]["FULL_std"])
    if insts != want or sorted(G["GREEDY"]) != want:
        raise ReportError(f"tập instance khác tập {mode} của manifest gốc")
    for b in T:
        for lab, cells in T[b].items():
            if sorted(cells) != insts:
                raise ReportError(f"{lab} không đủ đúng tập instance")
            for i, rs_ in cells.items():
                if sorted(int(r["seed"]) for r in rs_) != M["seeds"]:
                    raise ReportError(f"{lab}/{short_name(i)}: seed {sorted(int(r['seed']) for r in rs_)} khác {M['seeds']}")
    tag = f" [{SMOKE}]" if mode == "smoke" else ""
    total = sum(n.values())
    L = [f"# Stage 5: {'KẾT QUẢ CHÍNH THỨC' if mode == 'production' else SMOKE} trên {len(insts)} instance "
         f"{'benchmark' if mode == 'production' else 'calibration'}", ""]
    if mode == "smoke":
        L += [f"> **{SMOKE}.** Chạy thử tích hợp trên {len(insts)} instance calibration × {len(M['seeds'])} seed ({total} lần chạy). "
              "Chỉ dùng để nghiệm thu quy trình; mọi con số dưới đây không được trích dẫn.", ""]
    L += [f"Commit `{rev}` (chung cho Std, Short, Greedy)."]
    L += [f"Chế độ `{mode}`; {total} lần chạy (Std {n['std']}, Short {n['short']}, Greedy {n['greedy']}); bản dịch `vrp` "
          f"{stage5.FROZEN_VRP[:12]}…, checker {stage5.FROZEN_CHECKER[:12]}… (đã nghiệm thu từng thư mục); scipy {scipy.__version__}"
          + ("" if scipy.__version__ == SCIPY_PIN else f" (KHÁC bản ghim {SCIPY_PIN})") + ".",
          f"Đơn vị: trung bình {len(M['seeds'])} seed mỗi instance. Kiểm định chính: Wilcoxon hai phía trên Δ tương đối "
          "(P̄_A − P̄_B)/P̄_B, Holm trong họ; Δ tuyệt đối ở Phụ lục A (độ nhạy).",
          "Lưu ý: Short và Standard dùng cấu hình ALNS hiệu chỉnh riêng cho từng ngân sách; chênh lệch giữa hai mức không phải tác dụng "
          "thuần của thời gian tính.", ""]
    F = families(T)
    main_res = [run_family(T, insts, fam) for _, fam in F]

    # Bảng 1
    L += [f"## Bảng 1. ALNS-DAOB so với Full CP-HLNS (chính sách Fully-flexible){tag}", "",
          "| Ngân sách | Greedy-PAR | Full CP-HLNS | ALNS-DAOB | Δ trung bình | Δ trung vị | Thắng/hoà/thua | p | p (Holm) |",
          "|---|---|---|---|---|---|---|---|---|"]
    g = st.mean(mean(G, "GREEDY", i) for i in insts)
    for (_, b, a, c), r, pa in main_res[0]:
        L.append(f"| {BUDGET_NAME[b]} | {g:,.1f} | {st.mean(mean(T[b], c, i) for i in insts):,.1f} | {st.mean(mean(T[b], a, i) for i in insts):,.1f} "
                 f"| {100 * r['delta']:+.3f}% | {100 * r['median']:+.3f}% | {r['w']}/{r['t']}/{r['l']} | {r['p']:.4f} | {pa:.4f} |")

    # Bảng 2: RQ1
    L += ["", f"## Bảng 2. RQ1: giá trị của quyền tái phân công cam kết (ALNS-DAOB){tag}", "",
          "Hai nhóm số đo, ý nghĩa quản trị khác nhau: **kế hoạch** = số lần thay đổi giữa các kế hoạch công bố liên tiếp (mức độ "
          "biến động kế hoạch); **cuối** = số yêu cầu có phân công trong lời giải cuối khác phân công ban đầu (thay đổi thực tế).", ""]
    for k, b in enumerate(("std", "short")):
        t = T[b]
        L += [f"### {BUDGET_NAME[b]}", "",
              "| Chính sách | Lợi nhuận TB | Đơn nhận TB | Đổi xe (kế hoạch) | Truck→Drone (kế hoạch) | Drone→Truck (kế hoạch) "
              "| Đổi xe (cuối) | Truck→Drone (cuối) | Drone→Truck (cuối) |", "|---|---|---|---|---|---|---|---|---|"]
        for p, name in (("VF", "Vehicle-fixed"), ("MF", "Mode-fixed"), ("FF", "Fully-flexible")):
            lab = f"DAOB_{p}_{b}"
            cols = ("profit", "accepted", "plan_reassign_vehicle", "plan_truck_to_drone", "plan_drone_to_truck",
                    "final_reassign_vehicle", "final_truck_to_drone", "final_drone_to_truck")
            v = [st.mean(mean(t, lab, i, c) for i in insts) for c in cols]
            L.append(f"| {name} | {v[0]:,.1f} | {v[1]:.2f} | " + " | ".join(f"{x:.2f}" for x in v[2:]) + " |")
        L += ["", "| So sánh | Δ trung bình | Δ trung vị | Thắng/hoà/thua | p | p (Holm, họ 3) |", "|---|---|---|---|---|---|"]
        for (nm, _, _, _), r, pa in main_res[1 + k]:
            L.append(fmt_cmp(nm, r, pa))
        L.append("")

    # Bảng 3: theo lớp
    L += [f"## Bảng 3. Theo lớp instance (mô tả, không kiểm định){tag}", "",
          "| Lớp | n | Δ DAOB vs Full (Std) | Δ DAOB vs Full (Short) | Δ FF vs VF (Std) | Δ FF vs VF (Short) |", "|---|---|---|---|---|---|"]
    for cl in CLASSES:
        sub = [i for i in insts if inst_class(i) == cl]
        if not sub:
            continue
        f = lambda b, a, c: 100 * st.mean((mean(T[b], a, i) - mean(T[b], c, i)) / mean(T[b], c, i) for i in sub)
        L.append(f"| {cl} | {len(sub)} | {f('std', 'DAOB_FF_std', 'FULL_std'):+.3f}% | {f('short', 'DAOB_FF_short', 'FULL_short'):+.3f}% "
                 f"| {f('std', 'DAOB_FF_std', 'DAOB_VF_std'):+.3f}% | {f('short', 'DAOB_FF_short', 'DAOB_VF_short'):+.3f}% |")

    # Bảng 4: ablation
    abl = main_res[3:]
    if abl:
        L += ["", f"## Bảng 4. Ablation nhánh tái thiết (H = 100; thăm dò, Holm trong họ mỗi ngân sách){tag}", "",
              "| Ngân sách | So sánh | Δ trung bình | Δ trung vị | Thắng/hoà/thua | p | p (Holm) |", "|---|---|---|---|---|---|---|"]
        for fam in abl:
            for (nm, b, _, _), r, pa in fam:
                L.append(fmt_cmp(nm, r, pa).replace("| ", f"| {'Std' if b == 'std' else 'Short'} | ", 1))

    # Bảng 5: cơ chế JCAR và nhánh tái thiết (số đo solver đã ghi)
    L += ["", f"## Bảng 5. Cơ chế JCAR và nhánh tái thiết (tổng trên mọi lần chạy){tag}", "",
          "| Ngân sách | Cấu hình | Lần gọi JCAR / lần chạy | JCAR thành công | Pool TB | Yêu cầu gỡ TB | Nhánh / vòng tìm kiếm "
          "| Thời gian nhánh / tìm kiếm | Tái thiết hoàn chỉnh | Ngõ cụt | Best mới từ nhánh / tổng |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for b in ("std", "short"):
        for lab in [f"FULL_{b}"] + [f"{m}_H100_{b}" for m in ("M5", "M2", "M4") if f"{m}_H100_{b}" in T[b]]:
            rr = [r for cells in T[b][lab].values() for r in cells]
            S = lambda k: sum(num(r, k) for r in rr)
            j = S("jcar")
            jc = f"{S('jcar') / len(rr):.1f} | {S('jcar_success') / j:.3f} | {S('jcar_pool') / j:.2f} | {S('jcar_removed') / j:.2f}" if j else "0 | — | — | —"
            if lab.startswith("FULL"):
                br = "— | — | — | — | —"
            else:
                att = S("br_attempts")
                br = (f"{att / S('search_iterations'):.4f} | {(S('br_seconds') + S('br_seconds_ls')) / S('search_seconds'):.4f} | "
                      + (f"{S('br_completed') / att:.3f} | {S('br_repair_failed') / att:.3f}" if att else "— | —")
                      + f" | {S('br_new_best'):.0f} / {S('new_best_candidates'):.0f}")
            L.append(f"| {b} | {lab} | {jc} | {br} |")

    # Bảng 6: ngân sách và overrun
    L += ["", f"## Bảng 6. Số vòng, thời gian và overrun{tag}", "",
          "| Ngân sách | Cấu hình | Vòng tìm kiếm / lần họp | Thời gian lần họp TB (s) | Overrun max (ms) | Lần họp > 1 ms |", "|---|---|---|---|---|---|"]
    for b in ("std", "short"):
        for lab in sorted(T[b]):
            rr = [r for cells in T[b][lab].values() for r in cells]
            L.append(f"| {b} | {lab} | {st.mean(num(r, 'search_iterations') / max(1.0, num(r, 'epochs')) for r in rr):,.0f} "
                     f"| {st.mean(num(r, 'epoch_sec_mean') for r in rr):.3f} | {1e3 * max(num(r, 'overrun_max') for r in rr):.2f} "
                     f"| {sum(int(num(r, 'overrun_epochs_1ms')) for r in rr)} |")

    # Phụ lục A: độ nhạy (Δ tuyệt đối)
    L += ["", f"## Phụ lục A. Độ nhạy: Wilcoxon trên Δ tuyệt đối (cùng các họ, Holm trong họ){tag}", "",
          "| Họ | So sánh | Δ TB (đơn vị lợi nhuận) | Δ trung vị | Thắng/hoà/thua | p | p (Holm) |", "|---|---|---|---|---|---|---|"]
    for name, fam in F:
        for (nm, _, _, _), r, pa in run_family(T, insts, fam, absolute=True):
            L.append(fmt_cmp(nm, r, pa, absolute=True).replace("| ", f"| {name} | ", 1))

    # Phụ lục B: từng instance
    L += ["", f"## Phụ lục B. Lợi nhuận từng instance (trung bình ± độ lệch chuẩn qua {len(M['seeds'])} seed){tag}", ""]
    for b in ("std", "short"):
        labs = [f"FULL_{b}", f"DAOB_FF_{b}", f"DAOB_MF_{b}", f"DAOB_VF_{b}"] + [f"{m}_H100_{b}" for m in ("M5", "M2", "M4") if f"{m}_H100_{b}" in T[b]]
        L += [f"### {BUDGET_NAME[b]}", "", "| Instance | Greedy-PAR | " + " | ".join(labs) + " |", "|---" * (len(labs) + 2) + "|"]
        for i in insts:
            L.append(f"| {short_name(i)} | {mean(G, 'GREEDY', i):,.1f} | " + " | ".join(f"{mean(T[b], x, i):,.1f} ± {sd(T[b], x, i):,.1f}" for x in labs) + " |")
        L.append("")

    # Phụ lục C: runner
    L += [f"## Phụ lục C. Runner của từng phần{tag}", "", "| Thí nghiệm | Instance | Số lần chạy | Runner | Job GitHub | CPU |", "|---|---|---|---|---|---|"]
    for e in ("std", "short", "greedy"):
        by = defaultdict(list)
        for r in rows[e]:
            by[r["instance"]].append(r)
        for i in insts:
            rr = by[i]
            cpus = sorted({r.get("cpu", "") for r in rr})
            L.append(f"| {e} | {short_name(i)} | {len(rr)} | {', '.join(sorted({r.get('runner', '') or '—' for r in rr}))} "
                     f"| {', '.join(sorted({r.get('gh_job', '').strip(':') and r.get('gh_job') or '—' for r in rr}))} | {'; '.join(cpus)} |")
    text = "\n".join(L) + "\n"
    print(text)
    if out:
        open(out, "w").write(text)
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5):
        print(__doc__)
        sys.exit(2)
    try:
        sys.exit(main(*sys.argv[1:]))
    except (ReportError, stage5.DataError) as ex:
        print(f"LỖI: {ex}", file=sys.stderr)
        sys.exit(1)
