#!/usr/bin/env python3
"""Stage 5: sinh kịch bản đánh giá chính thức trên 30 instance test (đặc tả Stage 5 v1.0).

Dùng:  python3 scripts/stage5.py [--core]
  Đọc danh sách instance test từ dataset/solomon_v3/test/SHA256SUMS.txt (dòng "<sha256>  <đường_dẫn>"), kiểm SHA-256 từng tệp,
  rồi ghi vào scenarios/stage5/:
    stage5_std   : Standard τ = 1,0 s, seed 1–10; khối = (instance, seed) gồm Full CP-HLNS, ALNS-DAOB × {FF, MF, VF}
                   [+ ALNS-M5/M2/JCAR, H = 100, chính sách FF nếu không có --core]
    stage5_short : Short τ = 0,2 s, seed 1–10; Full CP-HLNS, ALNS-DAOB × {FF, MF, VF} [+ ALNS-M5/JCAR]
    stage5_greedy: Greedy-PAR (tất định, không phụ thuộc ngân sách), seed 1
  Mỗi kịch bản fixed-time có kịch bản đầy đủ, một phần cho mỗi instance và lịch khối xoay vòng định trước (LF). Mọi kịch bản ghim
  SHA-256 của bản dịch `vrp` và của checker đã đóng băng (`expect_vrp_sha256`, `expect_checker_sha256`).
Tham số lấy từ biên bản đóng băng sau RC8; không đọc kết quả nào.
"""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_schedule  # noqa: E402
import run_scenario as rs  # noqa: E402

ROOT = rs.ROOT
OUT = os.path.join(ROOT, "scenarios", "stage5")
MANIFEST = os.path.join(ROOT, "dataset", "solomon_v3", "test", "SHA256SUMS.txt")

# --- biên bản đóng băng sau RC8 ---
FROZEN_VRP = "6fdfa2ffa8ca91a12ea7fe245aed271f29dfd6c6f705cd617f5b7d333d192b41"
FROZEN_CHECKER = "b332aca659645313b10d19d9d5b183272e800e9edac6145fd59cee2604612d7c"
BASE = {"gamma": 0.25, "n_jcar": 27, "n_anc": 8, "k": 4}
TAU = {"std": 1.0, "short": 0.2}
ALNS = {"std": {"alns_rho": 0.3, "alns_segment": 100, "alns_eta": 0.8, "alns_delta": 100, "alns_meta": 1},
        "short": {"alns_rho": 0.3, "alns_segment": 100, "alns_eta": 0.2, "alns_delta": 100, "alns_meta": 0}}
H = 100
SEEDS = list(range(1, 11))
POLICIES = {"FF": 0, "MF": 1, "VF": 2}
OVERRUN = {"rate_1ms_max": 0.01, "p99_frac_max": 0.05, "max_frac_max": 0.25}
ABLATION = {"std": [("M5", 5), ("M2", 2), ("M4", 4)], "short": [("M5", 5), ("M4", 4)]}


def instances(manifest=MANIFEST):
    if not os.path.exists(manifest):
        sys.exit(f"LỖI: chưa có {os.path.relpath(manifest, ROOT)} (bàn giao 30 instance test kèm SHA-256)")
    out = []
    for line in open(manifest):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sha, path = line.split(None, 1)
        path = path.strip().lstrip("*")
        full = os.path.join(ROOT, path)
        if not os.path.exists(full):
            sys.exit(f"LỖI: thiếu {path}")
        got = hashlib.sha256(open(full, "rb").read()).hexdigest()
        if got != sha:
            sys.exit(f"LỖI: SHA-256 của {path} không khớp danh sách bàn giao")
        out.append({"path": path, "sha256": sha})
    return out


