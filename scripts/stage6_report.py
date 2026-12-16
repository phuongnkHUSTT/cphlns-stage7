#!/usr/bin/env python3
"""Stage 6: bảng kết quả phân tích cơ chế (đặc tả Stage 6 v1.0, Mục 5–6), viết và kiểm thử TRƯỚC khi chạy tập benchmark.

Dùng:  python3 scripts/stage6_report.py <thư_mục_kết_quả_đã_ghép> [tệp_ra.md]

Chế độ (production/pilot) đọc từ `stage6_mode` trong scenario.toml lưu cùng kết quả; không có tuỳ chọn ép chế độ.
  - Thư mục phải PASS verify_results.py với đúng kịch bản (scenarios/stage6/ hoặc scenarios/stage6_pilot/).
  - production: đúng 30 instance benchmark, seed 1–10, 6 cấu hình, 1.800 lần chạy, cùng một commit = commit đang lập bảng (không
    sửa đổi), scipy 1.14.1. pilot: mọi tiêu đề gắn nhãn "PILOT — KIỂM TRA KỸ THUẬT, KHÔNG PHẢI KẾT QUẢ".
Thống kê (chốt trước khi chạy; đặc tả Mục 5):
  - Đơn vị: trung bình 10 seed của từng instance (n = 30). d_i = (P̄_A,i − P̄_B,i) / P̄_B,i, A là cấu hình gần ALNS-DAOB hơn
    (d > 0: A tốt hơn). P̄_B,i phải dương ở mọi instance (không thì dừng).
  - Kiểm định chính (một phép, mức 0,05, không hiệu chỉnh): V1 vs V2, Wilcoxon signed-rank hai phía (zero_method="wilcox") và
    TOST với biên ±0,3 % gồm hai kiểm định signed-rank một phía trên d − 0,003 (H1: θ < 0,003) và d + 0,003 (H1: θ > −0,003),
    mỗi phía mức 0,05; p_TOST = max của hai p. Tham số được kiểm định là trung vị giả (pseudo-median) θ của phân phối d; ước
    lượng Hodges–Lehmann (trung vị các trung bình Walsh) kèm khoảng tin cậy 90 % chính xác theo phân phối signed-rank.
    Bốn trường hợp kết luận (Mục 5.4).
  - Bốn phép so sánh liền kề còn lại (V0–V1, V2–V3, V3–V4, V4–V5): Wilcoxon hai phía, Holm trong họ 4.
  - V0 vs V5: đối chiếu với H-A của Stage 5, mô tả, không thuộc họ kiểm định.
  - Phụ lục: cùng các phép trên Δ tuyệt đối (độ nhạy).
"""
import contextlib
import csv
import io
import math
import os
import statistics as st
import subprocess
import sys
import tomllib
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402
import stage5_report as s5r  # noqa: E402
import stage6  # noqa: E402
import verify_results  # noqa: E402

TOL = 1e-9
SCIPY_PIN = s5r.SCIPY_PIN
MARGIN = 0.003  # ±0,3 % (đặc tả Mục 5.3): khoảng 1/5 chênh lệch H-A quan sát ở Stage 5 (+1,62 %), chốt trước Stage 6
ALPHA = 0.05
PILOT = "PILOT — KIỂM TRA KỸ THUẬT, KHÔNG PHẢI KẾT QUẢ"
NAME = {"V0_DAOB": "V0 ALNS-DAOB", "V1_INTEGRATED": "V1 Chèn tích hợp", "V2_COMMIT_FIRST": "V2 Chèn cam kết trước",
        "V3_GREEDY_PAR": "V3 Greedy/Regret → PAR", "V4_RULES_PAR": "V4 R1/R2/R3 → PAR", "V5_CPHLNS": "V5 CP-HLNS"}
