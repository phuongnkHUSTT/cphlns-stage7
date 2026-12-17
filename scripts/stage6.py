#!/usr/bin/env python3
"""Stage 6 v1.1 = S7-A của Stage 7 (đặc tả Stage 7 v1.1, Mục S7-A; xây trên đặc tả Stage 6 v1.0). Sinh và kiểm tra kịch bản.

Phân tích cơ chế BỔ SUNG, hậu kiểm: không chọn lại thuật toán, không đổi kết luận đã đóng băng của Stage 5, không hiệu chỉnh tham
số, không thêm toán tử hay heuristic. Ba cấu hình (rút gọn từ sáu cấu hình của Stage 6 v1.0):

  V0  ALNS-DAOB gốc (đúng DAOB_FF_<ngân sách> của Stage 5)      alns_repair = 0
  V1  chèn tích hợp: Greedy/Regret, RRP-1, RIPP-1, ITSR-2        alns_repair = 1
  V2  chèn cam kết trước: Greedy/Regret, RRP-1, RIPP-2, ITSR-2   alns_repair = 2

Mọi cấu hình chạy với `audit=2` (chỉ phân rã đơn bị từ chối, chỉ đọc, ngoài hạn chót; quỹ đạo trùng từng bit với audit=0): đó là
dữ liệu của S7-B2. Chung: Fully-flexible, tham số ALNS đóng băng của từng ngân sách, γ 0,25, n_JCAR 27, n_anc 8, K 4. Khối =
(instance, seed): ba cấu hình chạy liền nhau trên cùng runner, thứ tự xoay vòng.

Chế độ: production (Standard τ = 1,0 s; 30 benchmark × seed 1–10 = 900 lần; kiểm định chính), short (Short τ = 0,2 s; 900 lần;
cùng các phép, báo cáo là kiểm tra độ vững), pilot (Standard) và short_pilot (Short): 6 pilot × seed 1–2 = 36 lần mỗi chế độ, chỉ
kiểm tra kỹ thuật.

Dùng:
  python3 scripts/stage6.py production|short|pilot|short_pilot  sinh kịch bản của chế độ (KHÔNG sửa tay)
  python3 scripts/stage6.py check <mode>             kiểm dữ liệu và kịch bản đã commit (trùng từng byte với bộ chuẩn)
  python3 scripts/stage6.py pins <vrp>               kiểm SHA-256 của bản dịch và checker so với giá trị ghim (preflight)
  python3 scripts/stage6.py pin <sha256>             GHIM SHA-256 bản dịch (do workflow stage6/check in ra, rustc 1.100.1): sửa
                                                     hằng STAGE6_VRP rồi sinh lại MỌI bộ kịch bản Stage 6 và Stage 7 (S7-C dùng
                                                     cùng bản dịch). Chỉ làm một lần, trước biên bản đóng băng
  python3 scripts/stage6.py parts <mode> <chọn_phần> in danh sách phần (JSON); <chọn_phần> = all | 1-15 | 3,7,9
Chưa ghim (STAGE6_VRP = None) thì kịch bản ghi expect_vrp_sha256 = "CHUA_GHIM" và mọi lần chạy đều bị từ chối.
"""
import functools
import math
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
import stage5  # noqa: E402

ROOT = rs.ROOT
DataError = stage5.DataError

# --- giá trị ghim ---
# Bản dịch Stage 6 (rustc 1.100.1, trên runner GitHub). Ghim bằng `python3 scripts/stage6.py pin <sha>` sau workflow stage6/check.
STAGE6_VRP = "b8c1eb4f399444f61bc277fc4bc54f824f5220901416d640cd13fbd37ba9aefe"
UNPINNED = "CHUA_GHIM"
# Checker không đổi so với Stage 5; bản dịch Stage 5 đóng băng dùng làm mốc hồi quy và đo overhead.
FROZEN_CHECKER = stage5.FROZEN_CHECKER
FROZEN5_VRP = stage5.FROZEN_VRP

BASE = dict(stage5.BASE)
TAU = 1.0
ALNS = dict(stage5.ALNS["std"])
OVERRUN = dict(stage5.OVERRUN)
AUDIT = 2  # S7-B2: phân rã đơn bị từ chối (chỉ đọc)


def configs(budget):
    """Ba cấu hình, thứ tự khai báo V0 → V2 (lịch khối xoay vòng thứ tự này)."""
    a = dict(stage5.ALNS[budget])
    return [
        {"label": "V0_DAOB", "alns_branch": 0, "alns_repair": 0, "policy": 0, "audit": AUDIT, **a},
        {"label": "V1_INTEGRATED", "alns_branch": 0, "alns_repair": 1, "policy": 0, "audit": AUDIT, **a},
        {"label": "V2_COMMIT_FIRST", "alns_branch": 0, "alns_repair": 2, "policy": 0, "audit": AUDIT, **a},
    ]


