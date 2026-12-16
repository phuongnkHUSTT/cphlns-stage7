#!/usr/bin/env python3
"""RC9.0: khảo sát cơ hội tái phân công cam kết (đặc tả RC9.0 v1.0). Sinh và kiểm kịch bản.

Thuật toán chạy: ALNS-DAOB đóng băng (cấu hình DAOB_FF_<budget> của Stage 5), Fully-flexible, `audit=1`. Khảo sát chỉ đọc bản
sao của BEST nên quỹ đạo là quỹ đạo A0. Dữ liệu: 12 instance CALIBRATION (không chạm 30 instance benchmark), seed 1–3, hai ngân
sách Short (τ = 0,2 s) và Standard (τ = 1,0 s): 12 × 3 × 2 = 72 lần chạy. Mỗi ngân sách một kịch bản, mỗi phần một instance.

Dùng:
  python3 scripts/rc9_audit.py generate        sinh scenarios/rc9_audit/ (KHÔNG sửa tay)
  python3 scripts/rc9_audit.py check           kiểm dữ liệu (manifest 48 instance đóng băng) và kịch bản trùng bộ chuẩn
  python3 scripts/rc9_audit.py parts           in danh sách phần (JSON) cho ma trận workflow: ["short:1", …, "std:12"]
"""
import functools
import json
import os
import shutil
import sys
import tempfile
import tomllib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_schedule  # noqa: E402
import run_scenario as rs  # noqa: E402
import stage5  # noqa: E402

ROOT = rs.ROOT
DataError = stage5.DataError
DIR = "scenarios/rc9_audit"
SEEDS = [1, 2, 3]
BUDGETS = ["short", "std"]
RUNS = 36  # mỗi ngân sách: 12 instance × 3 seed


def config(budget):
    return {"label": f"A0_AUDIT_{budget}", "alns_branch": 0, "policy": 0, "audit": 1, **stage5.ALNS[budget]}


def check_data():
    """12 instance calibration, trùng từng byte với manifest 48 instance đóng băng (kiểm như smoke của Stage 5)."""
    stage5.check_data("smoke")
    rows = sorted((r for r in stage5.manifest_rows() if r["split"] == "calibration"), key=lambda r: r["instance_id"])
    out = [{"path": stage5.repo_path(r), "sha256": r["sha256"]} for r in rows]
    if len(out) != 12:
        raise DataError("cần đúng 12 instance calibration")
    if any("benchmark" in i["path"] for i in out):
        raise DataError("RC9.0 không được dùng instance benchmark")
    return out


def text(budget, name, insts, sched, part_of):
    L = [f"# RC9.0 v1.0 (khảo sát cơ hội tái phân công, {budget}) — sinh bởi scripts/rc9_audit.py; KHÔNG sửa tay", f'name = "{name}"',
         f'description = "RC9.0 opportunity audit, A0 = DAOB_FF_{budget} + audit=1, calibration, seeds 1-3"',
         f'rc9_audit = "{budget}"', 'budget_mode = "fixed_time"', f"time_limit = {stage5.TAU[budget]}", f"seeds = {stage5.fmt(SEEDS)}",
         'methods = ["alns"]', "keep_solutions = true", "jobs = 1", f'output_dir = "results/{name}"',
         f'expect_checker_sha256 = "{stage5.FROZEN_CHECKER}"', f'schedule = "{sched}"']
    if part_of:
        L.append(f'part_of = "{part_of}"')
    L += ["", "[params]"] + [f"{k} = {stage5.fmt(v)}" for k, v in stage5.BASE.items()]
    L += ["", "[overrun]"] + [f"{k} = {v}" for k, v in stage5.OVERRUN.items()]
    L += ["", "[[configs]]"] + [f"{k} = {stage5.fmt(v)}" for k, v in config(budget).items()]
    for i in insts:
        L += ["", "[[instances]]", f'path = "{i["path"]}"', f'sha256 = "{i["sha256"]}"']
    return "\n".join(L) + "\n"