PRIMARY = ("V1_INTEGRATED", "V2_COMMIT_FIRST", "Chèn tích hợp hay chèn cam kết trước (cùng Greedy/Regret, RRP-1, ITSR-2)")
SECONDARY = [("V0_DAOB", "V1_INTEGRATED", "DAOB so với chính sách cố định RRP-1/RIPP-1/ITSR-2"),
             ("V2_COMMIT_FIRST", "V3_GREEDY_PAR", "Greedy/Regret hay PAR nhận đơn mới"),
             ("V3_GREEDY_PAR", "V4_RULES_PAR", "Bộ toán tử khôi phục cam kết: Greedy/Regret hay R1/R2/R3"),
             ("V4_RULES_PAR", "V5_CPHLNS", "Khác biệt kiến trúc còn lại (bộ phá huỷ, cách chọn toán tử, JCAR)")]
REFERENCE = ("V0_DAOB", "V5_CPHLNS", "Hai thuật toán gốc (đối chiếu H-A của Stage 5)")
CASES = {
    (True, False): "Khác biệt có ý nghĩa thống kê; CHƯA chứng minh được khác biệt có ý nghĩa thực tiễn (không loại trừ được |θ| < 0,3 %)",
    (True, True): "Khác biệt có ý nghĩa thống kê nhưng nằm trong biên tương đương: không đáng kể về thực tiễn",
    (False, True): "Tương đương trong biên ±0,3 %",
    (False, False): "Chưa kết luận được (không bác bỏ được bằng nhau, cũng không chứng minh được tương đương)",
}


class ReportError(Exception):
    pass


# --------------------------------------------------------------------------------------------------------------------------
# Thống kê
# --------------------------------------------------------------------------------------------------------------------------

def wilcoxon_p(d, alternative="two-sided"):
    from scipy.stats import wilcoxon
    if all(abs(x) <= TOL for x in d):
        return 1.0
    return float(wilcoxon(d, zero_method="wilcox", alternative=alternative).pvalue)


def walsh(d):
    return sorted((d[i] + d[j]) / 2 for i in range(len(d)) for j in range(i, len(d)))


def hodges_lehmann(d):
    return st.median(walsh(d))


def signed_rank_cdf(n):
    """Phân phối chính xác của T+ dưới H0 (không hoà): cdf[t] = P(T+ ≤ t), t = 0…n(n+1)/2."""
    m = n * (n + 1) // 2
    cnt = [1] + [0] * m
    for k in range(1, n + 1):
        for t in range(m, k - 1, -1):
            cnt[t] += cnt[t - k]
    tot, acc, cdf = 2 ** n, 0, []
    for c in cnt:
        acc += c
        cdf.append(acc / tot)
    return cdf


def hl_ci(d, conf=0.90):
    """Khoảng tin cậy chính xác cho trung vị giả theo signed-rank: [W_(c), W_(N+1−c)], c = max{c ≥ 1: P(T+ ≤ c − 1) ≤ α/2}."""
    n, W = len(d), walsh(d)
    cdf = signed_rank_cdf(n)
    a2 = (1 - conf) / 2
    c = 1
    while c < len(cdf) and cdf[c] <= a2 + 1e-15:
        c += 1
    return W[c - 1], W[len(W) - c]


def tost(d, margin=MARGIN):
    """TOST signed-rank: (p_TOST, p phía dưới, p phía trên). Phía dưới: H0 θ ≤ −m; phía trên: H0 θ ≥ m."""
    p_lo = wilcoxon_p([x + margin for x in d], "greater")
    p_hi = wilcoxon_p([x - margin for x in d], "less")
    return max(p_lo, p_hi), p_lo, p_hi


def classify(p_two_sided, p_tost, alpha=ALPHA):
    return CASES[(p_two_sided < alpha, p_tost < alpha)]


holm = s5r.holm


# --------------------------------------------------------------------------------------------------------------------------
# Dữ liệu
# --------------------------------------------------------------------------------------------------------------------------

num = s5r.num
table = s5r.table
mean = s5r.mean
sd = s5r.sd
short_name = s5r.short_name