CONFIGS = configs("std")
LABELS = [c["label"] for c in CONFIGS]

MODES = {
    "production": {"dir": "scenarios/stage6", "prefix": "stage6", "seeds": list(range(1, 11)), "runs": 900, "n": 30, "budget": "std"},
    "short": {"dir": "scenarios/stage6_short", "prefix": "stage6_short", "seeds": list(range(1, 11)), "runs": 900, "n": 30, "budget": "short"},
    "pilot": {"dir": "scenarios/stage6_pilot", "prefix": "stage6_pilot", "seeds": [1, 2], "runs": 36, "n": 6, "budget": "std"},
    "short_pilot": {"dir": "scenarios/stage6_short_pilot", "prefix": "stage6_short_pilot", "seeds": [1, 2], "runs": 36, "n": 6, "budget": "short"},
}


def check_data(mode):
    """Danh sách instance (path, sha256) của chế độ; dữ liệu phải khớp manifest 48 instance đóng băng (kiểm như Stage 5)."""
    if mode in ("production", "short"):
        return stage5.check_data("production")
    if mode not in ("pilot", "short_pilot"):
        raise DataError(f"chế độ không hợp lệ: {mode}")
    stage5.check_data("smoke")  # kiểm manifest, 6 pilot và 12 calibration trùng từng byte
    rows = sorted((r for r in stage5.manifest_rows() if r["split"] == "pilot"), key=lambda r: r["instance_id"])
    out = [{"path": stage5.repo_path(r), "sha256": r["sha256"]} for r in rows]
    if len(out) != 6:
        raise DataError("cần đúng 6 instance pilot")
    return out


def read(path):
    with open(path, "rb") as f:
        return f.read()


def vrp_pin():
    return STAGE6_VRP or UNPINNED


def text(mode, name, desc, insts, sched, part_of, seeds, pin):
    budget = MODES[mode]["budget"]
    L = [f"# Stage 6 v1.2 / S7-A ({mode}) — sinh bởi scripts/stage6.py; KHÔNG sửa tay", f'name = "{name}"', f'description = "{desc}"',
         f'stage6_mode = "{mode}"', 'budget_mode = "fixed_time"', f"time_limit = {stage5.TAU[budget]}",
         f"seeds = {stage5.fmt(seeds)}", 'methods = ["alns"]', "keep_solutions = true", "jobs = 1", f'output_dir = "results/{name}"',
         f'expect_vrp_sha256 = "{pin}"', f'expect_checker_sha256 = "{FROZEN_CHECKER}"', f'schedule = "{sched}"']
    if part_of:
        L.append(f'part_of = "{part_of}"')
    L += ["", "[params]"] + [f"{k} = {stage5.fmt(v)}" for k, v in BASE.items()]
    L += ["", "[overrun]"] + [f"{k} = {v}" for k, v in OVERRUN.items()]
    for c in configs(budget):
        L += ["", "[[configs]]"] + [f"{k} = {stage5.fmt(v)}" for k, v in c.items()]
    for i in insts:
        L += ["", "[[instances]]", f'path = "{i["path"]}"', f'sha256 = "{i["sha256"]}"']
    return "\n".join(L) + "\n"


def generate(mode, root=ROOT, quiet=False, pin=None):
    insts = check_data(mode)
    pin = pin or vrp_pin()
    M = MODES[mode]
    out = os.path.join(root, M["dir"])
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        os.remove(os.path.join(out, f))
    name = M["prefix"]
    desc = f"Stage 6 v1.2 / S7-A {mode}, V0-V2 (tau = {stage5.TAU[M['budget']]} s), seeds {M['seeds'][0]}-{M['seeds'][-1]}"
    full = os.path.join(out, f"{name}.toml")
    with open(full, "w") as f:
        f.write(text(mode, name, desc, insts, f"{M['dir']}/{name}_schedule.csv", None, M["seeds"], pin))
    args = [full, os.path.join(out, f"{name}_schedule.csv")]
    for k, inst in enumerate(insts, 1):
        p = os.path.join(out, f"{name}_part{k}.toml")
        with open(p, "w") as f:
            f.write(text(mode, f"{name}_part{k}", desc, [inst], f"{M['dir']}/{name}_part{k}_schedule.csv", name, M["seeds"], pin))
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
    if n != M["runs"] or len(insts) != M["n"]:
        raise DataError(f"số lần chạy {n} / số instance {len(insts)} khác thiết kế {M['runs']} / {M['n']}")
    if not quiet:
        print(f"{mode}: {len(insts)} instance × {len(M['seeds'])} seed × {len(CONFIGS)} cấu hình = {n} lần chạy; ghi vào {M['dir']}/"
              f"{'' if STAGE6_VRP or pin != UNPINNED else ' (CHƯA GHIM SHA bản dịch: mọi lần chạy sẽ bị từ chối)'}")
    return n


