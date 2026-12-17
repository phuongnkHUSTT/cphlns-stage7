#!/usr/bin/env python3
"""Stage 7 v1.1, S7-C: bảng kết quả giá trị tái phân công theo mức khan hiếm nguồn lực (đặc tả Stage 7 v1.1, Mục S7-C).

Dùng:  python3 scripts/stage7_report.py <thư_mục_kết_quả_đã_ghép> [tệp_ra.md]

Chế độ đọc từ `stage7_mode` trong scenario.toml. production: đủ 2.700 lần chạy, cùng một commit = commit đang lập bảng, scipy
1.14.1. pilot: mọi tiêu đề gắn nhãn "PILOT — KIỂM TRA KỸ THUẬT, KHÔNG PHẢI KẾT QUẢ".

Thống kê (chốt trước khi chạy):
  - Đơn vị: instance gốc (n = 30), trung bình 10 seed. Với đội xe f và chính sách p: P̄_{f,p,i}.
  - g_FF/VF(f, i) = (P̄_{f,FF,i} − P̄_{f,VF,i}) / P̄_{f,VF,i};  g_FF/MF(f, i) tương tự với MF.
  - Họ H1 (6 phép): với mỗi f ∈ {REF, D-, T-} và mỗi mốc q ∈ {VF, MF}: Wilcoxon signed-rank hai phía trên g_FF/q(f, ·), Holm.
  - Họ H2 (2 phép, tương tác): Wilcoxon hai phía trên g_FF/VF(D-, i) − g_FF/VF(REF, i) và g_FF/VF(T-, i) − g_FF/VF(REF, i), Holm.
    Dương: lợi ích của tái phân công tăng khi khan hiếm loại xe tương ứng.
  - Mô tả: lợi nhuận, số đơn nhận và Δ tuyệt đối; phân rã đơn bị từ chối (audit=2) theo đội xe × chính sách.
  - Lưu ý diễn giải đã chốt: với một xe của một loại, MF không còn tái phân công trong cùng loại cho loại đó.
"""
import os
import statistics as st
import sys
import tomllib
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402
import stage6_report as s6r  # noqa: E402
import stage7  # noqa: E402

PILOT = s6r.PILOT
SCIPY_PIN = s6r.SCIPY_PIN
ReportError = s6r.ReportError
FLEET_NAME = {"REF": "REF (2 xe tải + 2 drone)", "D-": "D- (2 xe tải + 1 drone)", "T-": "T- (1 xe tải + 2 drone)"}
num = s6r.num
pct = s6r.pct
short_name = s6r.short_name


def mode_of(res_dir):
    p = os.path.join(res_dir, "scenario.toml")
    if not os.path.exists(p):
        raise ReportError(f"{res_dir}: thiếu scenario.toml")
    with open(p, "rb") as f:
        sc = tomllib.load(f)
    mode = sc.get("stage7_mode")
    if mode not in stage7.MODES:
        raise ReportError(f"{res_dir}: không phải kết quả Stage 7 (stage7_mode = {mode!r})")
    if sc.get("name") != stage7.MODES[mode]["prefix"]:
        raise ReportError(f"{res_dir}: cần kết quả đã ghép đủ ({stage7.MODES[mode]['prefix']}), không phải {sc.get('name')}")
    return mode, sc


def cells(rows, sc, mode):
    """C[(fleet, policy)][base_id] = các dòng; kiểm đủ đúng tập instance gốc, seed."""
    path2 = {}
    for base, g in stage7.groups(mode):
        for i in g:
            path2[i["path"]] = (base, i["fleet"])
    C = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r.get("instance") not in path2:
            raise ReportError(f"instance lạ trong kết quả: {r.get('instance')}")
        base, f = path2[r["instance"]]
        C[(f, r["config"])][base].append(r)
    bases = sorted(b for b, _ in stage7.groups(mode))
    seeds = stage7.MODES[mode]["seeds"]
    for f in stage7.FLEETS:
        for p in stage7.POLICY:
            if sorted(C[(f, p)]) != bases:
                raise ReportError(f"{f}/{p}: không đủ đúng tập instance gốc")
            for b in bases:
                if sorted(int(r["seed"]) for r in C[(f, p)][b]) != seeds:
                    raise ReportError(f"{f}/{p}/{b}: seed khác {seeds}")
    return C, bases


def m(C, f, p, b, col="profit"):
    return st.mean(num(r, col) for r in C[(f, p)][b])


