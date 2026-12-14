#!/usr/bin/env python3
"""Stage 5: sinh và kiểm tra kịch bản đánh giá chính thức (đặc tả Stage 5 v1.1.2).

Dùng:
  python3 scripts/stage5.py production       sinh scenarios/stage5/ (30 instance benchmark, seed 1–10, 3.930 lần chạy)
  python3 scripts/stage5.py smoke            sinh scenarios/stage5_smoke/ (3 instance calibration × seed 1–2, 81 lần chạy)
  python3 scripts/stage5.py check <mode>     kiểm dữ liệu và kịch bản đã commit (trùng từng byte với bộ chuẩn); không ghi gì
  python3 scripts/stage5.py pins <vrp>       kiểm SHA-256 của bản dịch <vrp> và checker so với giá trị đóng băng (preflight)
  python3 scripts/stage5.py parts <mode> <experiment> <chọn_phần>
                                             in danh sách phần (JSON) cho ma trận workflow; <chọn_phần> = all | 1-15 | 3,7,9

Dữ liệu đối chiếu: dataset/solomon_v3/goc_48/ (manifest.csv, SHA256SUMS.txt, README.md của bộ 48 instance gốc, đóng băng
08/12/2026; SHA-256 của manifest được ghim dưới đây). Kiểm tra bắt buộc (dừng ngay nếu sai):
  - manifest đúng SHA ghim, khớp dòng tương ứng trong SHA256SUMS.txt; đúng 48 dòng; không trùng instance_id, SHA, đường dẫn,
    họ Solomon; chia tập đúng 6 pilot / 12 calibration / 30 benchmark;
  - 6 pilot (dataset/pilot_v3/) và 12 calibration trong repo trùng từng byte với manifest;
  - production: thư mục dataset/solomon_v3/benchmark/ có ĐÚNG 30 tệp JSON của manifest (không thiếu, không thừa), SHA khớp,
    trường `split` = "benchmark", `instance_id` và `base_family_id` khớp manifest; họ Solomon của benchmark rời khỏi pilot và
    calibration; tham số sinh CHUNG giống calibration (thuộc tính riêng từng instance như source_horizon, seed, toạ độ, cửa sổ thời
    gian không so);
  - smoke: chỉ dùng calibration, không cần và không đọc tệp benchmark.
Tham số lấy từ biên bản đóng băng sau RC8; không đọc kết quả nào.
"""
import collections
import csv
import functools
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import tomllib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_schedule  # noqa: E402
import run_scenario as rs  # noqa: E402

ROOT = rs.ROOT
GOC = os.path.join(ROOT, "dataset", "solomon_v3", "goc_48")
MANIFEST = os.path.join(GOC, "manifest.csv")
SUMS = os.path.join(GOC, "SHA256SUMS.txt")
# nơi đặt từng tập trong repo (đường dẫn tương đối trong manifest gốc: <split>/<tên>.json)
SPLIT_DIR = {"pilot": "dataset/pilot_v3", "calibration": "dataset/solomon_v3/calibration", "benchmark": "dataset/solomon_v3/benchmark"}
SPLIT_N = {"pilot": 6, "calibration": 12, "benchmark": 30}

# --- biên bản đóng băng ---
FROZEN_MANIFEST = "06cf9edb6c0f47410cf4422c30d58ecd743f844d34886b9fa622937dd1eba801"
FROZEN_VRP = "6fdfa2ffa8ca91a12ea7fe245aed271f29dfd6c6f705cd617f5b7d333d192b41"
FROZEN_CHECKER = "b332aca659645313b10d19d9d5b183272e800e9edac6145fd59cee2604612d7c"
BASE = {"gamma": 0.25, "n_jcar": 27, "n_anc": 8, "k": 4}
TAU = {"std": 1.0, "short": 0.2}
ALNS = {"std": {"alns_rho": 0.3, "alns_segment": 100, "alns_eta": 0.8, "alns_delta": 100, "alns_meta": 1},
        "short": {"alns_rho": 0.3, "alns_segment": 100, "alns_eta": 0.2, "alns_delta": 100, "alns_meta": 0}}
H = 100
POLICIES = {"FF": 0, "MF": 1, "VF": 2}
OVERRUN = {"rate_1ms_max": 0.01, "p99_frac_max": 0.05, "max_frac_max": 0.25}
ABLATION = {"std": [("M5", 5), ("M2", 2), ("M4", 4)], "short": [("M5", 5), ("M4", 4)]}