@functools.lru_cache(maxsize=None)
def canonical(mode):
    """Bộ kịch bản chuẩn của chế độ, sinh lại từ dữ liệu và tham số (không ghi vào repo): {tên tệp: bytes}."""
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
        raise DataError(f"{MODES[mode]['dir']}/: tập tệp khác bộ chuẩn (thừa {sorted(set(have) - set(want))[:5]}, "
                        f"thiếu {sorted(set(want) - set(have))[:5]}); sinh lại bằng scripts/stage6.py {mode}")
    bad = [f for f in have if read(os.path.join(d, f)) != want[f]]
    if bad:
        raise DataError(f"{MODES[mode]['dir']}/: {len(bad)} tệp khác bộ chuẩn (đã bị sửa tay?): {bad[:5]}")
    return len(have)


def scenario_errors(sc):
    """Dùng trong run_scenario.py và verify_results.py: kịch bản có `stage6_mode` phải trùng bản chuẩn và đã ghim bản dịch."""
    mode = sc.get("stage6_mode")
    if mode not in MODES:
        return [f"Stage 6: chế độ không hợp lệ {mode!r}"]
    errs = []
    if sc.get("expect_vrp_sha256") in (None, "", UNPINNED) or not STAGE6_VRP:
        errs.append("Stage 6: chưa ghim SHA-256 bản dịch Stage 6 (chạy workflow stage6 / check rồi scripts/stage6.py pin <sha>)")
    elif sc.get("expect_vrp_sha256") != STAGE6_VRP:
        errs.append("Stage 6: expect_vrp_sha256 khác giá trị ghim")
    if sc.get("expect_checker_sha256") != FROZEN_CHECKER:
        errs.append("Stage 6: expect_checker_sha256 khác checker đóng băng")
    try:
        want = check_data(mode)
    except DataError as ex:
        return errs + [f"Stage 6 ({mode}): {ex}"]
    got = [{"path": i["path"], "sha256": i["sha256"]} for i in sc["instances"]]
    if sc.get("part_of"):
        if len(got) != 1 or got[0] not in want:
            errs.append(f"Stage 6 ({mode}): phần {sc['name']} không phải một instance của tập {mode}")
    elif sorted(got, key=lambda i: i["path"]) != sorted(want, key=lambda i: i["path"]):
        errs.append(f"Stage 6 ({mode}): kịch bản {sc['name']} không đúng tập instance ({len(got)} so với {len(want)})")
    std = canonical(mode).get(f"{sc['name']}.toml")
    if std is None:
        errs.append(f"Stage 6 ({mode}): không có kịch bản chuẩn tên {sc['name']}")
    else:
        w = tomllib.loads(std.decode())
        g = {k: v for k, v in sc.items() if not k.startswith("_")}
        diff = sorted(k for k in set(w) | set(g) if w.get(k) != g.get(k))
        if diff:
            errs.append(f"Stage 6 ({mode}): kịch bản {sc['name']} khác bản chuẩn ở {diff}")
    return errs


# Bộ đếm cơ chế bắt buộc ở mọi dòng Stage 6 (đặc tả Mục 6): thiếu hoặc sai định dạng là lỗi, không coi là 0.
S6_FIELDS = ["s6_reconstructions", "s6_new_admitted", "s6_new_before_com", "s6_reconstruct_seconds", "repair_attempts",
             "repair_infeasible", "repair_timeout", "candidate_timeout", "nb_removed", "search_iterations", "new_best_candidates",
             "iterations", "epochs", "alns_repair", "audit", "audit_snapshots", "audit_rejected", "audit_rej_exec_fail",
             "audit_rej_plan_profitable", "audit_rej_plan_unprofitable", "audit_rej_blocked_by_plan", "audit_rej_blocked_by_exec",
             "audit_rej_depot_infeasible"]


REJ = ["plan_profitable", "plan_unprofitable", "blocked_by_plan", "blocked_by_exec", "depot_infeasible"]
REJ_INT = (["audit", "audit_snapshots", "epochs", "audit_rejected", "rejected", "audit_rej_exec_fail", "audit_rej_depot_infeasible_truck_ok"]
           + [f"audit_rej_{k}" for k in REJ] + [f"audit_rej_{k}_depot_profitable" for k in REJ])
