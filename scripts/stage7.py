#!/usr/bin/env python3
"""Stage 7 v1.1, S7-C: giá trị tái phân công khi nguồn lực khan hiếm. Sinh và kiểm kịch bản.

Thuật toán: ALNS-DAOB đóng băng, đúng cấu hình DAOB_{VF,MF,FF}_std của Stage 5, thêm `audit=2` (phân rã đơn bị từ chối; chỉ đọc,
quỹ đạo không đổi). Dữ liệu: mỗi instance gốc có ba đội xe REF (2T+2D, tệp gốc), D- (2T+1D), T- (1T+2D) do
scripts/stage7_data.py sinh. Khối = (instance gốc, seed): cả 9 tổ hợp (đội xe × chính sách) chạy liền nhau trên cùng runner, thứ
tự xoay vòng định trước (biến thể khai `block_with` = đường dẫn instance gốc). Bản dịch: cùng bản dịch đã ghim của Stage 6 v1.1
(`stage6.STAGE6_VRP`); chưa ghim thì mọi lần chạy bị từ chối.

  production  30 instance gốc benchmark × 3 đội xe × 3 chính sách × seed 1–10 = 2.700 lần chạy; 30 phần (mỗi phần một instance gốc)
  pilot       C101, RC101 (pilot) × 3 × 3 × seed 1 = 18 lần chạy; chỉ kiểm tra kỹ thuật

Dùng:
  python3 scripts/stage7.py production|pilot    sinh kịch bản (KHÔNG sửa tay)
  python3 scripts/stage7.py check <mode>        kiểm dữ liệu và kịch bản trùng bộ chuẩn
  python3 scripts/stage7.py parts <mode> <sel>  danh sách phần (JSON) cho ma trận workflow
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
import stage6  # noqa: E402
import stage7_data  # noqa: E402

ROOT = rs.ROOT
DataError = stage5.DataError
FLEETS = ["REF", "D-", "T-"]
POLICY = {"VF": 2, "MF": 1, "FF": 0}
AUDIT = 2


def configs():
    """Ba chính sách, thứ tự khai báo VF → MF → FF; đúng DAOB_*_std của Stage 5 cộng audit=2."""
    s5 = {c["label"]: c for c in stage5.configs("std")}
    out = []
    for p in ("VF", "MF", "FF"):
        c = {k: v for k, v in s5[f"DAOB_{p}_std"].items() if k != "label"}
        out.append({"label": p, **c, "audit": AUDIT})
    return out


MODES = {
    "production": {"dir": "scenarios/stage7", "prefix": "stage7", "split": "benchmark", "seeds": list(range(1, 11)), "runs": 2700, "n": 30},
    "pilot": {"dir": "scenarios/stage7_pilot", "prefix": "stage7_pilot", "split": "pilot", "seeds": [1], "runs": 18, "n": 2},
}


def groups(mode):
    """[(instance gốc, [REF, D-, T-])] theo ID instance gốc; mỗi phần tử là dict path/sha256/fleet (+ block_with)."""
    stage7_data.check()
    rows = [r for r in stage7_data.manifest() if r["split"] == MODES[mode]["split"]]
    by = {}
    for r in rows:
        by.setdefault(r["base_instance_id"], {})[r["fleet"]] = r
    out = []
    for base in sorted(by):
        g = by[base]
        if sorted(g) != sorted(FLEETS):
            raise DataError(f"{base}: thiếu biến thể đội xe")
        ref = g["REF"]["path"]
        out.append((base, [{"path": g[f]["path"], "sha256": g[f]["sha256"], "fleet": f, **({} if f == "REF" else {"block_with": ref})}
                           for f in FLEETS]))
    if len(out) != MODES[mode]["n"]:
        raise DataError(f"{mode}: {len(out)} instance gốc, cần {MODES[mode]['n']}")
    return out


def text(mode, name, insts, sched, part_of, pin):
    M = MODES[mode]
    L = [f"# Stage 7 v1.1 S7-C ({mode}) — sinh bởi scripts/stage7.py; KHÔNG sửa tay", f'name = "{name}"',
         f'description = "Stage 7 S7-C {mode}: fleets REF/D-/T- x VF/MF/FF, DAOB std, audit=2, seeds {M["seeds"][0]}-{M["seeds"][-1]}"',
         f'stage7_mode = "{mode}"', 'budget_mode = "fixed_time"', f"time_limit = {stage5.TAU['std']}", f"seeds = {stage5.fmt(M['seeds'])}",
         'methods = ["alns"]', "keep_solutions = true", "jobs = 1", f'output_dir = "results/{name}"', f'expect_vrp_sha256 = "{pin}"',
         f'expect_checker_sha256 = "{stage5.FROZEN_CHECKER}"', f'schedule = "{sched}"']
    if part_of:
        L.append(f'part_of = "{part_of}"')
    L += ["", "[params]"] + [f"{k} = {stage5.fmt(v)}" for k, v in stage5.BASE.items()]
    L += ["", "[overrun]"] + [f"{k} = {v}" for k, v in stage5.OVERRUN.items()]
    for c in configs():
        L += ["", "[[configs]]"] + [f"{k} = {stage5.fmt(v)}" for k, v in c.items()]
    for i in insts:
        L += ["", "[[instances]]", f'path = "{i["path"]}"', f'sha256 = "{i["sha256"]}"', f'fleet = "{i["fleet"]}"']
        if "block_with" in i:
            L.append(f'block_with = "{i["block_with"]}"')
    return "\n".join(L) + "\n"


def generate(mode, root=ROOT, quiet=False):
    G = groups(mode)
    M = MODES[mode]
    pin = stage6.vrp_pin()
    out = os.path.join(root, M["dir"])
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        os.remove(os.path.join(out, f))
    name = M["prefix"]
    full = os.path.join(out, f"{name}.toml")
    allinst = [i for _, g in G for i in g]
    with open(full, "w") as f:
        f.write(text(mode, name, allinst, f"{M['dir']}/{name}_schedule.csv", None, pin))
    args = [full, os.path.join(out, f"{name}_schedule.csv")]
    for k, (_, g) in enumerate(G, 1):
        p = os.path.join(out, f"{name}_part{k}.toml")
        with open(p, "w") as f:
            f.write(text(mode, f"{name}_part{k}", g, f"{M['dir']}/{name}_part{k}_schedule.csv", name, pin))
        args += [p, os.path.join(out, f"{name}_part{k}_schedule.csv")]
    with open(os.devnull, "w") as dn:
        old, sys.stdout = sys.stdout, dn
        try:
            make_schedule.main(args)
        finally:
            sys.stdout = old
    for a in args[1::2]:
        stage5.to_lf(a)
    n = len(rs.job_grid(rs.load_scenario(full)))
    if n != M["runs"]:
        raise DataError(f"{mode}: {n} lần chạy khác thiết kế {M['runs']}")
    if not quiet:
        print(f"S7-C {mode}: {len(G)} instance gốc × 3 đội xe × 3 chính sách × {len(M['seeds'])} seed = {n} lần chạy; ghi vào {M['dir']}/"
              + ("" if stage6.STAGE6_VRP else " (CHƯA GHIM SHA bản dịch)"))
    return n


def read(p):
    with open(p, "rb") as f:
        return f.read()


@functools.lru_cache(maxsize=None)
def canonical(mode):
    tmp = tempfile.mkdtemp()
    try:
        generate(mode, root=tmp, quiet=True)
        d = os.path.join(tmp, MODES[mode]["dir"])
        return {f: read(os.path.join(d, f)) for f in sorted(os.listdir(d))}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_scenarios(mode):
    want = canonical(mode)
    d = os.path.join(ROOT, MODES[mode]["dir"])
    have = sorted(os.listdir(d)) if os.path.isdir(d) else []
    if have != sorted(want):
        raise DataError(f"{MODES[mode]['dir']}/: tập tệp khác bộ chuẩn; sinh lại bằng scripts/stage7.py {mode}")
    bad = [f for f in have if read(os.path.join(d, f)) != want[f]]
    if bad:
        raise DataError(f"{MODES[mode]['dir']}/: {len(bad)} tệp khác bộ chuẩn: {bad[:5]}")
    return len(have)


def scenario_errors(sc):
    mode = sc.get("stage7_mode")
    if mode not in MODES:
        return [f"Stage 7: chế độ không hợp lệ {mode!r}"]
    errs = []
    if sc.get("expect_vrp_sha256") in (None, "", stage6.UNPINNED) or not stage6.STAGE6_VRP:
        errs.append("Stage 7: chưa ghim SHA-256 bản dịch (workflow stage6 / check rồi scripts/stage6.py pin <sha>)")
    elif sc.get("expect_vrp_sha256") != stage6.STAGE6_VRP:
        errs.append("Stage 7: expect_vrp_sha256 khác giá trị ghim")
    try:
        std = canonical(mode).get(f"{sc['name']}.toml")
    except DataError as ex:
        return errs + [f"Stage 7: {ex}"]
    if std is None:
        return errs + [f"Stage 7: không có kịch bản chuẩn tên {sc['name']}"]
    w = tomllib.loads(std.decode())
    g = {k: v for k, v in sc.items() if not k.startswith("_")}
    diff = sorted(k for k in set(w) | set(g) if w.get(k) != g.get(k))
    if diff:
        errs.append(f"Stage 7: kịch bản {sc['name']} khác bản chuẩn ở {diff}")
    return errs


REJ = ["plan_profitable", "plan_unprofitable", "blocked_by_plan", "blocked_by_exec", "depot_infeasible"]


def row_errors(sc, rows, ids):
    """Mọi dòng S7-C: đúng chính sách, đội xe khớp tệp dữ liệu, đủ phân rã đơn bị từ chối (audit=2) và cộng đủ."""
    errs = []
    fleet_of = {i["path"]: i.get("fleet") for i in sc["instances"]}
    want_trucks = {"REF": 2, "D-": 2, "T-": 1}
    want_drones = {"REF": 2, "D-": 1, "T-": 2}
    for jid, r in zip(ids, rows):
        if r.get("status") != "ok":
            continue
        try:
            v = {k: float(r[k]) for k in ["audit", "audit_snapshots", "epochs", "audit_rejected", "audit_rej_exec_fail", "trucks", "drones"]
                 + [f"audit_rej_{k}" for k in REJ]}
        except (KeyError, TypeError, ValueError):
            errs.append(f"{jid}: thiếu hoặc sai trường phân rã / đội xe (không coi là 0)")
            continue
        f = fleet_of.get(r.get("instance"))
        if f is None or (v["trucks"], v["drones"]) != (want_trucks[f], want_drones[f]):
            errs.append(f"{jid}: đội xe {v['trucks']:g}T+{v['drones']:g}D không khớp biến thể {f}")
        if int(v["audit"]) != AUDIT or v["audit_snapshots"] != v["epochs"] or v["audit_rej_exec_fail"] != 0:
            errs.append(f"{jid}: phân rã đơn bị từ chối không hợp lệ")
        if sum(v[f"audit_rej_{k}"] for k in REJ) != v["audit_rejected"]:
            errs.append(f"{jid}: năm nhóm đơn bị từ chối không cộng đủ audit_rejected")
    return errs


def parts(mode, sel):
    return stage6.parts_of(MODES[mode]["n"], sel)


def main(argv):
    try:
        if len(argv) == 1 and argv[0] in MODES:
            generate(argv[0])
        elif len(argv) == 2 and argv[0] == "check":
            print(f"Dữ liệu Stage 7 đạt: {stage7_data.check()} dòng manifest")
            print(f"Kịch bản {MODES[argv[1]]['dir']}/ đạt: {check_scenarios(argv[1])} tệp trùng từng byte với bộ chuẩn")
            if not stage6.STAGE6_VRP:
                print("CHÚ Ý: chưa ghim SHA-256 bản dịch; chưa chạy được.")
        elif len(argv) == 3 and argv[0] == "parts":
            print(json.dumps(parts(argv[1], argv[2])))
        else:
            print(__doc__)
            return 2
    except DataError as ex:
        print(f"LỖI: {ex}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
