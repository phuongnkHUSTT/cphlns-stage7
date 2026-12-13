#!/usr/bin/env python3
"""Stage 5: bảng kết quả chính thức (đặc tả Stage 5 v1.0, Mục 7), viết và kiểm thử TRƯỚC khi mở tập test.

Dùng:  python3 scripts/stage5_report.py <kết_quả_stage5_std> <kết_quả_stage5_short> <kết_quả_stage5_greedy> [tệp_ra.md]

Mỗi thư mục phải PASS verify_results.py với đúng kịch bản scenarios/stage5/ (kiểm trong script). Đơn vị thống kê: trung bình
theo seed (1–10) của từng instance; so sánh ghép cặp trên 30 instance; Wilcoxon hai phía (scipy, zero_method="wilcox");
hiệu chỉnh Holm trong từng họ giả thuyết định trước. Δ(A, B) = trung bình instance của (P̄_A − P̄_B) / P̄_B; thắng/hoà/thua với
dung sai 1e-9. Không có bước chọn hay tinh chỉnh nào dựa trên kết quả.
"""
import contextlib
import csv
import io
import os
import statistics as st
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402
import verify_results  # noqa: E402

TOL = 1e-9
CLASSES = ("C1", "C2", "R1", "R2", "RC1", "RC2")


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


def load(res_dir, scenario, verify=True):
    if verify:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = verify_results.main(scenario, res_dir)
        if code != 0:
            print(buf.getvalue()[-2000:])
            sys.exit(f"KHÔNG LẬP BẢNG: {res_dir} chưa nghiệm thu được với {os.path.relpath(scenario, rs.ROOT)}")
    with open(os.path.join(res_dir, "results.csv")) as f:
        return list(csv.DictReader(f))


def table(rows):
    """{nhãn: {instance: [dòng theo seed]}}"""
    t = defaultdict(lambda: defaultdict(list))
    for r in rows:
        t[r["config"]][r["instance"]].append(r)
    return t


def mean(t, lab, inst, col="profit"):
    return st.mean(float(r[col] or 0) for r in t[lab][inst])


def inst_class(path):
    name = os.path.basename(path).split("_")[0]
    for c in sorted(CLASSES, key=len, reverse=True):
        if name.startswith(c):
            return c
    return "?"


def compare(t, a, b, insts):
    d = [(mean(t, a, i) - mean(t, b, i)) / mean(t, b, i) for i in insts]
    w = sum(x > TOL for x in d)
    z = sum(abs(x) <= TOL for x in d)
    return {"delta": st.mean(d), "median": st.median(d), "w": w, "t": z, "l": len(d) - w - z, "p": wilcoxon_p(d), "d": d}


def fmt_cmp(name, c, padj=None):
    pa = f" | {padj:.4f}" if padj is not None else " | —"
    return f"| {name} | {100 * c['delta']:+.3f}% | {100 * c['median']:+.3f}% | {c['w']}/{c['t']}/{c['l']} | {c['p']:.4f}{pa} |"