REJ_REAL = [f"audit_rej_{k}_{x}" for k in REJ for x in ("value", "depot_profit")]


def rejection_errors(jid, r):
    """Bất biến của phân rã đơn bị từ chối (audit=2), dùng chung cho S7-A và S7-C (đặc tả Stage 7 v1.2):
    - mọi bộ đếm có mặt, nguyên, không âm; giá trị / lợi nhuận hữu hạn, không âm (thiếu hay sai định dạng là lỗi, không coi là 0);
    - audit = 2; số trạng thái chụp = số epoch; không lần nào dựng trạng thái thực thi bị lỗi;
    - năm nhóm cộng đúng audit_rejected, và audit_rejected = rejected (mỗi đơn bị từ chối vĩnh viễn đúng một lần, ở finalize_admissions);
    - bộ đếm phụ không vượt nhóm: <nhóm>_depot_profitable ≤ <nhóm>; depot_infeasible_truck_ok ≤ depot_infeasible;
      depot_infeasible_depot_profitable = 0 (không chèn được khi xe rảnh tại kho thì không thể có lãi ở đó);
    - <nhóm>_depot_profit = 0 khi <nhóm>_depot_profitable = 0, và > 0 khi ngược lại."""
    errs, v = [], {}
    for k in REJ_INT + REJ_REAL:
        try:
            x = float(r.get(k, ""))
        except (TypeError, ValueError):
            errs.append(f"{jid}: {k} = {r.get(k)!r} thiếu hoặc sai định dạng (không coi là 0)")
            continue
        if not math.isfinite(x) or x < 0 or (k in REJ_INT and x != int(x)):
            errs.append(f"{jid}: {k} = {r.get(k)!r} phải {'nguyên, ' if k in REJ_INT else ''}hữu hạn, không âm")
            continue
        v[k] = x
    if errs:
        return errs
    if int(v["audit"]) != AUDIT:
        errs.append(f"{jid}: audit = {v['audit']:g}, cần {AUDIT}")
    if v["audit_snapshots"] != v["epochs"]:
        errs.append(f"{jid}: số trạng thái chụp {v['audit_snapshots']:g} khác số epoch {v['epochs']:g}")
    if v["audit_rej_exec_fail"] != 0:
        errs.append(f"{jid}: audit_rej_exec_fail = {v['audit_rej_exec_fail']:g} (phải 0)")
    if sum(v[f"audit_rej_{k}"] for k in REJ) != v["audit_rejected"]:
        errs.append(f"{jid}: năm nhóm đơn bị từ chối không cộng đủ audit_rejected")
    if v["audit_rejected"] != v["rejected"]:
        errs.append(f"{jid}: audit_rejected = {v['audit_rejected']:g} khác rejected = {v['rejected']:g}")
    for k in REJ:
        n, dp, pr = v[f"audit_rej_{k}"], v[f"audit_rej_{k}_depot_profitable"], v[f"audit_rej_{k}_depot_profit"]
        if dp > n:
            errs.append(f"{jid}: audit_rej_{k}_depot_profitable = {dp:g} vượt số đơn của nhóm ({n:g})")
        if (dp == 0) != (pr == 0):
            errs.append(f"{jid}: audit_rej_{k}_depot_profit = {pr:g} không khớp số đơn có lãi ({dp:g})")
    if v["audit_rej_depot_infeasible_depot_profitable"] != 0:
        errs.append(f"{jid}: depot_infeasible có đơn lãi tại kho (mâu thuẫn định nghĩa)")
    if v["audit_rej_depot_infeasible_truck_ok"] > v["audit_rej_depot_infeasible"]:
        errs.append(f"{jid}: audit_rej_depot_infeasible_truck_ok vượt số đơn nhóm depot_infeasible")
    return errs