def gains(C, f, q, bases):
    out = []
    for b in bases:
        base = m(C, f, q, b)
        if base <= 0:
            raise ReportError(f"lợi nhuận trung bình {f}/{q} trên {b} không dương; dừng")
        out.append((m(C, f, "FF", b) - base) / base)
    return out


def summary(d):
    lo, hi = s6r.hl_ci(d)
    w = sum(x > s6r.TOL for x in d)
    z = sum(abs(x) <= s6r.TOL for x in d)
    return {"mean": st.mean(d), "median": st.median(d), "hl": s6r.hodges_lehmann(d), "ci": (lo, hi), "w": w, "t": z, "l": len(d) - w - z,
            "p": s6r.wilcoxon_p(d)}


def main(res_dir, out=None, verify=True, head=None):
    mode, _ = mode_of(res_dir)
    M = stage7.MODES[mode]
    import scipy
    if mode == "production" and scipy.__version__ != SCIPY_PIN:
        raise ReportError(f"bảng chính thức cần scipy {SCIPY_PIN} (đang có {scipy.__version__}); dùng workflow stage7 (report)")
    scen = os.path.join(rs.ROOT, M["dir"], f"{M['prefix']}.toml")
    rows = s6r.load(res_dir, scen, verify)
    if len(rows) != M["runs"]:
        raise ReportError(f"số lần chạy {len(rows)} khác thiết kế {mode} {M['runs']}")
    rev = s6r.same_commit(rows, mode, head)
    sc = rs.load_scenario(scen)
    C, bases = cells(rows, sc, mode)
    tag = f" [{PILOT}]" if mode == "pilot" else ""
    n = len(bases)
    L = [f"# Stage 7 / S7-C: {'KẾT QUẢ CHÍNH THỨC' if mode == 'production' else PILOT} — giá trị tái phân công khi nguồn lực khan hiếm", ""]
    if mode == "pilot":
        L += [f"> **{PILOT}.** {n} instance gốc × 9 tổ hợp × {len(M['seeds'])} seed ({len(rows)} lần chạy). Kiểm định với n = {n} không có "
              "ý nghĩa; chỉ kiểm tra quy trình. Không dùng để chọn hay chỉnh bất cứ gì, không trích dẫn.", ""]
    L += [f"Commit `{rev}`; chế độ `{mode}`; {len(rows)} lần chạy; bản dịch `vrp` {(stage7.stage6.STAGE6_VRP or stage7.stage6.UNPINNED)[:12]}…; "
          f"scipy {scipy.__version__}" + ("" if scipy.__version__ == SCIPY_PIN else f" (KHÁC bản ghim {SCIPY_PIN})") + ".",
          "Thuật toán: ALNS-DAOB đóng băng (Standard, τ = 1,0 s/epoch), ba chính sách VF / MF / FF. Đội xe D-, T- là biến thể của cùng "
          "instance gốc, chỉ đổi số xe. Đơn vị: instance gốc, trung bình các seed. g_FF/q = (P̄_FF − P̄_q)/P̄_q.", ""]

    # Bảng E: mô tả
    L += [f"## Bảng E. Lợi nhuận và số đơn nhận theo đội xe × chính sách{tag}", "",
          "| Đội xe | Chính sách | Lợi nhuận TB | Đơn nhận TB | Chi phí TB |", "|---|---|---|---|---|"]
    for f in stage7.FLEETS:
        for p in ("VF", "MF", "FF"):
            v = [st.mean(m(C, f, p, b, c) for b in bases) for c in ("profit", "accepted", "cost")]
            L.append(f"| {FLEET_NAME[f]} | {p} | {v[0]:,.1f} | {v[1]:.2f} | {v[2]:,.1f} |")

    # Bảng F: họ H1
    fam = []
    for f in stage7.FLEETS:
        for q in ("VF", "MF"):
            fam.append((f, q, summary(gains(C, f, q, bases))))
    adj = s6r.holm([x[2]["p"] for x in fam])
    L += ["", f"## Bảng F. Lợi ích của Fully-flexible trong từng đội xe (họ H1, 6 phép, Holm){tag}", "",
          "| Đội xe | So với | g TB | g trung vị | HL θ̂ (KTC 90 %) | Thắng/hoà/thua | Δ lợi nhuận TB | Δ đơn nhận TB | p | p (Holm) |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for (f, q, s), pa in zip(fam, adj):
        dprof = st.mean(m(C, f, "FF", b) - m(C, f, q, b) for b in bases)
        dacc = st.mean(m(C, f, "FF", b, "accepted") - m(C, f, q, b, "accepted") for b in bases)
        L.append(f"| {FLEET_NAME[f]} | {q} | {pct(s['mean'])} | {pct(s['median'])} | {pct(s['hl'])} ({pct(s['ci'][0])} … {pct(s['ci'][1])}) "
                 f"| {s['w']}/{s['t']}/{s['l']} | {dprof:+,.1f} | {dacc:+.2f} | {s['p']:.4f} | {pa:.4f} |")
    L += ["", "Lưu ý diễn giải (chốt trước): ở D- chỉ có một drone, ở T- chỉ có một xe tải; khi đó MF không còn phép tái phân công trong "
          "cùng loại cho loại xe đó, nên khác biệt MF–VF ở loại xe này về cấu trúc phải bằng không. g_FF/MF ở D- và T- vì vậy đo chủ yếu "
          "giá trị của tái phân công khác loại."]

    # Bảng G: họ H2
    ref = gains(C, "REF", "VF", bases)
    inter = []
    for f in ("D-", "T-"):
        g = gains(C, f, "VF", bases)
        inter.append((f, summary([a - b for a, b in zip(g, ref)])))
    adj2 = s6r.holm([x[1]["p"] for x in inter])
    L += ["", f"## Bảng G. Tương tác: lợi ích FF/VF thay đổi thế nào khi khan hiếm (họ H2, 2 phép, Holm){tag}", "",
          "| So sánh | Chênh g TB (điểm %) | Chênh g trung vị | HL θ̂ (KTC 90 %) | Tăng/hoà/giảm | p | p (Holm) |", "|---|---|---|---|---|---|---|"]
    for (f, s), pa in zip(inter, adj2):
        L.append(f"| g_FF/VF({f}) − g_FF/VF(REF) | {pct(s['mean'])} | {pct(s['median'])} | {pct(s['hl'])} ({pct(s['ci'][0])} … {pct(s['ci'][1])}) "
                 f"| {s['w']}/{s['t']}/{s['l']} | {s['p']:.4f} | {pa:.4f} |")
    L += ["", "Dương: lợi ích tương đối của tái phân công lớn hơn khi thiếu loại xe tương ứng. Bảng F cho mức tuyệt đối để tránh hiểu sai "
          "do mẫu số (lợi nhuận VF) nhỏ đi khi đội xe nhỏ."]

    # Bảng H: phân rã đơn bị từ chối
    T = {f"{f}/{p}": {b: C[(f, p)][b] for b in bases} for f in stage7.FLEETS for p in ("VF", "MF", "FF")}
    L += ["", f"## Bảng H. Phân rã đơn bị từ chối theo đội xe × chính sách (mô tả){tag}", "",
          "Cùng định nghĩa năm nhóm với Bảng B2 của S7-A.", ""]
    L += s6r.rej_rows(T, list(T), bases, lambda x: x)

    # Phụ lục: từng instance (FF/VF theo đội xe)
    L += ["", f"## Phụ lục E. g_FF/VF theo từng instance gốc{tag}", "", "| Instance gốc | REF | D- | T- |", "|---|---|---|---|"]
    gs = {f: gains(C, f, "VF", bases) for f in stage7.FLEETS}
    for k, b in enumerate(bases):
        L.append(f"| {b.split('_')[0]} | " + " | ".join(pct(gs[f][k]) for f in stage7.FLEETS) + " |")
    L += ["", f"## Phụ lục F. Thời gian lần họp và overrun{tag}", "", "| Đội xe/chính sách | Thời gian lần họp TB (s) | Overrun max (ms) | Lần họp > 1 ms |",
          "|---|---|---|---|"]
    for key, cell in T.items():
        rr = [r for b in bases for r in cell[b]]
        L.append(f"| {key} | {st.mean(num(r, 'epoch_sec_mean') for r in rr):.3f} | {1e3 * max(num(r, 'overrun_max') for r in rr):.2f} "
                 f"| {sum(int(num(r, 'overrun_epochs_1ms')) for r in rr)} |")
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
    except (ReportError, stage7.DataError) as ex:
        print(f"LỖI: {ex}", file=sys.stderr)
        sys.exit(1)