def main(std_dir, short_dir, greedy_dir, out=None, verify=True, alias=None):
    S5 = os.path.join(rs.ROOT, "scenarios", "stage5")
    T = {"std": table(load(std_dir, os.path.join(S5, "stage5_std.toml"), verify)),
         "short": table(load(short_dir, os.path.join(S5, "stage5_short.toml"), verify))}
    G = table(load(greedy_dir, os.path.join(S5, "stage5_greedy.toml"), verify)) if greedy_dir else None
    if alias:  # chỉ dùng khi kiểm thử script trên dữ liệu calibration
        for b in T:
            for old, new in alias.items():
                if old in T[b]:
                    T[b][new] = T[b].pop(old)
    insts = sorted(T["std"][f"FULL_std"])
    for b in T:
        for lab, cells in T[b].items():
            if sorted(cells) != insts:
                sys.exit(f"LỖI: {lab} không đủ đúng tập instance")
            ns = {len(v) for v in cells.values()}
            if ns != {10}:
                sys.exit(f"LỖI: {lab} không có đúng 10 seed mỗi instance ({ns})")
    L = [f"# Stage 5: kết quả chính thức trên {len(insts)} instance test", "",
         "Đơn vị: trung bình 10 seed mỗi instance; Δ = trung bình instance của (P̄_A − P̄_B)/P̄_B; Wilcoxon hai phía; Holm trong họ.", ""]

    # Bảng 1: phương pháp chính (H-A) — họ {Standard, Short}
    L += ["## Bảng 1. ALNS-DAOB so với Full CP-HLNS (chính sách Fully-flexible)", "",
          "| Ngân sách | Greedy-PAR | Full CP-HLNS | ALNS-DAOB | Δ trung bình | Δ trung vị | Thắng/hoà/thua | p | p (Holm) |",
          "|---|---|---|---|---|---|---|---|---|"]
    fam = {b: compare(T[b], f"DAOB_FF_{b}", f"FULL_{b}", insts) for b in ("std", "short")}
    adj = holm([fam[b]["p"] for b in ("std", "short")])
    for (b, c), pa in zip(fam.items(), adj):
        g = st.mean(mean(G, "GREEDY", i) for i in insts) if G else float("nan")
        L.append(f"| {'Standard (1,0 s)' if b == 'std' else 'Short (0,2 s)'} | {g:,.1f} | {st.mean(mean(T[b], f'FULL_{b}', i) for i in insts):,.1f} "
                 f"| {st.mean(mean(T[b], f'DAOB_FF_{b}', i) for i in insts):,.1f} | {100 * c['delta']:+.3f}% | {100 * c['median']:+.3f}% "
                 f"| {c['w']}/{c['t']}/{c['l']} | {c['p']:.4f} | {pa:.4f} |")

    # Bảng 2: RQ1 — ba chính sách với ALNS-DAOB; họ 3 so sánh cho mỗi ngân sách
    L += ["", "## Bảng 2. RQ1: giá trị của quyền tái phân công cam kết (ALNS-DAOB)", ""]
    for b in ("std", "short"):
        t = T[b]
        L += [f"### {'Standard' if b == 'std' else 'Short'}", "",
              "| Chính sách | Lợi nhuận TB | Đơn nhận TB | Đổi xe (kế hoạch công bố) | Đổi loại xe (kế hoạch) | Đổi xe (cuối) |", "|---|---|---|---|---|---|"]
        for p, name in (("VF", "Vehicle-fixed"), ("MF", "Mode-fixed"), ("FF", "Fully-flexible")):
            lab = f"DAOB_{p}_{b}"
            row = [st.mean(mean(t, lab, i, c) for i in insts) for c in ("profit", "accepted", "plan_reassign_vehicle")]
            mode = st.mean(mean(t, lab, i, "plan_truck_to_drone") + mean(t, lab, i, "plan_drone_to_truck") for i in insts)
            fin = st.mean(mean(t, lab, i, "final_reassign_vehicle") for i in insts)
            L.append(f"| {name} | {row[0]:,.1f} | {row[1]:.2f} | {row[2]:.2f} | {mode:.2f} | {fin:.2f} |")
        L += ["", "| So sánh | Δ trung bình | Δ trung vị | Thắng/hoà/thua | p | p (Holm, họ 3) |", "|---|---|---|---|---|---|"]
        cs = [("FF vs MF", f"DAOB_FF_{b}", f"DAOB_MF_{b}"), ("FF vs VF", f"DAOB_FF_{b}", f"DAOB_VF_{b}"), ("MF vs VF", f"DAOB_MF_{b}", f"DAOB_VF_{b}")]
        res = [compare(t, x, y, insts) for _, x, y in cs]
        for (n, _, _), c, pa in zip(cs, res, holm([c["p"] for c in res])):
            L.append(fmt_cmp(n, c, pa))
        L.append("")

    # Bảng 3: theo lớp instance (mô tả)
    L += ["## Bảng 3. Theo lớp instance (mô tả, không kiểm định)", "",
          "| Lớp | n | Δ DAOB vs Full (Std) | Δ DAOB vs Full (Short) | Δ FF vs VF (Std) |", "|---|---|---|---|---|"]
    for cl in CLASSES:
        sub = [i for i in insts if inst_class(i) == cl]
        if not sub:
            continue
        f = lambda b, a, c: 100 * st.mean((mean(T[b], a, i) - mean(T[b], c, i)) / mean(T[b], c, i) for i in sub)
        L.append(f"| {cl} | {len(sub)} | {f('std', 'DAOB_FF_std', 'FULL_std'):+.3f}% | {f('short', 'DAOB_FF_short', 'FULL_short'):+.3f}% "
                 f"| {f('std', 'DAOB_FF_std', 'DAOB_VF_std'):+.3f}% |")

    # Bảng 4: ablation (nếu có) — thăm dò
    abl = [(b, m) for b in ("std", "short") for m in ("M5", "M2", "M4") if f"{m}_H100_{b}" in T[b]]
    if abl:
        L += ["", "## Bảng 4. Ablation nhánh tái thiết (H = 100; thăm dò, Holm trong họ mỗi ngân sách)", "",
              "| Ngân sách | So sánh | Δ trung bình | Δ trung vị | Thắng/hoà/thua | p | p (Holm) |", "|---|---|---|---|---|---|---|"]
        for b in ("std", "short"):
            t = T[b]
            have = [m for m in ("M5", "M2", "M4") if f"{m}_H100_{b}" in t]
            cs = [(f"ALNS-{'JCAR' if m == 'M4' else m} vs ALNS-DAOB", f"{m}_H100_{b}", f"DAOB_FF_{b}") for m in have]
            if "M2" in have and "M5" in have:
                cs.append(("ALNS-M2 vs ALNS-M5", f"M2_H100_{b}", f"M5_H100_{b}"))
            if "M2" in have and "M4" in have:
                cs.append(("ALNS-JCAR vs ALNS-M2", f"M4_H100_{b}", f"M2_H100_{b}"))
            res = [compare(t, x, y, insts) for _, x, y in cs]
            for (n, _, _), c, pa in zip(cs, res, holm([c["p"] for c in res])):
                L.append(fmt_cmp(n, c, pa).replace("| ", f"| {'Std' if b == 'std' else 'Short'} | ", 1))
        L += ["", "| Ngân sách | Biến thể | Nhánh / vòng | Thời gian nhánh / tìm kiếm | Tái thiết hoàn chỉnh | Ngõ cụt | Best mới từ nhánh / tổng |",
              "|---|---|---|---|---|---|---|"]
        for b, m in abl:
            rs_ = [r for cells in T[b][f"{m}_H100_{b}"].values() for r in cells]
            S = lambda k: sum(float(r.get(k) or 0) for r in rs_)
            att = S("br_attempts") or 1
            L.append(f"| {b} | {m} | {S('br_attempts') / S('search_iterations'):.4f} | {(S('br_seconds') + S('br_seconds_ls')) / S('search_seconds'):.4f} "
                     f"| {S('br_completed') / att:.3f} | {S('br_repair_failed') / att:.3f} | {S('br_new_best'):.0f} / {S('new_best_candidates'):.0f} |")

    # Bảng 5: ngân sách và tính hợp lệ thời gian
    L += ["", "## Bảng 5. Số vòng, thời gian và overrun", "",
          "| Ngân sách | Cấu hình | Vòng tìm kiếm / lần họp | Thời gian lần họp TB (s) | Overrun max (ms) | Lần họp > 1 ms |", "|---|---|---|---|---|---|"]
    for b in ("std", "short"):
        for lab in sorted(T[b]):
            rs_ = [r for cells in T[b][lab].values() for r in cells]
            L.append(f"| {b} | {lab} | {st.mean(float(r['search_iterations']) / max(1.0, float(r['epochs'])) for r in rs_):,.0f} | {st.mean(float(r['epoch_sec_mean']) for r in rs_):.3f} "
                     f"| {1e3 * max(float(r['overrun_max']) for r in rs_):.2f} | {sum(int(float(r['overrun_epochs_1ms'])) for r in rs_)} |")
    text = "\n".join(L) + "\n"
    print(text)
    if out:
        open(out, "w").write(text)
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5):
        print(__doc__)
        sys.exit(2)
    sys.exit(main(*sys.argv[1:]))