MODES = {
    # production: 30 benchmark × 10 seed; smoke: 3 calibration (một mỗi họ C/R/RC loại 1, chọn trước theo tên) × 2 seed
    "production": {"dir": "scenarios/stage5", "prefix": "stage5", "seeds": list(range(1, 11)), "runs": {"std": 2100, "short": 1800, "greedy": 30}},
    "smoke": {"dir": "scenarios/stage5_smoke", "prefix": "stage5_smoke", "seeds": [1, 2], "runs": {"std": 42, "short": 36, "greedy": 3},
              "ids": ["C102_s1_d60_P1_t2_d2_e300_c0.4_L1800", "R102_s1_d60_P1_t2_d2_e300_c0.4_L1800", "RC102_s1_d60_P1_t2_d2_e300_c0.4_L1800"]},
}
EXPERIMENTS = ("greedy", "short", "std")


class DataError(Exception):
    pass


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def manifest_rows(manifest=MANIFEST, sums=SUMS, frozen=FROZEN_MANIFEST):
    """Đọc manifest 48 instance và kiểm tính toàn vẹn của chính nó."""
    if not os.path.exists(manifest):
        raise DataError(f"thiếu {os.path.relpath(manifest, ROOT)}")
    got = sha(manifest)
    if got != frozen:
        raise DataError(f"manifest.csv có SHA-256 {got}, khác giá trị đóng băng {frozen}")
    listed = {}
    for line in open(sums):
        if line.strip():
            h, p = line.split(None, 1)
            listed[p.strip().lstrip("*").removeprefix("./")] = h
    if listed.get("manifest.csv") != got:
        raise DataError("manifest.csv không khớp dòng tương ứng trong SHA256SUMS.txt của bộ gốc")
    rows = list(csv.DictReader(open(manifest, newline="")))
    if len(rows) != 48:
        raise DataError(f"manifest có {len(rows)} dòng, cần đúng 48")
    for k in ("instance_id", "sha256", "relative_path", "source"):
        c = collections.Counter(r[k] for r in rows)
        dup = [v for v, n in c.items() if n > 1]
        if dup:
            raise DataError(f"manifest trùng {k}: {dup[:5]}")
    cnt = collections.Counter(r["split"] for r in rows)
    if dict(cnt) != SPLIT_N:
        raise DataError(f"manifest chia tập {dict(cnt)}, cần {SPLIT_N}")
    for r in rows:
        if r["relative_path"] != f"{r['split']}/{r['instance_id']}.json":
            raise DataError(f"manifest: đường dẫn {r['relative_path']} không khớp split/instance_id")
        if listed.get(r["relative_path"]) != r["sha256"]:
            raise DataError(f"manifest: SHA của {r['relative_path']} không khớp SHA256SUMS.txt")
    fams = {s: {r["source"] for r in rows if r["split"] == s} for s in SPLIT_N}
    if fams["benchmark"] & (fams["pilot"] | fams["calibration"]) or fams["pilot"] & fams["calibration"]:
        raise DataError("họ Solomon của các tập không rời nhau")
    return rows


def repo_path(r):
    return f"{SPLIT_DIR[r['split']]}/{r['instance_id']}.json"


def common_params(d):
    """Tham số sinh CHUNG (phải giống nhau giữa các tập). Bỏ các thuộc tính riêng từng instance: source, source_horizon, seed,
    toạ độ, cửa sổ thời gian, giá trị từng yêu cầu."""
    sc = {k: v for k, v in d["scenario"].items() if k not in ("source", "source_horizon")}
    req = d["requests"]
    return {"format_version": d["format_version"], "units": d["units"], "horizon_s": d["horizon_s"],
            "decision_interval_s": d["decision_interval_s"], "pickup_to_depot_limit_s": d["pickup_to_depot_limit_s"],
            "depot": d["depot"], "fleets": d["fleets"], "scenario": sc, "keys": sorted(d), "request_keys": sorted(req[0]) if req else [],
            "n_requests": len(req), "n_dynamic": sum(x["release_s"] > 0 for x in req)}


