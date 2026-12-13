#!/usr/bin/env python3
"""rc8: sinh kịch bản (đầy đủ + 12 phần theo instance + lịch khối) cho các giai đoạn 2–4 của đặc tả RC8 v1.2.1, Mục 12.

Dùng:
  python3 scripts/rc8_stage.py stage2 <kết_quả_calibration_alns_720> <tau_short> <tau_standard>
      Top-3 cấu hình ALNS theo MeanRPD của 720 lần fixed-iteration (cùng quy tắc select_alns.py) → kịch bản rc8_stage2:
      3 cấu hình × 2 ngân sách × 12 instance × seed 1–5 = 360 lần, ALNS-DAOB (alns_branch = 0).
  python3 scripts/rc8_stage.py stage3 <kết_quả_rc8_stage2_đã_ghép>
      Chọn cấu hình ALNS của từng ngân sách (MeanRPD nhỏ nhất trong ba cấu hình của ngân sách đó; hoà giữ cấu hình xếp hạng cao
      hơn ở calibration) → scenarios/rc8/alns_selected.json và kịch bản rc8_stage3 (Standard, seed 1–5): Full, ALNS-DAOB,
      ALNS-M5/M2/JCAR × H ∈ {27, 100} = 480 lần.
  python3 scripts/rc8_stage.py stage4 <H>
      Kịch bản rc8_stage4: Standard seed 6–10 (Full, DAOB, M5, M2, JCAR với H đã chọn) = 300 lần và Short seed 1–10 (Full, DAOB,
      M5, JCAR) = 480 lần; tổng 780.

Mọi kịch bản: fixed_time, `jobs = 1`, chạy theo khối (instance, seed, ngân sách) với lịch xoay vòng định trước
(`make_schedule.py`). Tệp ghi vào `scenarios/rc8/`; commit các tệp này TRƯỚC khi chạy workflow tương ứng.
Nhãn cấu hình: `<phương_pháp>_<ngân_sách>`, ví dụ `FULL_std`, `DAOB_short`, `M4_H27_std`, `T2_short`.
"""
import csv
import json
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_schedule  # noqa: E402
import run_scenario as rs  # noqa: E402
import verify_results  # noqa: E402

ROOT = rs.ROOT
OUT = os.path.join(ROOT, "scenarios", "rc8")
KEYS = ("alns_rho", "alns_segment", "alns_eta", "alns_delta", "alns_meta")
BASE = {"gamma": 0.25, "n_jcar": 27, "n_anc": 8, "k": 4}
BRANCH = {"M5": 5, "M2": 2, "M4": 4}
H_SURVEY = (27, 100)
# Mục 12.5: ngưỡng overrun chính thức, chốt từ pilot-ft-final rc7.1 (0 lần họp vượt 1 ms, max 0,07 ms trên 7 056 lần họp) trước khi
# xem kết quả RC8: tỉ lệ lần họp o > 1 ms và P99(o) theo (cấu hình, phương pháp); max(o) theo từng lần chạy; phân số của τ.
OVERRUN = {"rate_1ms_max": 0.01, "p99_frac_max": 0.05, "max_frac_max": 0.25}


def instances():
    sc = rs.load_scenario(os.path.join(ROOT, "scenarios", "calibration_alns.toml"))
    if len(sc["instances"]) != 12:
        sys.exit("LỖI: calibration phải có đúng 12 instance")
    return sc["instances"]


def fmt(v):
    return str(v) if not isinstance(v, str) else f'"{v}"'


