#!/usr/bin/env python3
"""rc7.1 (B2): bảng quyết định từ các kết quả ĐÃ NGHIỆM THU, đối chiếu với toàn bộ thiết kế thí nghiệm.

Dùng:  python3 scripts/decision_table.py <tệp_ra.md> <tiêu_đề> <kịch_bản.toml>=<results.csv | thư_mục_kết_quả> [...]

Mỗi nguồn kết quả đi kèm kịch bản của nó. Với mỗi nguồn: mọi lần chạy của kịch bản (cấu hình × instance × phương pháp × seed) phải
có đúng một dòng, trạng thái `ok` (dòng tham chiếu CSV không có cột trạng thái thì phải có `profit`), checker đạt (`check_errors`
bằng 0 nếu có cột này); thiếu, thừa, trùng là lỗi và không sinh bảng. Chỉ các cấu hình gán được nhãn phương pháp mới vào bảng
(Greedy-PAR, CP-HLNS-Std, CP-HLNS-Full (M4), CP-HLNS-M5, ALNS-DAOB, và các nhãn ALNS-* của rc8); nhãn kèm ngân sách
([N=…] hoặc [τ=… s]) nên các ngân sách khác nhau không bao giờ bị gộp. Mọi phương pháp cùng ngân sách phải có cùng tập instance và
cùng tập seed ở mỗi instance, nếu không thì báo lỗi.

Bảng: lợi nhuận TB, MeanRPD (%) (tham chiếu = tốt nhất cùng ngân sách), đơn nhận, tỉ lệ vòng tìm kiếm sinh ứng viên khả thi (%),
số vòng tìm kiếm mỗi lần chạy, thời gian (s). Wilcoxon ghép cặp trên trung bình theo seed của từng instance, so với
CP-HLNS-Full (M4) và với ALNS-DAOB của cùng ngân sách; p hiệu chỉnh Holm trong từng nhóm so sánh.
"""
import csv
import os
import statistics
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402
from make_report import wilcoxon_exact  # noqa: E402

ORDER = ["Greedy-PAR", "CP-HLNS-Std", "CP-HLNS-Full (M4)", "CP-HLNS-M5", "ALNS-DAOB", "ALNS-M5", "ALNS-M2", "ALNS-JCAR"]
# rc8: nhãn ALNS lấy từ `alns_branch` (không từ tên cấu hình); biến thể nhánh kèm H.
BRANCH_LABELS = {0: "ALNS-DAOB", 5: "ALNS-M5", 2: "ALNS-M2", 4: "ALNS-JCAR"}


def method_label(cfg_label, method, cfg):
    if method == "greedy":
        return "Greedy-PAR"
    if method == "alns":
        b = int(cfg.get("alns_branch", 0))
        if b not in BRANCH_LABELS:
            return None
        return BRANCH_LABELS[b] if b == 0 else f"{BRANCH_LABELS[b]} (H={int(cfg.get('alns_h', 27))})"
    if method == "std" or cfg.get("jcar", 1) == 0:
        return "CP-HLNS-Std"
    if cfg.get("jcar_mode") == 5:
        return "CP-HLNS-M5"
    if cfg.get("jcar_mode", 4) == 4 and all(k not in cfg for k in ("policy", "par_exp", "jcar_target", "jcar_pairs")) \
            and cfg.get("n_anc", 8) == 8 and cfg.get("k", 4) == 4 and cfg.get("jcar_topk", 1) == 1 and cfg.get("sa", 1) == 1:
        return "CP-HLNS-Full (M4)"
    return None


def budget_tag(cfg):
    return f"τ={cfg['time_limit']} s" if cfg.get("time_limit") is not None else f"N={cfg['max_iterations']}"


def load(spec, errors):
    scen, src = spec.split("=", 1)
    sc = rs.load_scenario(scen)
    path = os.path.join(src, "results.csv") if os.path.isdir(src) else src
    rows = list(csv.DictReader(open(path)))
    key = lambda r: (r["config"], r["instance"], r["method"], str(r["seed"]))
    dup = [k for k, c in Counter(key(r) for r in rows).items() if c > 1]
    by = {key(r): r for r in rows}
    out = []
    for cfg, inst, m, seed in rs.job_grid(sc):
        lab = method_label(cfg["label"], m, cfg)
        if lab is None:
            continue
        k = (cfg["label"], inst["path"], m, str(seed))
        if k in dup:
            errors.append(f"{src}: {k} bị ghi trùng")
        r = by.get(k)
        if r is None:
            errors.append(f"{src}: thiếu lần chạy {k}")
            continue
        if r.get("status", "ok") != "ok" or str(r.get("check_errors", "0")) not in ("0", "0.0") or r.get("profit", "") == "":
            errors.append(f"{src}: {k} chưa đạt (status={r.get('status')}, check_errors={r.get('check_errors')})")
            continue
        out.append((f"{lab} [{budget_tag(cfg)}]", budget_tag(cfg), inst["path"], str(seed), r))
    return out