def check_file(r):
    p = os.path.join(ROOT, repo_path(r))
    if not os.path.exists(p):
        raise DataError(f"thiếu {repo_path(r)}")
    if sha(p) != r["sha256"]:
        raise DataError(f"{repo_path(r)} không trùng byte với bộ gốc (SHA-256 khác manifest)")
    d = json.load(open(p))
    if d.get("split") != r["split"] or d.get("instance_id") != r["instance_id"] or d.get("base_family_id") != r["source"]:
        raise DataError(f"{repo_path(r)}: split/instance_id/base_family_id khác manifest "
                        f"({d.get('split')}, {d.get('instance_id')}, {d.get('base_family_id')})")
    return d


def check_data(mode, manifest=MANIFEST, sums=SUMS, frozen=FROZEN_MANIFEST):
    """Trả danh sách instance (path, sha256) của chế độ; ném DataError nếu dữ liệu sai."""
    rows = manifest_rows(manifest, sums, frozen)
    ref = None
    for r in rows:
        if r["split"] in ("pilot", "calibration"):
            d = check_file(r)
            if r["split"] == "calibration":
                cp = common_params(d)
                if ref is None:
                    ref = cp
                elif cp != ref:
                    raise DataError(f"calibration {r['instance_id']}: tham số sinh chung khác các instance calibration khác")
    if mode == "smoke":
        by_id = {r["instance_id"]: r for r in rows}
        sel = [by_id.get(i) for i in MODES["smoke"]["ids"]]
        if any(r is None or r["split"] != "calibration" for r in sel):
            raise DataError("smoke chỉ được dùng instance calibration")
        return [{"path": repo_path(r), "sha256": r["sha256"]} for r in sel]
    if mode != "production":
        raise DataError(f"chế độ không hợp lệ: {mode}")
    bench = sorted((r for r in rows if r["split"] == "benchmark"), key=lambda r: r["instance_id"])
    bdir = os.path.join(ROOT, SPLIT_DIR["benchmark"])
    if not os.path.isdir(bdir):
        raise DataError(f"chưa có {SPLIT_DIR['benchmark']}/ (chỉ đưa vào sau khi ký biên bản đóng băng)")
    present = sorted(f for f in os.listdir(bdir) if f.endswith(".json"))
    want = sorted(f"{r['instance_id']}.json" for r in bench)
    if present != want:
        extra, missing = sorted(set(present) - set(want)), sorted(set(want) - set(present))
        raise DataError(f"{SPLIT_DIR['benchmark']}/ phải có đúng 30 tệp của manifest; thừa {extra[:5]}, thiếu {missing[:5]}")
    for r in bench:
        d = check_file(r)
        if common_params(d) != ref:
            diff = [k for k, v in common_params(d).items() if v != ref[k]]
            raise DataError(f"benchmark {r['instance_id']}: tham số sinh chung khác calibration ở {diff}")
    out = [{"path": repo_path(r), "sha256": r["sha256"]} for r in bench]
    if len(out) != 30 or len({i["sha256"] for i in out}) != 30:
        raise DataError("cần đúng 30 instance benchmark khác nhau")
    return out


def scenario_errors(sc):
    """Dùng trong verify_results.py: kịch bản có `stage5_mode` phải đúng tập instance và seed của chế độ đó."""
    mode = sc.get("stage5_mode")
    try:
        want = check_data(mode)
    except DataError as ex:
        return [f"Stage 5 ({mode}): {ex}"]
    errs = []
    got = [{"path": i["path"], "sha256": i["sha256"]} for i in sc["instances"]]
    if sc.get("part_of"):
        if len(got) != 1 or got[0] not in want:
            errs.append(f"Stage 5 ({mode}): phần {sc['name']} không phải một instance của tập {mode}")
    elif sorted(got, key=lambda i: i["path"]) != sorted(want, key=lambda i: i["path"]):
        errs.append(f"Stage 5 ({mode}): kịch bản {sc['name']} không đúng tập instance của chế độ ({len(got)} so với {len(want)})")
    seeds = MODES[mode]["seeds"] if mode in MODES else None
    for c in sc.get("configs", []):
        s = c.get("seeds", sc["seeds"])
        exp = [1] if "greedy" in c.get("methods", []) else seeds
        if s != exp:
            errs.append(f"Stage 5 ({mode}): cấu hình {c.get('label')} có seed {s}, cần {exp}")
    if not sc["name"].startswith(MODES.get(mode, {}).get("prefix", "?")):
        errs.append(f"Stage 5: tên kịch bản {sc['name']} không thuộc chế độ {mode}")
    for key, val in (("expect_vrp_sha256", FROZEN_VRP), ("expect_checker_sha256", FROZEN_CHECKER)):
        if sc.get(key) != val:
            errs.append(f"Stage 5: {key} khác giá trị đóng băng")
    # đối chiếu TOÀN BỘ kịch bản với bản chuẩn (τ, chính sách, H, ALNS, bảng overrun, params, cấu hình, lịch…)
    std = canonical(mode).get(f"{sc['name']}.toml")
    if std is None:
        errs.append(f"Stage 5 ({mode}): không có kịch bản chuẩn tên {sc['name']}")
    else:
        want = tomllib.loads(std.decode())
        got = {k: v for k, v in sc.items() if not k.startswith("_")}
        diff = sorted(k for k in set(want) | set(got) if want.get(k) != got.get(k))
        if diff:
            errs.append(f"Stage 5 ({mode}): kịch bản {sc['name']} khác bản chuẩn ở {diff}")
    return errs