def write_scenario(name, desc, configs, insts, time_limit, comment):
    """Ghi kịch bản đầy đủ + 12 phần theo instance + lịch; trả đường dẫn kịch bản đầy đủ."""
    os.makedirs(OUT, exist_ok=True)

    def text(nm, out_dir, sched, inst_list, note):
        lines = [f"# {note}", f"# {comment}", f'name = "{nm}"', f'description = "{desc}"', 'budget_mode = "fixed_time"',
                 f"time_limit = {time_limit}", 'methods = ["alns"]', "seeds = [1, 2, 3, 4, 5]", "keep_solutions = true", "jobs = 1",
                 f'output_dir = "{out_dir}"', f'schedule = "{sched}"'] + ([f'part_of = "{name}"'] if nm != name else []) + ["", "[params]"]
        lines += [f"{k} = {fmt(v)}" for k, v in BASE.items()]
        lines += ["", "[overrun]"] + [f"{k} = {v}" for k, v in OVERRUN.items()]
        for c in configs:
            lines += ["", "[[configs]]"] + [f"{k} = {json.dumps(v) if isinstance(v, list) else fmt(v)}" for k, v in c.items()]
        for inst in inst_list:
            lines += ["", "[[instances]]", f'path = "{inst["path"]}"', f'sha256 = "{inst["sha256"]}"']
        return "\n".join(lines) + "\n"

    full = os.path.join(OUT, f"{name}.toml")
    open(full, "w").write(text(name, f"results/{name}", f"scenarios/rc8/{name}_schedule.csv", insts,
                               "rc8: KỊCH BẢN ĐẦY ĐỦ (dùng để ghép và nghiệm thu), sinh bởi scripts/rc8_stage.py"))
    parts = []
    for k, inst in enumerate(insts, 1):
        p = os.path.join(OUT, f"{name}_part{k}.toml")
        open(p, "w").write(text(f"{name}_part{k}", f"results/{name}_part{k}", f"scenarios/rc8/{name}_part{k}_schedule.csv", [inst],
                                f"rc8: PHẦN {k}/12 (instance {k}) của {name}, sinh bởi scripts/rc8_stage.py"))
        parts += [p, os.path.join(OUT, f"{name}_part{k}_schedule.csv")]
    make_schedule.main([full, os.path.join(OUT, f"{name}_schedule.csv")] + parts)
    n = len(rs.job_grid(rs.load_scenario(full)))
    print(f"{full}: {n} lần chạy")
    return full, n


def require_verified(scenario, res_dir):
    """Chỉ chọn trên kết quả ĐÃ NGHIỆM THU: verify_results.py phải PASS với đúng kịch bản (đủ đúng lưới instance × seed × cấu hình,
    checker đạt, toàn vẹn CSV/JSONL/lời giải, tham số khớp). Trả các dòng kết quả."""
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = verify_results.main(scenario, res_dir)
    if code != 0:
        print(buf.getvalue()[-3000:])
        sys.exit(f"KHÔNG CHỌN: {res_dir} chưa nghiệm thu được với {os.path.relpath(scenario, ROOT)}")
    with open(os.path.join(res_dir, "results.csv")) as f:
        return list(csv.DictReader(f))


def require_grid(rows, labels, n_inst=12, seeds=(1, 2, 3, 4, 5)):
    """Mỗi nhãn phải có đúng n_inst instance × đúng tập seed, mỗi ô đúng một lần chạy ok."""
    cells = defaultdict(list)
    for r in rows:
        if r["config"] in labels:
            cells[(r["config"], r["instance"])].append(int(r["seed"]))
    insts = sorted({i for _, i in cells})
    if len(insts) != n_inst:
        sys.exit(f"KHÔNG CHỌN: cần {n_inst} instance, có {len(insts)}")
    for c in labels:
        for i in insts:
            got = sorted(cells.get((c, i), []))
            if got != sorted(seeds):
                sys.exit(f"KHÔNG CHỌN: {c} trên {i} có seed {got}, cần {sorted(seeds)}")


