#!/usr/bin/env python3
"""Stage 6 (đặc tả Stage 6 v1.0, Mục 7.1): hồi quy fixed-iteration của bản dịch Stage 6 so với bản dịch Stage 5 đóng băng.

Dùng:  python3 scripts/stage6_regress.py <vrp_stage5_dong_bang> <vrp_stage6> <thư_mục_ra> [--iters N] [--seeds 1,2,3]

Lưới: 6 instance pilot × seed (mặc định 1, 2, 3) × hai thuật toán gốc với cấu hình đúng Stage 5: ALNS-DAOB (V0 = DAOB_FF_std,
`alns_repair` mặc định) và CP-HLNS Full (V5 = FULL_std), Fully-flexible, fixed-iteration (mặc định 300 vòng mỗi epoch, đủ để
có phân đoạn, meta-destroy và JCAR). Mỗi lần chạy, hai bản dịch phải cho lời giải TRÙNG TỪNG BIT: toàn bộ tệp lời giải (kế hoạch
công bố từng epoch, kế hoạch cuối, mọi bộ đếm) giống hệt, trừ (a) các trường thời gian đồng hồ (tên chứa `seconds`, `sec_`,
`wall_time`, `overrun`), (b) các trường MỚI của Stage 6 (`alns_repair`, `alns_repair_label`, `s6_*`) chỉ có ở bản Stage 6. Bản
Stage 6 không được thiếu trường nào của bản đóng băng. Ghi <thư_mục_ra>/stage6_regress.json và in bảng; sai một lần là thoát 1.

`--grid stage7` (Stage 7 v1.1, S7-C): lưới thay bằng 2 instance pilot C101, RC101 × ba đội xe REF/D-/T- (dataset/stage7_fleet)
× ba chính sách VF/MF/FF của ALNS-DAOB (V0) × seed; dùng cùng `--new-args audit=2` để chứng minh S7-C chạy đúng thuật toán Stage 5.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PILOTS = ["C101", "C201", "R101", "R201", "RC101", "RC201"]
COMMON = ["gamma=0.25", "njcar=27", "nanc=8", "k=4", "policy=0"]
ALNS = ["arho=0.3", "aseg=100", "aeta=0.8", "adelta=100", "ameta=1", "alns_branch=0"]
METHODS = {"V0_DAOB": ["method=alns"] + ALNS, "V5_CPHLNS": ["method=full"]}
NEW_KEYS = ("alns_repair", "alns_repair_label")  # cộng mọi khoá bắt đầu bằng s6_ (Stage 6) và audit (RC9.0)


def timing_key(k):
    return "seconds" in k or "sec_" in k or k == "wall_time" or "overrun" in k


def strip(x, new=False):
    """Bỏ trường thời gian (và trường mới của Stage 6 nếu `new`) ở mọi cấp."""
    if isinstance(x, dict):
        return {k: strip(v, new) for k, v in x.items()
                if not timing_key(k) and not (new and (k in NEW_KEYS or k.startswith("s6_") or k.startswith("audit")))}
    if isinstance(x, list):
        return [strip(v, new) for v in x]
    return x


def first_diff(a, b, path=""):
    if type(a) is not type(b):
        return path or "/"
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return f"{path}/{k} (thiếu ở {'bản đóng băng' if k not in a else 'bản Stage 6'})"
            d = first_diff(a[k], b[k], f"{path}/{k}")
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path} (độ dài {len(a)} ≠ {len(b)})"
        for i, (u, v) in enumerate(zip(a, b)):
            d = first_diff(u, v, f"{path}[{i}]")
            if d:
                return d
        return None
    return None if a == b else f"{path}: {a!r} ≠ {b!r}"


def compare(frozen_sol, new_sol):
    """Trả None nếu trùng từng bit (sau khi bỏ trường thời gian / trường mới), ngược lại mô tả chỗ khác đầu tiên."""
    a, b = json.load(open(frozen_sol)), json.load(open(new_sol))
    missing = sorted(set(a.get("summary", {})) - set(b.get("summary", {})))
    if missing:
        return f"bản Stage 6 thiếu trường summary {missing[:5]}"
    return first_diff(strip(a), strip(b, new=True))


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("frozen")
    ap.add_argument("new")
    ap.add_argument("out")
    ap.add_argument("--iters", type=int, default=300)
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--new-args", default="", help="tham số thêm cho bản mới, ví dụ 'audit=1' (RC9.0)")
    ap.add_argument("--grid", default="stage6", choices=["stage6", "stage7"])
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    seeds = [int(s) for s in a.seeds.split(",")]
    rows, bad = [], 0
    if a.grid == "stage6":
        grid = [(fam, os.path.join(ROOT, "dataset", "pilot_v3", f"{fam}_s1_d60_P1_t2_d2_e300_c0.4_L1800.json"), METHODS) for fam in PILOTS]
    else:
        grid = []
        base = ["method=alns"] + ALNS + [c for c in COMMON if not c.startswith("policy")]
        meth = {f"DAOB_{p}": base + [f"policy={v}"] for p, v in (("VF", 2), ("MF", 1), ("FF", 0))}
        for fam in ("C101", "RC101"):
            for fl, tok, d in (("REF", "t2_d2", "dataset/pilot_v3"), ("D-", "t2_d1", "dataset/stage7_fleet/pilot"),
                               ("T-", "t1_d2", "dataset/stage7_fleet/pilot")):
                grid.append((f"{fam}/{fl}", os.path.join(ROOT, d, f"{fam}_s1_d60_P1_{tok}_e300_c0.4_L1800.json"), meth))
    for fam, inst, methods in grid:
        for label, margs in methods.items():
            for seed in seeds:
                sols = {}
                for tag, binary in (("frozen", a.frozen), ("new", a.new)):
                    sol = os.path.join(a.out, f"{label}__{fam.replace('/', '_')}__s{seed}__{tag}.json")
                    extra = a.new_args.split() if tag == "new" else []
                    common = COMMON if a.grid == "stage6" else []
                    cmd = [binary, "--run", inst] + margs + common + [f"iters={a.iters}", f"seed={seed}", f"out={sol}"] + extra
                    r = subprocess.run(cmd, capture_output=True, text=True)
                    if r.returncode != 0:
                        print(f"LỖI chạy {tag}: {' '.join(cmd)}\n{r.stderr[-500:]}", file=sys.stderr)
                        return 1
                    sols[tag] = sol
                d = compare(sols["frozen"], sols["new"])
                s = json.load(open(sols["new"]))["summary"]
                rows.append({"config": label, "instance": fam, "seed": seed, "iters": a.iters, "identical": d is None, "first_diff": d,
                             "profit": s["profit"], "iterations": s["iterations"], "accepted": s["accepted"],
                             "frozen_solution_sha256": sha(sols["frozen"]), "new_solution_sha256": sha(sols["new"])})
                bad += d is not None
                print(f"{label:10s} {fam:9s} s{seed}: {'TRÙNG TỪNG BIT' if d is None else 'KHÁC ' + d}  "
                      f"(lợi nhuận {s['profit']:.4f}, {s['iterations']} vòng)", flush=True)
    res = {"grid": a.grid, "frozen_vrp_sha256": sha(a.frozen), "new_vrp_sha256": sha(a.new), "new_args": a.new_args, "iters": a.iters, "seeds": seeds, "runs": len(rows),
           "identical": len(rows) - bad, "rows": rows}
    json.dump(res, open(os.path.join(a.out, "stage6_regress.json"), "w"), indent=1, ensure_ascii=False)
    print(f"\nHồi quy: {len(rows) - bad}/{len(rows)} lần chạy trùng từng bit với bản đóng băng "
          f"({'V0 ALNS-DAOB và V5 CP-HLNS' if a.grid == 'stage6' else 'ALNS-DAOB VF/MF/FF trên đội xe REF/D-/T-'}, fixed-iteration {a.iters} vòng/epoch{', bản mới thêm ' + a.new_args if a.new_args else ''})")
    print(f"bản đóng băng {res['frozen_vrp_sha256']}\nbản mới       {res['new_vrp_sha256']}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