def row_errors(sc, rows, ids):
    """Kiểm từng dòng kết quả Stage 6 v1.1: đủ bộ đếm cơ chế và phân rã (audit=2), đúng cấu hình V0–V2, bất biến kế toán."""
    errs = []
    want_code = {c["label"]: c.get("alns_repair", 0) for c in CONFIGS}
    for jid, r in zip(ids, rows):
        if r.get("status") != "ok":
            continue
        vals = {}
        for k in S6_FIELDS:
            try:
                vals[k] = float(r.get(k, ""))
            except (TypeError, ValueError):
                errs.append(f"{jid}: {k} = {r.get(k)!r} thiếu hoặc sai định dạng (không coi là 0)")
        if len(vals) != len(S6_FIELDS):
            continue
        cfg = r.get("config")
        errs += rejection_errors(jid, r)
        if cfg not in want_code:
            errs.append(f"{jid}: cấu hình {cfg} không thuộc V0–V2")
            continue
        if int(vals["alns_repair"]) != want_code[cfg]:
            errs.append(f"{jid}: alns_repair = {vals['alns_repair']:g} khác cấu hình {cfg}")
        # Một lần tái thiết thành công cho mỗi sửa chữa thành công không bị bỏ vì hết giờ trước PAR / local search. ALNS: đúng bằng;
        # CP-HLNS: `candidate_timeout` còn tính cả ứng viên JCAR nên chỉ có cận dưới và cận trên.
        hi = vals["repair_attempts"] - vals["repair_infeasible"] - vals["repair_timeout"]
        lo = hi - vals["candidate_timeout"]
        rec = vals["s6_reconstructions"]
        if rec != lo:
            errs.append(f"{jid}: s6_reconstructions = {rec:g} không khớp kế toán sửa chữa ({lo:g}…{hi:g})")
        if cfg == "V2_COMMIT_FIRST" and vals["s6_new_before_com"] != 0:
            errs.append(f"{jid}: {cfg} có s6_new_before_com = {vals['s6_new_before_com']:g} (phải bằng 0)")
    return errs


def parts(mode, sel):
    if mode not in MODES:
        raise DataError(f"chế độ không hợp lệ: {mode}")
    return parts_of(MODES[mode]["n"], sel)


def parts_of(n, sel):
    """Chọn phần trong 1..n: all | a-b | a,b,c (dùng chung cho Stage 6 và Stage 7)."""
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
    if not STAGE6_VRP:
        print("vrp: CHƯA GHIM SHA-256 bản dịch Stage 6")
        errs.append("vrp")
    for what, path, frozen in (("vrp", vrp, STAGE6_VRP), ("checker", checker, FROZEN_CHECKER)):
        if frozen is None:
            continue
        got = stage5.sha(path)
        print(f"{what}: {got} ({'khớp' if got == frozen else 'KHÁC'} giá trị ghim {frozen})")
        if got != frozen:
            errs.append(what)
    return errs


def regenerate_all():
    """Sinh lại mọi bộ kịch bản dùng bản dịch đã ghim: Stage 6 v1.1 (S7-A) và Stage 7 (S7-C)."""
    canonical.cache_clear()
    for mode in MODES:
        generate(mode)
    import stage7
    stage7.canonical.cache_clear()
    for mode in stage7.MODES:
        stage7.generate(mode)


def pin(sha, path=os.path.abspath(__file__), regen=None):
    """Ghim SHA-256 bản dịch: sửa đúng một dòng `STAGE6_VRP = …` của tệp này, rồi sinh lại mọi bộ kịch bản Stage 6 và Stage 7."""
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise DataError("SHA-256 phải là 64 ký tự hex thường")
    src = open(path).read()
    lines = [ln for ln in src.splitlines() if ln.startswith("STAGE6_VRP = ")]
    if len(lines) != 1:
        raise DataError("không tìm thấy đúng một dòng STAGE6_VRP")
    if lines[0] != "STAGE6_VRP = None":
        raise DataError(f"đã ghim rồi ({lines[0]}); không ghim lại")
    open(path, "w").write(src.replace("STAGE6_VRP = None\n", f'STAGE6_VRP = "{sha}"\n', 1))
    global STAGE6_VRP
    STAGE6_VRP = sha
    (regen or regenerate_all)()


def main(argv):
    try:
        if len(argv) == 1 and argv[0] in MODES:
            generate(argv[0])
        elif len(argv) == 2 and argv[0] == "check":
            insts = check_data(argv[1])
            print(f"Dữ liệu {argv[1]} đạt: {len(insts)} instance, manifest 48 instance khớp SHA đóng băng")
            n = check_scenarios(argv[1])
            print(f"Kịch bản {MODES[argv[1]]['dir']}/ đạt: {n} tệp trùng từng byte với bộ chuẩn")
            if not STAGE6_VRP:
                print("CHÚ Ý: chưa ghim SHA-256 bản dịch Stage 6; chưa chạy được.")
        elif len(argv) == 2 and argv[0] == "pins":
            if check_pins(argv[1]):
                print("DỪNG: SHA-256 khác giá trị ghim (hoặc chưa ghim); không chạy.", file=sys.stderr)
                return 1
        elif len(argv) == 2 and argv[0] == "pin":
            pin(argv[1])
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