def configs(budget):
    alns = ALNS[budget]
    cfgs = [{"label": f"FULL_{budget}", "methods": ["full"], "policy": 0}]
    cfgs += [{"label": f"DAOB_{p}_{budget}", "alns_branch": 0, "policy": code, **alns} for p, code in POLICIES.items()]
    cfgs += [{"label": f"{m}_H{H}_{budget}", "alns_branch": code, "alns_h": H, "policy": 0, **alns} for m, code in ABLATION[budget]]
    return cfgs


def fmt(v):
    return json.dumps(v) if isinstance(v, (list, str)) else str(v)


def text(mode, name, desc, cfgs, insts, budget_mode, tau, sched, part_of, seeds):
    L = [f"# Stage 5 v1.1.2 ({mode}) — sinh bởi scripts/stage5.py; KHÔNG sửa tay", f'name = "{name}"', f'description = "{desc}"',
         f'stage5_mode = "{mode}"', f'budget_mode = "{budget_mode}"']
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


def write_ft(mode, budget, insts, root=ROOT):
    M = MODES[mode]
    out = os.path.join(root, M["dir"])
    name = f"{M['prefix']}_{budget}"
    cfgs, tau = configs(budget), TAU[budget]
    desc = f"Stage 5 {mode}, {budget} (tau = {tau} s), seeds {M['seeds'][0]}-{M['seeds'][-1]}"
    full = os.path.join(out, f"{name}.toml")
    open(full, "w").write(text(mode, name, desc, cfgs, insts, "fixed_time", tau, f"{M['dir']}/{name}_schedule.csv", None, M["seeds"]))
    args = [full, os.path.join(out, f"{name}_schedule.csv")]
    for k, inst in enumerate(insts, 1):
        p = os.path.join(out, f"{name}_part{k}.toml")
        open(p, "w").write(text(mode, f"{name}_part{k}", desc, cfgs, [inst], "fixed_time", tau, f"{M['dir']}/{name}_part{k}_schedule.csv",
                                name, M["seeds"]))
        args += [p, os.path.join(out, f"{name}_part{k}_schedule.csv")]
    with open(os.devnull, "w") as dn:
        old, sys.stdout = sys.stdout, dn
        try:
            make_schedule.main(args)
        finally:
            sys.stdout = old
    for a in args[1::2]:
        to_lf(a)
    return len(rs.job_grid(rs.load_scenario(full)))


def generate(mode, root=ROOT, quiet=False):
    insts = check_data(mode)
    M = MODES[mode]
    out = os.path.join(root, M["dir"])
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        os.remove(os.path.join(out, f))
    n = {b: write_ft(mode, b, insts, root) for b in ("std", "short")}
    g = os.path.join(out, f"{M['prefix']}_greedy.toml")
    open(g, "w").write(text(mode, f"{M['prefix']}_greedy", f"Stage 5 {mode}, Greedy-PAR reference",
                            [{"label": "GREEDY", "methods": ["greedy"], "seeds": [1]}], insts, "fixed_iteration", None, None, None, M["seeds"]))
    n["greedy"] = len(rs.job_grid(rs.load_scenario(g)))
    if n != M["runs"]:
        raise DataError(f"số lần chạy {n} khác thiết kế {M['runs']}")
    if not quiet:
        print(f"{mode}: {len(insts)} instance; số lần chạy {n}; tổng {sum(n.values())}; ghi vào {M['dir']}/")
    return n


