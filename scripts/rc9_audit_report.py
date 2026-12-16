#!/usr/bin/env python3
"""RC9.0: bảng khảo sát cơ hội tái phân công và quyết định GO / REVIEW / NO-GO (đặc tả RC9.0 v1.0, Mục 6–7).

Dùng:  python3 scripts/rc9_audit_report.py <kết_quả_short> <kết_quả_std> [tệp_ra.md] [--no-verify]

Hai thư mục là kết quả ĐÃ GHÉP của rc9_audit_short và rc9_audit_std; cả hai phải PASS verify_results.py.

Đại lượng chính (mỗi lần chạy r): G_CRA,r = Σ_epoch [P(S3) − P(S2)], chia cho lợi nhuận cuối của lần chạy r. Lấy trung bình 3 seed
cho mỗi instance, rồi trung bình 12 instance với trọng số bằng nhau. Đây là LỢI ÍCH TIỀM NĂNG TÍCH LUỸ TRÊN CÁC TRẠNG THÁI CHỤP
của quỹ đạo A0, KHÔNG PHẢI lợi nhuận cuối ngày mà CRA chắc chắn đạt được.

Quyết định (chốt trước khi chạy; ngưỡng là tiêu chí đầu tư nghiên cứu, không phải kiểm định thống kê), cho từng ngân sách:
  KHẢ QUAN  nếu mức tiềm năng ≥ 0,30 %;
  KÉM       nếu < 0,15 %;
  REVIEW    nếu ở giữa: KHẢ QUAN khi đạt CẢ HAI (a) ≥ 6/12 instance có G_CRA > 0, (b) không instance nào chiếm > 50 % tổng
            G_CRA (theo phần trăm); ngược lại KÉM. Phần G_CRA thu được trong 5 % τ (S3-FI: 10 ms ở Short, 50 ms ở Standard) chỉ
            báo cáo để tham khảo.
Kết hợp hai ngân sách: Std khả quan & Short khả quan → GO (phát triển CRA); Std khả quan & Short kém → GO, chú ý giới hạn chi
phí; Std kém & Short khả quan → REVIEW (không mặc định phát triển; quyết định bằng biên bản); Std kém & Short kém → NO-GO (dừng RC9).
Mọi lần chạy phải có audit_invalid = 0 và audit_pred_mismatch = 0; nếu không, báo KHÔNG HỢP LỆ và không ra quyết định.
"""
import contextlib
import csv
import io
import json
import os
import statistics as st
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402
import verify_results  # noqa: E402

GOOD, POOR = 0.003, 0.0015
TAU_MS = {"short": 10.0, "std": 50.0}  # 5 % τ
ANYTIME = [2, 5, 10, 20, 50]
CATS = ["feas_unlock", "econ_unlock", "profit_enh"]
CAT_VI = {"feas_unlock": "Mở khoá khả thi", "econ_unlock": "Mở khoá kinh tế", "profit_enh": "Tăng lợi nhuận"}
TYPES = ["T2D", "D2T", "T2T", "D2D"]
TYPE_VI = {"T2D": "Truck → Drone", "D2T": "Drone → Truck", "T2T": "Truck → Truck khác", "D2D": "Drone → Drone khác"}
CAVEAT = "lợi ích tiềm năng tích luỹ trên trạng thái chụp của quỹ đạo A0, KHÔNG phải lợi nhuận cuối ngày đạt được"


class ReportError(Exception):
    pass


def f(r, k):
    try:
        return float(r[k])
    except (KeyError, TypeError, ValueError):
        raise ReportError(f"{r.get('_job', '?')}: thiếu hoặc sai {k}")


def short(i):
    return os.path.basename(i).split("_s1_")[0]


def load(res_dir, budget, verify=True):
    sc = os.path.join(rs.ROOT, "scenarios", "rc9_audit", f"rc9_audit_{budget}.toml")
    if verify:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = verify_results.main(sc, res_dir)
        if code != 0:
            print(buf.getvalue()[-2000:])
            raise ReportError(f"{res_dir} chưa nghiệm thu được với {os.path.relpath(sc, rs.ROOT)}")
    with open(os.path.join(res_dir, "results.csv")) as fh:
        rows = list(csv.DictReader(fh))
    if len(rows) != 36:
        raise ReportError(f"{budget}: {len(rows)} lần chạy, cần 36 (12 instance × 3 seed)")
    if len({r["instance"] for r in rows}) != 12 or sorted({int(r["seed"]) for r in rows}) != [1, 2, 3]:
        raise ReportError(f"{budget}: không đủ 12 instance × seed 1–3")
    return rows