def mode_of(res_dir):
    p = os.path.join(res_dir, "scenario.toml")
    if not os.path.exists(p):
        raise ReportError(f"{res_dir}: thiếu scenario.toml")
    with open(p, "rb") as f:
        sc = tomllib.load(f)
    mode = sc.get("stage6_mode")
    if mode not in stage6.MODES:
        raise ReportError(f"{res_dir}: không phải kết quả Stage 6 (stage6_mode = {mode!r})")
    if sc.get("name") != stage6.MODES[mode]["prefix"]:
        raise ReportError(f"{res_dir}: cần kết quả đã ghép đủ ({stage6.MODES[mode]['prefix']}), không phải {sc.get('name')}")
    return mode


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


def same_commit(rows, mode, head=None):
    revs = {r.get("git_rev") for r in rows}
    if len(revs) != 1 or None in revs or "" in revs:
        raise ReportError(f"các lần chạy không cùng một commit: {sorted(map(str, revs))}")
    rev = next(iter(revs))
    if mode == "production":
        if head is None:
            head = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=rs.ROOT, capture_output=True, text=True).stdout.strip()
            if subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=rs.ROOT, capture_output=True, text=True).stdout.strip():
                head += "+dirty"
        if rev != head:
            raise ReportError(f"kết quả chạy trên commit {rev}, khác commit đang lập bảng {head}")
    return rev


def compare(t, a, b, insts, absolute=False):
    for i in insts:
        if mean(t, b, i) <= 0:
            raise ReportError(f"lợi nhuận trung bình của mốc {b} trên {short_name(i)} không dương ({mean(t, b, i)}); dừng")
    rel = [(mean(t, a, i) - mean(t, b, i)) / mean(t, b, i) for i in insts]
    d = [mean(t, a, i) - mean(t, b, i) for i in insts] if absolute else rel
    w, z = sum(x > TOL for x in rel), sum(abs(x) <= TOL for x in rel)
    lo, hi = hl_ci(d)
    return {"delta": st.mean(d), "median": st.median(d), "hl": hodges_lehmann(d), "ci": (lo, hi), "w": w, "t": z, "l": len(d) - w - z,
            "p": wilcoxon_p(d), "d": d}


def rate(rr, a, b):
    """Trung bình theo lần chạy của tỉ số a/b (bỏ lần chạy có b = 0)."""
    xs = [num(r, a) / num(r, b) for r in rr if num(r, b) > 0]
    return st.mean(xs) if xs else float("nan")


# --------------------------------------------------------------------------------------------------------------------------
# Bảng
# --------------------------------------------------------------------------------------------------------------------------

def pct(x):
    return f"{100 * x:+.3f}%"