def mean_rpd(rows, labels):
    """MeanRPD (%) của từng nhãn, tham chiếu = trung bình theo seed tốt nhất trong `labels` ở mỗi instance. Dừng nếu tham chiếu ≤ 0."""
    prof = defaultdict(list)
    for r in rows:
        if r["config"] in labels:
            if r["status"] != "ok":
                sys.exit(f"LỖI: {r['config']} {r['instance']} s{r['seed']} chưa đạt ({r['status']})")
            prof[(r["config"], r["instance"])].append(float(r["profit"]))
    insts = sorted({i for _, i in prof})
    mean = {k: statistics.mean(v) for k, v in prof.items()}
    for c in labels:
        for i in insts:
            if (c, i) not in mean:
                sys.exit(f"LỖI: thiếu {c} trên {i}")
    best = {i: max(mean[(c, i)] for c in labels) for i in insts}
    if any(b <= 0 for b in best.values()):
        sys.exit("KHÔNG CHỐT: lợi nhuận tham chiếu ≤ 0 ở ít nhất một instance")
    return {c: statistics.mean((best[i] - mean[(c, i)]) / best[i] * 100 for i in insts) for c in labels}, len(insts)


def stage2(calib_dir, tau_short, tau_std):
    calib = os.path.join(ROOT, "scenarios", "calibration_alns.toml")
    rows = require_verified(calib, calib_dir)
    order = [c["label"] for c in rs.load_scenario(calib)["configs"]]
    if len(order) != 12 or set(order) != {r["config"] for r in rows}:
        sys.exit("KHÔNG CHỌN: kết quả calibration không đúng 12 cấu hình của kịch bản")
    require_grid(rows, order)
    params = {}
    for r in rows:
        params[r["config"]] = {k: float(r[f"cfg_{k}"]) if "." in r[f"cfg_{k}"] else int(r[f"cfg_{k}"]) for k in KEYS}
    # cùng quy tắc select_alns.py: MeanRPD với tham chiếu = tốt nhất trong lưới; hoà (1e-9) thì cấu hình đứng trước
    prof = defaultdict(list)
    for r in rows:
        if r["status"] != "ok":
            sys.exit(f"LỖI: calibration có lần chạy chưa đạt: {r['config']} {r['instance']} s{r['seed']}")
        prof[(r["config"], r["instance"])].append(float(r["profit"]))
    insts = sorted({i for _, i in prof})
    mean = {k: statistics.mean(v) for k, v in prof.items()}
    best = {i: max(mean[(c, i)] for c in order) for i in insts}
    rpd = {c: statistics.mean((best[i] - mean[(c, i)]) / max(1.0, abs(best[i])) * 100 for i in insts) for c in order}
    top3 = sorted(order, key=lambda c: (round(rpd[c], 9), order.index(c)))[:3]
    os.makedirs(OUT, exist_ok=True)
    json.dump({"top3": [{"rank": k + 1, "config": c, "mean_rpd_fi": rpd[c], **params[c]} for k, c in enumerate(top3)],
               "tau_short": tau_short, "tau_standard": tau_std, "source": os.path.abspath(calib_dir)},
              open(os.path.join(OUT, "top3.json"), "w"), ensure_ascii=False, indent=1)
    configs = []
    for bud, tau in (("short", tau_short), ("std", tau_std)):
        for k, c in enumerate(top3, 1):
            configs.append({"label": f"T{k}_{bud}", "time_limit": tau, "alns_branch": 0, **params[c]})
    return write_scenario("rc8_stage2", "RC8 stage 2: top-3 ALNS configurations under fixed time", configs, instances(), tau_std,
                          f"Top-3 calibration ALNS (FI): {', '.join(top3)}; τ_short = {tau_short} s, τ_standard = {tau_std} s")


