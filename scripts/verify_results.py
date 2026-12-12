#!/usr/bin/env python3
"""Nghiệm thu một thư mục kết quả so với kịch bản: đủ đúng từng lần chạy, mọi lần chạy `ok`, checker đạt, lời giải và báo cáo
checker còn nguyên (khớp SHA-256 đã ghi), cùng một mã nguồn (không `+dirty`) và đúng checker của kho mã hiện tại.

Dùng:  python3 scripts/verify_results.py <kịch_bản.toml> <thư_mục_kết_quả>
In "PASS: ..." và thoát 0 nếu đạt; ngược lại in từng lỗi và thoát 1.
"""
import csv
import itertools
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402


def main(scenario, out_dir):
    sc = rs.load_scenario(scenario)
    grid = list(itertools.product(sc["_configs"], sc["instances"], sc["methods"], sc["seeds"]))
    expected = {rs.job_id(*g) for g in grid}
    errors = []
    rows = list(csv.DictReader(open(os.path.join(out_dir, "results.csv"))))
    ids = [f"{r['config']}__{os.path.splitext(os.path.basename(r['instance']))[0]}__{r['method']}__s{r['seed']}" for r in rows]
    if len(ids) != len(set(ids)):
        errors.append("có lần chạy bị ghi trùng")
    missing, extra = expected - set(ids), set(ids) - expected
    errors += [f"thiếu lần chạy {j}" for j in sorted(missing)[:20]]
    errors += [f"thừa lần chạy {j}" for j in sorted(extra)[:20]]
    checker_now = rs.sha256(rs.CHECKER)
    revs, checkers, bins = set(), set(), set()
    inst_sha = {i["path"]: i["sha256"] for i in sc["instances"]}
    for jid, r in zip(ids, rows):
        revs.add(r.get("git_rev"))
        checkers.add(r.get("checker_sha256"))
        bins.add(r.get("vrp_sha256"))
        if r["status"] != "ok" or r.get("check_errors") not in ("0", 0):
            errors.append(f"{jid}: status={r['status']} check_errors={r.get('check_errors')} {r.get('error', '')}")
            continue
        if inst_sha.get(r["instance"]) != r.get("instance_sha256"):
            errors.append(f"{jid}: checksum instance không khớp kịch bản")
        sol = os.path.join(out_dir, "solutions", jid + ".json")
        rep = os.path.join(out_dir, "checks", jid + ".json")
        try:
            if sc.get("keep_solutions", True) and rs.sha256(sol) != r.get("solution_sha256"):
                errors.append(f"{jid}: lời giải không khớp SHA-256 đã ghi")
            if rs.sha256(rep) != r.get("report_sha256"):
                errors.append(f"{jid}: báo cáo checker không khớp SHA-256 đã ghi")
            report = json.load(open(rep))
            if not (report.get("ok") is True and report.get("n_errors") == 0):
                errors.append(f"{jid}: báo cáo checker không đạt")
        except OSError as ex:
            errors.append(f"{jid}: thiếu tệp ({ex.filename})")
        except ValueError:
            errors.append(f"{jid}: báo cáo checker hỏng (không đọc được JSON)")
    if len(revs) != 1 or any((v or "").endswith("+dirty") for v in revs):
        errors.append(f"git revision không thống nhất hoặc có thay đổi chưa commit: {sorted(map(str, revs))}")
    if checkers != {checker_now}:
        errors.append(f"checker đã dùng {sorted(map(str, checkers))} khác checker của kho mã hiện tại {checker_now}")
    if errors:
        for e in errors[:100]:
            print("LỖI:", e)
        print(f"FAIL: {len(errors)} lỗi")
        return 1
    print(f"PASS: {len(expected)}/{len(expected)} lần chạy đúng kịch bản, checker đạt, lời giải và báo cáo khớp SHA-256; "
          f"git {next(iter(revs))}; {len(bins)} bản dịch vrp")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