def generate(root=ROOT, quiet=False):
    insts = check_data()
    out = os.path.join(root, DIR)
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        os.remove(os.path.join(out, f))
    per_budget = []
    for b in BUDGETS:
        args = []
        name = f"rc9_audit_{b}"
        full = os.path.join(out, f"{name}.toml")
        with open(full, "w") as f:
            f.write(text(b, name, insts, f"{DIR}/{name}_schedule.csv", None))
        args += [full, os.path.join(out, f"{name}_schedule.csv")]
        for k, inst in enumerate(insts, 1):
            p = os.path.join(out, f"{name}_part{k}.toml")
            with open(p, "w") as f:
                f.write(text(b, f"{name}_part{k}", [inst], f"{DIR}/{name}_part{k}_schedule.csv", name))
            args += [p, os.path.join(out, f"{name}_part{k}_schedule.csv")]
        n = len(rs.job_grid(rs.load_scenario(full)))
        if n != RUNS:
            raise DataError(f"{name}: {n} lần chạy khác thiết kế {RUNS}")
        per_budget.append(args)
    for args in per_budget:  # mỗi ngân sách một lịch: kịch bản đầy đủ rồi các phần
        with open(os.devnull, "w") as dn:
            old, sys.stdout = sys.stdout, dn
            try:
                make_schedule.main(args)
            finally:
                sys.stdout = old
        for a in args[1::2]:
            stage5.to_lf(a)
    if not quiet:
        print(f"RC9.0: 12 instance calibration × seed 1–3 × 2 ngân sách = 72 lần chạy; ghi vào {DIR}/")


def read(p):
    with open(p, "rb") as f:
        return f.read()


@functools.lru_cache(maxsize=None)
def canonical():
    tmp = tempfile.mkdtemp()
    try:
        generate(root=tmp, quiet=True)
        d = os.path.join(tmp, DIR)
        return {f: read(os.path.join(d, f)) for f in sorted(os.listdir(d))}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_scenarios():
    want = canonical()
    d = os.path.join(ROOT, DIR)
    have = sorted(os.listdir(d)) if os.path.isdir(d) else []
    if have != sorted(want):
        raise DataError(f"{DIR}/: tập tệp khác bộ chuẩn; sinh lại bằng scripts/rc9_audit.py generate")
    bad = [f for f in have if read(os.path.join(d, f)) != want[f]]
    if bad:
        raise DataError(f"{DIR}/: {len(bad)} tệp khác bộ chuẩn: {bad[:5]}")
    return len(have)


def scenario_errors(sc):
    """Dùng trong run_scenario.py và verify_results.py: kịch bản có `rc9_audit` phải trùng bản chuẩn."""
    std = canonical().get(f"{sc['name']}.toml")
    if std is None:
        return [f"RC9.0: không có kịch bản chuẩn tên {sc['name']}"]
    w = tomllib.loads(std.decode())
    g = {k: v for k, v in sc.items() if not k.startswith("_")}
    diff = sorted(k for k in set(w) | set(g) if w.get(k) != g.get(k))
    return [f"RC9.0: kịch bản {sc['name']} khác bản chuẩn ở {diff}"] if diff else []


def parts():
    return [f"{b}:{k}" for b in BUDGETS for k in range(1, 13)]


def main(argv):
    try:
        if argv == ["generate"]:
            generate()
        elif argv == ["check"]:
            print(f"Dữ liệu calibration đạt: {len(check_data())} instance, manifest 48 instance khớp SHA đóng băng")
            print(f"Kịch bản {DIR}/ đạt: {check_scenarios()} tệp trùng từng byte với bộ chuẩn")
        elif argv == ["parts"]:
            print(json.dumps(parts()))
        else:
            print(__doc__)
            return 2
    except DataError as ex:
        print(f"LỖI: {ex}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