def stage3(stage2_dir):
    top = json.load(open(os.path.join(OUT, "top3.json")))
    rows = require_verified(os.path.join(OUT, "rc8_stage2.toml"), stage2_dir)
    require_grid(rows, [f"T{k}_{b}" for k in (1, 2, 3) for b in ("short", "std")])
    selected = {"tau_short": top["tau_short"], "tau_standard": top["tau_standard"]}
    lines = ["# RC8 giai đoạn 2: chọn cấu hình ALNS theo fixed-time (MeanRPD nhỏ nhất trong từng ngân sách)", ""]
    for bud in ("short", "std"):
        labels = [f"T{k}_{bud}" for k in (1, 2, 3)]
        rpd, n = mean_rpd(rows, labels)
        chosen = min(labels, key=lambda c: (round(rpd[c], 9), labels.index(c)))
        rank = int(chosen[1])
        cfg = {k: v for k, v in top["top3"][rank - 1].items() if k in KEYS}
        selected["short" if bud == "short" else "standard"] = {"rank": rank, **cfg}
        lines += [f"## Ngân sách {bud} (τ = {top['tau_short' if bud == 'short' else 'tau_standard']} s), {n} instance", "",
                  "| Cấu hình | " + " | ".join(KEYS) + " | MeanRPD (%) |", "|---|" + "---|" * (len(KEYS) + 1)]
        for c in labels:
            t = top["top3"][int(c[1]) - 1]
            lines.append(f"| {c}{' **(chọn)**' if c == chosen else ''} | " + " | ".join(str(t[k]) for k in KEYS) + f" | {rpd[c]:.4f} |")
        lines.append("")
    json.dump(selected, open(os.path.join(OUT, "alns_selected.json"), "w"), ensure_ascii=False, indent=1)
    open(os.path.join(OUT, "alns_selected.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    std = selected["standard"]
    cfg_std = {k: std[k] for k in KEYS}
    configs = [{"label": "FULL_std", "methods": ["full"]}, {"label": "DAOB_std", "alns_branch": 0, **cfg_std}]
    for h in H_SURVEY:
        for m, code in BRANCH.items():
            configs.append({"label": f"{m}_H{h}_std", "alns_branch": code, "alns_h": h, **cfg_std})
    return write_scenario("rc8_stage3", "RC8 stage 3: H survey + Standard seeds 1-5", configs, instances(), selected["tau_standard"],
                          "Standard; Full, ALNS-DAOB, ALNS-M5/M2/JCAR × H ∈ {27, 100}; seed 1–5; chọn H bằng select_h.py")


def stage4(h):
    sel = json.load(open(os.path.join(OUT, "alns_selected.json")))
    cs = {k: sel["short"][k] for k in KEYS}
    cd = {k: sel["standard"][k] for k in KEYS}
    s610, s110 = [6, 7, 8, 9, 10], list(range(1, 11))
    configs = [{"label": "FULL_std", "methods": ["full"], "seeds": s610},
               {"label": "DAOB_std", "alns_branch": 0, "seeds": s610, **cd}]
    configs += [{"label": f"{m}_H{h}_std", "alns_branch": BRANCH[m], "alns_h": h, "seeds": s610, **cd} for m in ("M5", "M2", "M4")]
    configs += [{"label": "FULL_short", "methods": ["full"], "seeds": s110, "time_limit": sel["tau_short"]},
                {"label": "DAOB_short", "alns_branch": 0, "seeds": s110, "time_limit": sel["tau_short"], **cs}]
    configs += [{"label": f"{m}_H{h}_short", "alns_branch": BRANCH[m], "alns_h": h, "seeds": s110, "time_limit": sel["tau_short"], **cs}
                for m in ("M5", "M4")]
    return write_scenario("rc8_stage4", "RC8 stage 4: Standard seeds 6-10 + Short seeds 1-10", configs, instances(), sel["tau_standard"],
                          f"H = {h}; Standard seed 6–10 (Full, DAOB, M5, M2, JCAR) + Short seed 1–10 (Full, DAOB, M5, JCAR)")


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "stage2" and len(argv) == 4:
        ts, td = float(argv[2]), float(argv[3])
        if not (0 < ts < td):
            sys.exit("LỖI: cần 0 < τ_short < τ_standard")
        stage2(argv[1], ts, td)
    elif cmd == "stage3" and len(argv) == 2:
        stage3(argv[1])
    elif cmd == "stage4" and len(argv) == 2:
        h = int(argv[1])
        if h not in H_SURVEY:
            sys.exit("LỖI: H phải là một giá trị đã khảo sát (27 hoặc 100)")
        stage4(h)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