@functools.lru_cache(maxsize=None)
def canonical(mode):
    """Bộ kịch bản chuẩn của chế độ, sinh lại từ dữ liệu và tham số đóng băng (không ghi vào repo): {tên tệp: bytes}."""
    tmp = tempfile.mkdtemp()
    try:
        generate(mode, root=tmp, quiet=True)
        d = os.path.join(tmp, MODES[mode]["dir"])
        return {f: open(os.path.join(d, f), "rb").read() for f in sorted(os.listdir(d))}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_scenarios(mode):
    """Preflight: thư mục kịch bản đã commit phải TRÙNG TỪNG BYTE với bộ chuẩn (tham số, τ, chính sách, H, ALNS, overrun, seed,
    instance, lịch khối); không thiếu, không thừa tệp."""
    want = canonical(mode)
    d = os.path.join(ROOT, MODES[mode]["dir"])
    have = sorted(os.listdir(d)) if os.path.isdir(d) else []
    if have != sorted(want):
        raise DataError(f"{MODES[mode]['dir']}/: tập tệp khác bộ chuẩn (thừa {sorted(set(have) - set(want))[:5]}, "
                        f"thiếu {sorted(set(want) - set(have))[:5]}); sinh lại bằng scripts/stage5.py {mode}")
    bad = [f for f in have if open(os.path.join(d, f), "rb").read() != want[f]]
    if bad:
        raise DataError(f"{MODES[mode]['dir']}/: {len(bad)} tệp khác bộ chuẩn (đã bị sửa tay?): {bad[:5]}")
    return len(have)


def parts(mode, experiment, sel):
    """Danh sách phần cho ma trận workflow. greedy chạy một job (phần "0" = kịch bản đầy đủ)."""
    if mode not in MODES or experiment not in EXPERIMENTS:
        raise DataError(f"chế độ/thí nghiệm không hợp lệ: {mode}/{experiment}")
    if experiment == "greedy":
        return ["0"]
    n = len(check_data(mode))
    sel = sel.strip()
    if sel == "all":
        want = list(range(1, n + 1))
    elif re.fullmatch(r"\d+-\d+", sel):
        a, b = map(int, sel.split("-"))
        want = list(range(a, b + 1))
    elif re.fullmatch(r"\d+(,\d+)*", sel):
        want = sorted(set(map(int, sel.split(","))))
    else:
        raise DataError(f"chọn phần không hợp lệ: {sel!r} (all | a-b | a,b,c)")
    if not want or min(want) < 1 or max(want) > n:
        raise DataError(f"phần phải trong 1..{n}")
    return [str(k) for k in want]


def check_pins(vrp, checker=rs.CHECKER):
    errs = []
    for what, path, frozen in (("vrp", vrp, FROZEN_VRP), ("checker", checker, FROZEN_CHECKER)):
        got = sha(path)
        print(f"{what}: {got} ({'khớp' if got == frozen else 'KHÁC'} giá trị đóng băng {frozen})")
        if got != frozen:
            errs.append(what)
    return errs


def main(argv):
    try:
        if len(argv) == 1 and argv[0] in MODES:
            generate(argv[0])
        elif len(argv) == 2 and argv[0] == "check":
            insts = check_data(argv[1])
            print(f"Dữ liệu {argv[1]} đạt: {len(insts)} instance, manifest 48 instance khớp SHA đóng băng")
            n = check_scenarios(argv[1])
            print(f"Kịch bản {MODES[argv[1]]['dir']}/ đạt: {n} tệp trùng từng byte với bộ chuẩn (tham số đóng băng)")
        elif len(argv) == 2 and argv[0] == "pins":
            if check_pins(argv[1]):
                print("DỪNG: SHA-256 khác giá trị đóng băng; không chạy, không cập nhật giá trị đóng băng.", file=sys.stderr)
                return 1
        elif len(argv) == 4 and argv[0] == "parts":
            print(json.dumps(parts(argv[1], argv[2], argv[3])))
        else:
            print(__doc__)
            return 2
    except DataError as ex:
        print(f"LỖI: {ex}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