def configs(budget, core):
    tau, alns = TAU[budget], ALNS[budget]
    cfgs = [{"label": f"FULL_{budget}", "methods": ["full"], "policy": 0}]
    cfgs += [{"label": f"DAOB_{p}_{budget}", "alns_branch": 0, "policy": code, **alns} for p, code in POLICIES.items()]
    if not core:
        cfgs += [{"label": f"{m}_H{H}_{budget}", "alns_branch": code, "alns_h": H, "policy": 0, **alns} for m, code in ABLATION[budget]]
    return cfgs, tau


def fmt(v):
    return json.dumps(v) if isinstance(v, (list, str)) else str(v)


def text(name, desc, cfgs, insts, budget_mode, tau, sched, part_of, seeds):
    L = [f"# Stage 5 (đặc tả Stage 5 v1.0) — sinh bởi scripts/stage5.py; KHÔNG sửa tay", f'name = "{name}"', f'description = "{desc}"',
         f'budget_mode = "{budget_mode}"']
    L += [f"time_limit = {tau}"] if budget_mode == "fixed_time" else ["max_iterations = 1000"]
    L += [f"seeds = {fmt(seeds)}", 'methods = ["alns"]', "keep_solutions = true", "jobs = 1", f'output_dir = "results/{name}"',
          f'expect_vrp_sha256 = "{FROZEN_VRP}"', f'expect_checker_sha256 = "{FROZEN_CHECKER}"']
    if sched:
        L.append(f'schedule = "{sched}"')
    if part_of:
        L.append(f'part_of = "{part_of}"')
    L += ["", "[params]"] + [f"{k} = {fmt(v)}" for k, v in BASE.items()]
    if budget_mode == "fixed_time":
        L += ["", "[overrun]"] + [f"{k} = {v}" for k, v in OVERRUN.items()]
    for c in cfgs:
        L += ["", "[[configs]]"] + [f"{k} = {fmt(v)}" for k, v in c.items()]
    for i in insts:
        L += ["", "[[instances]]", f'path = "{i["path"]}"', f'sha256 = "{i["sha256"]}"']
    return "\n".join(L) + "\n"


def to_lf(path):
    b = open(path, "rb").read()
    open(path, "wb").write(b.replace(b"\r\n", b"\n"))


def write_ft(budget, insts, core):
    name = f"stage5_{budget}"
    cfgs, tau = configs(budget, core)
    desc = f"Stage 5 test, {budget} (tau = {tau} s), seeds 1-10"
    full = os.path.join(OUT, f"{name}.toml")
    open(full, "w").write(text(name, desc, cfgs, insts, "fixed_time", tau, f"scenarios/stage5/{name}_schedule.csv", None, SEEDS))
    args = [full, os.path.join(OUT, f"{name}_schedule.csv")]
    for k, inst in enumerate(insts, 1):
        p = os.path.join(OUT, f"{name}_part{k}.toml")
        open(p, "w").write(text(f"{name}_part{k}", desc, cfgs, [inst], "fixed_time", tau, f"scenarios/stage5/{name}_part{k}_schedule.csv",
                                name, SEEDS))
        args += [p, os.path.join(OUT, f"{name}_part{k}_schedule.csv")]
    make_schedule.main(args)
    for a in args[1::2]:
        to_lf(a)
    return len(rs.job_grid(rs.load_scenario(full)))


def main(argv):
    core = "--core" in argv
    insts = instances()
    os.makedirs(OUT, exist_ok=True)
    n = {b: write_ft(b, insts, core) for b in ("std", "short")}
    g = os.path.join(OUT, "stage5_greedy.toml")
    open(g, "w").write(text("stage5_greedy", "Stage 5 test, Greedy-PAR reference", [{"label": "GREEDY", "methods": ["greedy"]}], insts,
                            "fixed_iteration", None, None, None, [1]))
    n["greedy"] = len(rs.job_grid(rs.load_scenario(g)))
    print(f"{len(insts)} instance; số lần chạy: {n}; tổng {sum(n.values())}; {'lõi (không ablation)' if core else 'đầy đủ (có ablation)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