def main(res_dir, out=None, verify=True, head=None):
    mode = mode_of(res_dir)
    M = stage6.MODES[mode]
    import scipy
    if mode == "production" and scipy.__version__ != SCIPY_PIN:
        raise ReportError(f"bảng chính thức cần scipy {SCIPY_PIN} (đang có {scipy.__version__}); dùng workflow stage6 (report)")
    rows = load(res_dir, os.path.join(rs.ROOT, M["dir"], f"{M['prefix']}.toml"), verify)
    if len(rows) != M["runs"]:
        raise ReportError(f"số lần chạy {len(rows)} khác thiết kế {mode} {M['runs']}")
    rev = same_commit(rows, mode, head)
    want = sorted(i["path"] for i in stage6.check_data(mode))
    T = table(rows)
    if sorted(T) != sorted(stage6.LABELS):
        raise ReportError(f"cấu hình {sorted(T)} khác V0–V5")
    insts = sorted(T["V0_DAOB"])
    if insts != want:
        raise ReportError(f"tập instance khác tập {mode} của manifest gốc")
    for lab, cells in T.items():
        if sorted(cells) != insts:
            raise ReportError(f"{lab} không đủ đúng tập instance")
        for i, rr in cells.items():
            if sorted(int(r["seed"]) for r in rr) != M["seeds"]:
                raise ReportError(f"{lab}/{short_name(i)}: seed {sorted(int(r['seed']) for r in rr)} khác {M['seeds']}")
    tag = f" [{PILOT}]" if mode == "pilot" else ""
    ns = len(M["seeds"])
    L = [f"# Stage 6: {'KẾT QUẢ CHÍNH THỨC' if mode == 'production' else PILOT} — phân tích cơ chế tái thiết", ""]
    if mode == "pilot":
        L += [f"> **{PILOT}.** {len(insts)} instance pilot × {ns} seed ({len(rows)} lần chạy). Chỉ dùng để kiểm tra quy trình và bộ đếm; "
              "không dùng để chọn hay chỉnh bất cứ gì, không trích dẫn.", ""]
    L += [f"Commit `{rev}`; chế độ `{mode}`; {len(rows)} lần chạy; bản dịch `vrp` {(stage6.STAGE6_VRP or stage6.UNPINNED)[:12]}…, "
          f"checker {stage6.FROZEN_CHECKER[:12]}… (đã nghiệm thu); scipy {scipy.__version__}"
          + ("" if scipy.__version__ == SCIPY_PIN else f" (KHÁC bản ghim {SCIPY_PIN})") + ".",
          f"Đơn vị: trung bình {ns} seed mỗi instance (n = {len(insts)}). d = (P̄_A − P̄_B)/P̄_B, A là cấu hình gần ALNS-DAOB hơn "
          "(d > 0: A tốt hơn). Stage 6 là phân tích cơ chế hậu kiểm: không chọn lại thuật toán, không đổi kết luận Stage 5.",
          "Chuỗi so sánh đánh giá tác động CÓ ĐIỀU KIỆN theo từng cấu hình; không diễn giải các chênh lệch là đóng góp độc lập, phổ quát "
          "của từng thành phần (các thành phần có thể tương tác).", ""]

    # Bảng A
    L += [f"## Bảng A. Chất lượng lời giải{tag}", "",
          "| Cấu hình | Lợi nhuận TB | Doanh thu TB | Chi phí định tuyến TB | Đơn nhận TB | Chênh so với V0 (TB theo instance) |",
          "|---|---|---|---|---|---|"]
    for lab in stage6.LABELS:
        v = [st.mean(mean(T, lab, i, c) for i in insts) for c in ("profit", "value", "cost", "accepted")]
        gap = st.mean((mean(T, lab, i) - mean(T, "V0_DAOB", i)) / mean(T, "V0_DAOB", i) for i in insts)
        L.append(f"| {NAME[lab]} | {v[0]:,.1f} | {v[1]:,.1f} | {v[2]:,.1f} | {v[3]:.2f} | {'—' if lab == 'V0_DAOB' else pct(gap)} |")

    # Bảng B
    L += ["", f"## Bảng B. Hành vi tìm kiếm (trung bình theo lần chạy){tag}", "",
          "Định nghĩa (đặc tả Mục 6): *gỡ / lần tái thiết* = số yêu cầu bị gỡ / số lần gọi sửa chữa; *tái thiết thành công* = mọi cam kết "
          "bị gỡ được khôi phục (V3, V4, V5 tính cả PAR); *đơn mới / lần thành công* = số đơn mới được xếp thêm trong tái thiết (trước "
          "`local_improve`); *chèn đơn mới trước cam kết* = số lần sửa chữa chèn một đơn mới khi còn cam kết chưa khôi phục, trên một lần "
          "gọi sửa chữa; *best mới* = ứng viên tạo lời giải tốt nhất mới / vòng tìm kiếm; *thời gian tái thiết* = sửa chữa (+ PAR) mỗi lần "
          "gọi. V5 tính cả vòng JCAR ở vòng tìm kiếm và best mới.", "",
          "| Cấu hình | Gỡ / lần tái thiết | Tái thiết thành công | Đơn mới / lần thành công | Chèn đơn mới trước cam kết / lần "
          "| Best mới / vòng | Vòng / epoch | Thời gian tái thiết (ms) |", "|---|---|---|---|---|---|---|---|"]
    for lab in stage6.LABELS:
        rr = [r for cells in T[lab].values() for r in cells]
        ms = st.mean(1e3 * num(r, "s6_reconstruct_seconds") / num(r, "repair_attempts") for r in rr if num(r, "repair_attempts") > 0)
        L.append(f"| {NAME[lab]} | {rate(rr, 'nb_removed', 'repair_attempts'):.2f} | {100 * rate(rr, 's6_reconstructions', 'repair_attempts'):.1f}% "
                 f"| {rate(rr, 's6_new_admitted', 's6_reconstructions'):.3f} | {rate(rr, 's6_new_before_com', 'repair_attempts'):.3f} "
                 f"| {100 * rate(rr, 'new_best_candidates', 'search_iterations'):.2f}% | {rate(rr, 'iterations', 'epochs'):,.0f} | {ms:.3f} |")
    v4 = [r for cells in T["V4_RULES_PAR"].values() for r in cells]
    calls = [0.0, 0.0, 0.0]
    for r in v4:
        for k, x in enumerate(str(r.get("s6_rule_calls", "[0,0,0]")).strip("[]").split(",")):
            calls[k] += float(x)
    tot = sum(calls) or 1.0
    L += ["", f"V4: tỉ lệ gọi R1 / R2 / R3 = {calls[0] / tot:.3f} / {calls[1] / tot:.3f} / {calls[2] / tot:.3f}."]

    # Kiểm định
    prim = compare(T, PRIMARY[0], PRIMARY[1], insts)
    p_t, p_lo, p_hi = tost(prim["d"])
    sec = [compare(T, a, b, insts) for a, b, _ in SECONDARY]
    adj = holm([c["p"] for c in sec])
    ref = compare(T, REFERENCE[0], REFERENCE[1], insts)
    L += ["", f"## Bảng C. Kiểm định chính: {NAME[PRIMARY[0]]} so với {NAME[PRIMARY[1]]}{tag}", "",
          f"Câu hỏi: {PRIMARY[2]}. Một phép kiểm định, mức 0,05, không hiệu chỉnh; biên tương đương ±{100 * MARGIN:.1f} %.", "",
          "| Số đo | Giá trị |", "|---|---|",
          f"| d trung bình / trung vị | {pct(prim['delta'])} / {pct(prim['median'])} |",
          f"| Hodges–Lehmann θ̂ (KTC 90 %) | {pct(prim['hl'])} ({pct(prim['ci'][0])} … {pct(prim['ci'][1])}) |",
          f"| Thắng / hoà / thua (V1 so với V2) | {prim['w']}/{prim['t']}/{prim['l']} |",
          f"| Wilcoxon hai phía, p | {prim['p']:.4f} |",
          f"| TOST: p phía dưới (H0 θ ≤ −0,3 %) / phía trên (H0 θ ≥ +0,3 %) | {p_lo:.4f} / {p_hi:.4f} |",
          f"| p_TOST | {p_t:.4f} |", "",
          f"**Kết luận (trường hợp đã chốt trước): {classify(prim['p'], p_t)}.**"]
    L += ["", f"## Bảng D. Các phép so sánh liền kề còn lại (Holm, họ 4) và đối chiếu{tag}", "",
          "| So sánh | Câu hỏi | d TB | d trung vị | HL θ̂ (KTC 90 %) | Thắng/hoà/thua | p | p (Holm) |", "|---|---|---|---|---|---|---|---|"]
    for (a, b, q), c, pa in zip(SECONDARY, sec, adj):
        L.append(f"| {NAME[a]} vs {NAME[b]} | {q} | {pct(c['delta'])} | {pct(c['median'])} | {pct(c['hl'])} ({pct(c['ci'][0])} … "
                 f"{pct(c['ci'][1])}) | {c['w']}/{c['t']}/{c['l']} | {c['p']:.4f} | {pa:.4f} |")
    L.append(f"| {NAME[REFERENCE[0]]} vs {NAME[REFERENCE[1]]} | {REFERENCE[2]} | {pct(ref['delta'])} | {pct(ref['median'])} | "
             f"{pct(ref['hl'])} ({pct(ref['ci'][0])} … {pct(ref['ci'][1])}) | {ref['w']}/{ref['t']}/{ref['l']} | {ref['p']:.4f} | — (mô tả) |")
    L += ["", "Lưu ý diễn giải (đặc tả Mục 5.5): một bước không có ý nghĩa thống kê hay tương đương trong ±0,3 % chỉ cho biết riêng bước đó "
          "không giải thích được phần lớn ưu thế; nhiều bước nhỏ vẫn có thể cộng lại thành ưu thế tổng thể."]

    # Phụ lục A: độ nhạy
    L += ["", f"## Phụ lục A. Độ nhạy: Wilcoxon trên Δ tuyệt đối{tag}", "",
          "| So sánh | Δ TB | Δ trung vị | p | p (Holm, họ 4) |", "|---|---|---|---|---|"]
    pa_ = compare(T, PRIMARY[0], PRIMARY[1], insts, absolute=True)
    L.append(f"| {NAME[PRIMARY[0]]} vs {NAME[PRIMARY[1]]} (chính) | {pa_['delta']:+,.1f} | {pa_['median']:+,.1f} | {pa_['p']:.4f} | — |")
    sa_ = [compare(T, a, b, insts, absolute=True) for a, b, _ in SECONDARY]
    for (a, b, _), c, pa in zip(SECONDARY, sa_, holm([c["p"] for c in sa_])):
        L.append(f"| {NAME[a]} vs {NAME[b]} | {c['delta']:+,.1f} | {c['median']:+,.1f} | {c['p']:.4f} | {pa:.4f} |")

    # Phụ lục B: từng instance
    L += ["", f"## Phụ lục B. Lợi nhuận từng instance (trung bình ± độ lệch chuẩn qua {ns} seed){tag}", "",
          "| Instance | " + " | ".join(NAME[x] for x in stage6.LABELS) + " |", "|---" * (len(stage6.LABELS) + 1) + "|"]
    for i in insts:
        L.append(f"| {short_name(i)} | " + " | ".join(f"{mean(T, x, i):,.1f} ± {sd(T, x, i):,.1f}" for x in stage6.LABELS) + " |")

    # Phụ lục C: thời gian và overrun
    L += ["", f"## Phụ lục C. Thời gian lần họp và overrun{tag}", "",
          "| Cấu hình | Thời gian lần họp TB (s) | Overrun max (ms) | Lần họp > 1 ms |", "|---|---|---|---|"]
    for lab in stage6.LABELS:
        rr = [r for cells in T[lab].values() for r in cells]
        L.append(f"| {NAME[lab]} | {st.mean(num(r, 'epoch_sec_mean') for r in rr):.3f} | {1e3 * max(num(r, 'overrun_max') for r in rr):.2f} "
                 f"| {sum(int(num(r, 'overrun_epochs_1ms')) for r in rr)} |")

    # Phụ lục D: runner
    L += ["", f"## Phụ lục D. Runner của từng phần{tag}", "", "| Instance | Số lần chạy | Runner | CPU |", "|---|---|---|---|"]
    by = defaultdict(list)
    for r in rows:
        by[r["instance"]].append(r)
    for i in insts:
        rr = by[i]
        L.append(f"| {short_name(i)} | {len(rr)} | {', '.join(sorted({r.get('runner', '') or '—' for r in rr}))} "
                 f"| {'; '.join(sorted({r.get('cpu', '') for r in rr}))} |")
    text = "\n".join(L) + "\n"
    print(text)
    if out:
        open(out, "w").write(text)
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        sys.exit(2)
    try:
        sys.exit(main(*sys.argv[1:]))
    except (ReportError, stage6.DataError) as ex:
        print(f"LỖI: {ex}", file=sys.stderr)
        sys.exit(1)