def hist_pool(res_dir, name):
    """Gộp biểu đồ thời gian `name` từ phần audit của mọi tệp lời giải; trả (n, mean, p50, p95, p99, max) theo giây."""
    sol = os.path.join(res_dir, "solutions")
    counts, n, s, mx, base, factor = None, 0, 0.0, 0.0, None, None
    for fn in sorted(os.listdir(sol)) if os.path.isdir(sol) else []:
        with open(os.path.join(sol, fn)) as fh:
            h = json.load(fh).get("audit", {}).get("hist", {}).get(name)
        if not h:
            continue
        counts = h["counts"] if counts is None else [a + b for a, b in zip(counts, h["counts"])]
        n, s, mx, base, factor = n + h["n"], s + h["sum"], max(mx, h["max"]), h["base"], h["factor"]
    if not n:
        return (0, 0.0, 0.0, 0.0, 0.0, 0.0)

    def q(p):
        target, acc = max(1, -(-int(p * n * 1e6) // int(1e6))), 0
        for k, c in enumerate(counts):
            acc += c
            if acc >= target:
                return min(base * factor ** k, mx)
        return mx
    return (n, s / n, q(0.5), q(0.95), q(0.99), mx)


def budget_stats(rows, budget):
    """Mọi số đo của một ngân sách; tỉ lệ theo instance có trọng số bằng nhau."""
    for r in rows:
        if f(r, "audit_invalid") != 0 or f(r, "audit_pred_mismatch") != 0:
            raise ReportError(f"KHÔNG HỢP LỆ: {r['instance']} s{r['seed']} có lời giải giả định không hợp lệ hoặc lệch dự đoán")
    by = defaultdict(list)
    for r in rows:
        by[r["instance"]].append(r)

    def inst_mean(key, rel=True):
        return {i: st.mean(f(r, key) / (f(r, "profit") if rel else 1.0) for r in rr) for i, rr in by.items()}

    cra = inst_mean("audit_g_cra")
    tot = sum(max(0.0, v) for v in cra.values())
    share = max((max(0.0, v) / tot for v in cra.values()), default=0.0) if tot > 0 else 0.0
    S = {
        "budget": budget, "insts": sorted(by), "by": by,
        "cra": cra, "cra_mean": st.mean(cra.values()),
        "direct": st.mean(inst_mean("audit_g_direct").values()),
        "ordinary": st.mean(inst_mean("audit_g_ordinary").values()),
        "cra_direct": st.mean(inst_mean("audit_g_cra_direct").values()),
        "cra_follow": st.mean(inst_mean("audit_g_cra_follow").values()),
        "fi": st.mean(inst_mean("audit_g_fi").values()),
        "fi_at": {ms: st.mean(inst_mean(f"audit_g_fi_{ms}ms").values()) for ms in ANYTIME},
        "n_pos": sum(1 for v in cra.values() if v > 0), "share_max": share,
    }
    per_run = lambda k: st.mean(f(r, k) for r in rows)  # noqa: E731
    for k in ("audit_rejected", "audit_direct_inserted", "audit_ordinary_inserted", "audit_cra_inserted", "audit_moves",
              "audit_moves_syn_pos", "audit_moves_single_unprofitable", "audit_pairs", "audit_pairs_feasible", "audit_pairs_positive",
              "audit_snapshots", "audit_seconds", "audit_s2_limit_hits", "audit_cra_limit_hits", "profit"):
        S[k] = per_run(k)
    for c in CATS:
        S[f"moves_{c}"] = per_run(f"audit_moves_{c}")
        S[f"gain_{c}"] = st.mean(inst_mean(f"audit_gain_{c}").values())
    for t in TYPES:
        S[f"moves_{t}"] = per_run(f"audit_moves_{t}")
        S[f"gain_{t}"] = st.mean(inst_mean(f"audit_gain_{t}").values())
        S[f"pairs_pos_{t}"] = per_run(f"audit_pairs_pos_{t}")
    return S


def verdict(S):
    m = S["cra_mean"]
    if m >= GOOD:
        return "KHẢ QUAN", f"mức tiềm năng {100 * m:.3f} % ≥ 0,30 %"
    if m < POOR:
        return "KÉM", f"mức tiềm năng {100 * m:.3f} % < 0,15 %"
    a, b = S["n_pos"] >= 6, S["share_max"] <= 0.5
    why = f"REVIEW ({100 * m:.3f} %): {S['n_pos']}/12 instance có G_CRA > 0 ({'đạt' if a else 'không đạt'} ≥ 6), " \
          f"instance lớn nhất chiếm {100 * S['share_max']:.0f} % ({'đạt' if b else 'không đạt'} ≤ 50 %)"
    return ("KHẢ QUAN" if a and b else "KÉM"), why


def combine(v_std, v_short):
    table = {("KHẢ QUAN", "KHẢ QUAN"): ("GO", "phát triển CRA (RC9.1)"),
             ("KHẢ QUAN", "KÉM"): ("GO", "phát triển CRA, chú ý giới hạn chi phí ở ngân sách ngắn"),
             ("KÉM", "KHẢ QUAN"): ("REVIEW", "không mặc định phát triển; quyết định bằng biên bản"),
             ("KÉM", "KÉM"): ("NO-GO", "dừng RC9; giữ ALNS-DAOB và kết quả Stage 5")}
    return table[(v_std, v_short)]


def pct(x):
    return f"{100 * x:.3f} %"


def main(short_dir, std_dir, out=None, verify=True):
    data = {b: budget_stats(load(d, b, verify), b) for b, d in (("short", short_dir), ("std", std_dir))}
    dirs = {"short": short_dir, "std": std_dir}
    v = {b: verdict(data[b]) for b in data}
    final = combine(v["std"][0], v["short"][0])
    L = ["# RC9.0 — Khảo sát cơ hội tái phân công cam kết", "",
         f"> Mọi con số lợi ích là **{CAVEAT}**. Dữ liệu: 12 instance calibration × seed 1–3; thuật toán A0 = ALNS-DAOB đóng băng "
         "(DAOB_FF), khảo sát chỉ đọc bản sao của BEST trước khi công bố.", ""]
    L += ["## Bảng 1. Cơ hội tiếp nhận đơn mới (trung bình mỗi lần chạy; phần trăm theo instance, trọng số bằng nhau)", "",
          f"*Tiêu đề: {CAVEAT}.*", "",
          "| Ngân sách | Đơn bị từ chối (A0) | Chèn trực tiếp có lãi (S1) | Thêm nhờ greedy + LS (S2) | Mở khoá khả thi (phép CRA) "
          "| Mở khoá kinh tế (phép CRA) | Đơn thêm nhờ CRA (S3) | G_direct | G_ordinary | **G_CRA** | trong đó trực tiếp / tiếp theo |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for b in ("short", "std"):
        S = data[b]
        L.append(f"| {b} | {S['audit_rejected']:.2f} | {S['audit_direct_inserted']:.2f} | {S['audit_ordinary_inserted']:.2f} | "
                 f"{S['moves_feas_unlock']:.2f} | {S['moves_econ_unlock']:.2f} | {S['audit_cra_inserted']:.2f} | {pct(S['direct'])} | "
                 f"{pct(S['ordinary'])} | **{pct(S['cra_mean'])}** | {pct(S['cra_direct'])} / {pct(S['cra_follow'])} |")
    L += ["", "Cộng hưởng (phép CRA đã áp dụng, trung bình mỗi lần chạy):", "",
          "| Ngân sách | Số phép CRA | Syn > ε_P | Dời riêng i không lãi VÀ chèn riêng j không lãi/không khả thi | Lợi ích theo nhóm (mở khoá khả thi / kinh tế / tăng lợi nhuận) |",
          "|---|---|---|---|---|"]
    for b in ("short", "std"):
        S = data[b]
        L.append(f"| {b} | {S['audit_moves']:.2f} | {S['audit_moves_syn_pos']:.2f} | {S['audit_moves_single_unprofitable']:.2f} | "
                 + " / ".join(pct(S[f'gain_{c}']) for c in CATS) + " |")
    L += ["", f"## Bảng 2. Nguồn gốc cơ hội tái phân công (trung bình mỗi lần chạy) — {CAVEAT}", "",
          "| Ngân sách | " + " | ".join(f"{TYPE_VI[t]}: phép / lợi ích / cặp dương" for t in TYPES) + " |", "|---" * 5 + "|"]
    for b in ("short", "std"):
        S = data[b]
        L.append(f"| {b} | " + " | ".join(f"{S[f'moves_{t}']:.2f} / {pct(S[f'gain_{t}'])} / {S[f'pairs_pos_{t}']:.1f}" for t in TYPES) + " |")
    for b in ("short", "std"):
        S = data[b]
        L += ["", f"## Bảng 3 ({b}). Lợi nhuận cải thiện từng instance (trung bình 3 seed) — {CAVEAT}", "",
              "| Instance | Lợi nhuận A0 | Direct gain | Ordinary gain | CRA incremental gain | CRA gain (%) |", "|---|---|---|---|---|---|"]
        for i in S["insts"]:
            rr = S["by"][i]
            m = lambda k: st.mean(f(r, k) for r in rr)  # noqa: E731
            L.append(f"| {short(i)} | {m('profit'):,.1f} | {m('audit_g_direct'):,.2f} | {m('audit_g_ordinary'):,.2f} | "
                     f"{m('audit_g_cra'):,.2f} | {pct(S['cra'][i])} |")
    L += ["", "## Bảng 4. Chi phí tính toán của khảo sát (đo trên máy chạy; S3 vét cạn, không phải chi phí của neighborhood có giới hạn)", "",
          "| Ngân sách | Trạng thái chụp / lần chạy | Cặp đánh giá / lần chạy | Cặp khả thi | Cặp dương | Dời một cam kết: TB / P95 / P99 (µs) "
          "| Một cặp: TB / P95 / P99 (µs) | S3 một trạng thái: TB / P95 / P99 (ms) | Tổng khảo sát / lần chạy (s) |", "|---|---|---|---|---|---|---|---|---|"]
    for b in ("short", "std"):
        S = data[b]
        a, p, s3 = hist_pool(dirs[b], "anchor"), hist_pool(dirs[b], "pair"), hist_pool(dirs[b], "s3")
        L.append(f"| {b} | {S['audit_snapshots']:.0f} | {S['audit_pairs']:.0f} | {S['audit_pairs_feasible']:.0f} | {S['audit_pairs_positive']:.1f} | "
                 f"{1e6 * a[1]:.1f} / {1e6 * a[3]:.1f} / {1e6 * a[4]:.1f} | {1e6 * p[1]:.2f} / {1e6 * p[3]:.2f} / {1e6 * p[4]:.2f} | "
                 f"{1e3 * s3[1]:.2f} / {1e3 * s3[3]:.2f} / {1e3 * s3[4]:.2f} | {S['audit_seconds']:.2f} |")
    L += ["", f"## Đường cong lợi ích theo thời gian (S3-FI, thứ tự duyệt cố định) — {CAVEAT}", "",
          "| Ngân sách | " + " | ".join(f"≤ {ms} ms" for ms in ANYTIME) + " | S3-FI đủ | S3 (best-improvement) | Phần thu được trong 5 % τ |",
          "|---" * 9 + "|"]
    for b in ("short", "std"):
        S = data[b]
        share = (S["fi_at"][int(TAU_MS[b])] / S["fi"]) if S["fi"] > 0 else float("nan")
        L.append(f"| {b} | " + " | ".join(pct(S["fi_at"][ms]) for ms in ANYTIME) + f" | {pct(S['fi'])} | {pct(S['cra_mean'])} | "
                 + ("—" if S["fi"] <= 0 else f"{100 * share:.0f} %") + " |")
    L += ["", "## Quyết định (quy tắc chốt trước khi chạy, đặc tả RC9.0 Mục 7)", "",
          "| Ngân sách | Đánh giá | Căn cứ |", "|---|---|---|"]
    for b in ("std", "short"):
        L.append(f"| {b} | {v[b][0]} | {v[b][1]} |")
    L += ["", f"**Kết luận: {final[0]}** — {final[1]}.", "",
          f"Giới hạn an toàn: S2 chạm giới hạn {data['std']['audit_s2_limit_hits'] + data['short']['audit_s2_limit_hits']:.2f} lần, "
          f"S3 chạm giới hạn {data['std']['audit_cra_limit_hits'] + data['short']['audit_cra_limit_hits']:.2f} lần (trung bình mỗi lần chạy, cộng hai ngân sách).",
          "Ngưỡng là tiêu chí quyết định đầu tư nghiên cứu, không phải kiểm định ý nghĩa thống kê. Khảo sát chỉ xét tái phân công MỘT cam kết "
          "mỗi phép và chỉ trên trạng thái cuối mỗi lần họp."]
    text = "\n".join(L) + "\n"
    print(text)
    if out:
        with open(out, "w") as fh:
            fh.write(text)
    return final[0]


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--no-verify"]
    if len(args) not in (2, 3):
        print(__doc__)
        sys.exit(2)
    try:
        main(*args, verify="--no-verify" not in sys.argv)
    except ReportError as ex:
        print(f"LỖI: {ex}", file=sys.stderr)
        sys.exit(1)