def holm(ps):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    out, run = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - rank) * ps[i]))
        out[i] = run
    return out


def main(out, title, specs):
    errors, runs = [], []
    for spec in specs:
        runs += load(spec, errors)
    table = defaultdict(dict)
    for lab, bud, inst, seed, r in runs:
        if seed in table[(lab, inst)]:
            errors.append(f"{lab} {inst} seed {seed} có ở nhiều nguồn")
        table[(lab, inst)][seed] = r
    budgets = sorted({b for _, b, _, _, _ in runs})
    lines = [f"# {title}", ""]
    for bud in budgets:
        labs = sorted({lab for lab, b, _, _, _ in runs if b == bud}, key=lambda x: (ORDER.index(x.split(" [")[0].split(" (H=")[0]) if x.split(" [")[0].split(" (H=")[0] in ORDER else 99, x))
        insts = sorted({i for (lab, i) in table if lab in labs})
        for lab in labs:
            for i in insts:
                if (lab, i) not in table:
                    errors.append(f"{lab}: thiếu instance {i}")
                elif set(table[(lab, i)]) != set(table[(labs[0], i)] if (labs[0], i) in table else {}):
                    errors.append(f"{lab}, {i}: tập seed {sorted(table[(lab, i)], key=int)} khác {labs[0]}")
        if errors:
            break
        f = lambda m, i, k: statistics.mean(float(table[(m, i)][s].get(k) or 0) for s in table[(m, i)])
        mean = {(m, i): f(m, i, "profit") for m in labs for i in insts}
        best = {i: max(mean[(m, i)] for m in labs) for i in insts}
        seeds = sorted(table[(labs[0], insts[0])], key=int)
        lines += [f"## Ngân sách {bud}", "", f"{len(insts)} instance × {len(seeds)} seed ({', '.join(seeds)}).", "",
                  "| Phương pháp | Lợi nhuận TB | MeanRPD (%) | Đơn nhận | Vòng tìm kiếm có ứng viên khả thi (%) | Vòng tìm kiếm / lần chạy | Thời gian (s) |",
                  "|---|---|---|---|---|---|---|"]
        for m in labs:
            rpd = statistics.mean((best[i] - mean[(m, i)]) / max(1.0, abs(best[i])) * 100 for i in insts)
            it_key = "search_iterations" if all(table[(m, i)][s].get("search_iterations", "") != "" for i in insts for s in table[(m, i)]) else "iterations"
            it = statistics.mean(f(m, i, it_key) for i in insts)
            succ = "—" if m.startswith("Greedy") else f"{100 * statistics.mean(f(m, i, 'candidates') for i in insts) / max(1e-9, it):.1f}"
            lines.append(f"| {m} | {statistics.mean(mean[(m, i)] for i in insts):.1f} | {rpd:.3f} | {statistics.mean(f(m, i, 'accepted') for i in insts):.2f} "
                         f"| {succ} | {it:.0f} | {statistics.mean(f(m, i, 'wall_time') for i in insts):.1f} |")
        for ref in [m for m in labs if m.startswith("CP-HLNS-Full (M4)") or m.startswith("ALNS-DAOB")]:
            others = [m for m in labs if m != ref]
            st = []
            for m in others:
                d = [mean[(m, i)] - mean[(ref, i)] for i in insts]
                rel = statistics.mean(d[j] / max(1.0, abs(mean[(ref, insts[j])])) * 100 for j in range(len(insts)))
                w, t = sum(x > 1e-9 for x in d), sum(abs(x) <= 1e-9 for x in d)
                st.append((m, rel, w, t, len(d) - w - t, wilcoxon_exact(d)[2]))
            adj = holm([x[5] for x in st])
            lines += ["", f"### So với {ref} (Wilcoxon ghép cặp theo instance, trên trung bình theo seed; Holm trong nhóm)", "",
                      "| Phương pháp | Chênh TB (%) | Thắng / hoà / thua | p | p (Holm) |", "|---|---|---|---|---|"]
            for (m, rel, w, t, l, p), pa in zip(st, adj):
                lines.append(f"| {m} | {rel:+.3f} | {w} / {t} / {l} | {p:.4f} | {pa:.4f} |")
        lines.append("")
    if errors:
        print("\n".join(errors[:60]))
        print(f"LỖI: {len(errors)} lỗi; không sinh bảng")
        return 1
    lines.append("Chênh TB: trung bình trên instance của (phương pháp − tham chiếu) / tham chiếu. Thời gian chỉ so được giữa các lần "
                 "chạy trên cùng máy.")
    open(out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
