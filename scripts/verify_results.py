#!/usr/bin/env python3
"""Nghiệm thu một thư mục kết quả so với kịch bản: đủ đúng từng lần chạy, mọi lần chạy `ok`, checker đạt, lời giải và báo cáo
checker còn nguyên (khớp SHA-256 đã ghi), cùng một mã nguồn (không `+dirty`) và đúng checker của kho mã hiện tại.

Dùng:  python3 scripts/verify_results.py <kịch_bản.toml> <thư_mục_kết_quả>
In "PASS: ..." và thoát 0 nếu đạt; ngược lại in từng lỗi và thoát 1.

rc8 (đặc tả RC8 v1.2.1): thêm các kiểm tra
- bất biến: `policy_violations`, `br_completion_failed`, `br_invariant_failed`, `br_policy_violations` phải bằng 0; bộ đếm nhánh
  khớp nhau (`br_attempts = br_outcomes`);
- chạy theo khối (`schedule`): lịch khớp tệp đã commit; mọi lần chạy của một khối trên cùng runner/job;
- overrun (fixed_time, Mục 12.5): o = thời gian lần họp − τ. Tỉ lệ epoch có o > 1 ms và P99(o) tính trên toàn bộ epoch của mỗi
  (cấu hình, phương pháp); max(o) theo từng lần chạy. Ngưỡng lấy từ bảng `[overrun]` của kịch bản (`rate_1ms_max`,
  `p99_frac_max`, `max_frac_max`, phân số của τ); chưa có bảng này thì chỉ in số đo. Vượt max(o) → liệt kê khối cần chạy lại
  (rerun_blocks.py, tối đa một lần); vượt ngưỡng tổng hợp hoặc khối đã chạy lại vẫn vi phạm → DỪNG NGHIỆM THU.
"""
import csv
import itertools
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402


def main(scenario, out_dir):
    sc = rs.load_scenario(scenario)
    grid = rs.job_grid(sc)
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
    errors += rc8_checks(sc, out_dir, rows, ids)
    if errors:
        for e in errors[:100]:
            print("LỖI:", e)
        print(f"FAIL: {len(errors)} lỗi")
        return 1
    print(f"PASS: {len(expected)}/{len(expected)} lần chạy đúng kịch bản, checker đạt, lời giải và báo cáo khớp SHA-256; "
          f"git {next(iter(revs))}; {len(bins)} bản dịch vrp")
    return 0


def _num(r, k):
    v = r.get(k, "")
    try:
        return float(v) if v not in ("", None) else 0.0
    except ValueError:
        return 0.0


def percentile(xs, q):
    """Phân vị kiểu "nearest rank": phần tử thứ ⌈q·n⌉ của dãy đã sắp xếp."""
    xs = sorted(xs)
    if not xs:
        return 0.0
    return xs[min(len(xs), max(1, math.ceil(q * len(xs)))) - 1]


def rc8_checks(sc, out_dir, rows, ids):
    errors = []
    for jid, r in zip(ids, rows):
        for k in ("policy_violations", "br_completion_failed", "br_invariant_failed", "br_policy_violations"):
            if _num(r, k) != 0:
                errors.append(f"{jid}: {k} = {r.get(k)} (phải bằng 0; lỗi bất biến cần điều tra)")
        if r.get("br_attempts", "") != "" and _num(r, "br_attempts") != _num(r, "br_outcomes"):
            errors.append(f"{jid}: br_attempts ≠ br_outcomes (kế toán nhánh sai)")
    # lịch khối
    if sc.get("schedule"):
        sched_path = os.path.join(rs.ROOT, sc["schedule"])
        kept = os.path.join(out_dir, "schedule.csv")
        if not os.path.exists(kept) or rs.sha256(kept) != rs.sha256(sched_path):
            errors.append("schedule.csv trong kết quả không khớp tệp lịch đã commit")
        else:
            block_of = {s["job_id"]: s["block"] for s in csv.DictReader(open(kept))}
            where = {}
            for jid, r in zip(ids, rows):
                b = block_of.get(jid)
                w = (r.get("runner", ""), r.get("gh_job", ""))
                if b is not None and where.setdefault(b, w) != w:
                    errors.append(f"khối {b}: các lần chạy không cùng runner/job ({where[b]} và {w})")
    # overrun
    if sc["budget_mode"] == "fixed_time" and sc.get("keep_solutions", True):
        thr = sc.get("overrun", {})
        per_run_max, agg = {}, {}
        for jid, r in zip(ids, rows):
            if r["status"] != "ok":
                continue
            tau = _num(r, "time_limit")
            try:
                eps = json.load(open(os.path.join(out_dir, "solutions", jid + ".json")))["epochs"]
            except (OSError, ValueError, KeyError):
                errors.append(f"{jid}: không đọc được epoch log để kiểm overrun")
                continue
            o = [max(0.0, e["seconds"] - tau) for e in eps]
            per_run_max[jid] = (max(o) if o else 0.0, tau)
            agg.setdefault((r["config"], r["method"], tau), []).extend(o)
        print("Overrun theo (cấu hình, phương pháp, τ): tỉ lệ epoch > 1 ms | P99 (ms) | max (ms) | số epoch")
        stop = False
        for (cfg, m, tau), o in sorted(agg.items()):
            rate = sum(x > 1e-3 for x in o) / max(1, len(o))
            p99 = percentile(o, 0.99)
            print(f"  {cfg}/{m} τ={tau}: {100 * rate:.2f}% | {1e3 * p99:.2f} | {1e3 * max(o or [0]):.2f} | {len(o)}")
            if "rate_1ms_max" in thr and rate > thr["rate_1ms_max"]:
                errors.append(f"DỪNG NGHIỆM THU: {cfg}/{m}: tỉ lệ epoch overrun > 1 ms = {100 * rate:.2f}% vượt {100 * thr['rate_1ms_max']:.2f}%")
                stop = True
            if "p99_frac_max" in thr and p99 > thr["p99_frac_max"] * tau:
                errors.append(f"DỪNG NGHIỆM THU: {cfg}/{m}: P99 overrun {1e3 * p99:.2f} ms vượt {thr['p99_frac_max']}·τ")
                stop = True
        if not thr:
            print("  (chưa có bảng [overrun] trong kịch bản: chỉ in số đo, chưa áp ngưỡng)")
        if "max_frac_max" in thr:
            reruns = {}
            log = os.path.join(out_dir, "rerun", "log.json")
            if os.path.exists(log):
                for e in json.load(open(log)):
                    for j in e["jobs"]:
                        reruns[j] = reruns.get(j, 0) + 1
            blocks = set()
            block_of = {}
            if os.path.exists(os.path.join(out_dir, "schedule.csv")):
                block_of = {s["job_id"]: s["block"] for s in csv.DictReader(open(os.path.join(out_dir, "schedule.csv")))}
            for jid, (mx, tau) in per_run_max.items():
                if mx > thr["max_frac_max"] * tau:
                    if reruns.get(jid, 0) >= 1:
                        errors.append(f"DỪNG NGHIỆM THU: {jid} đã chạy lại một lần mà overrun max {1e3 * mx:.1f} ms vẫn vượt ngưỡng")
                    else:
                        blocks.add(block_of.get(jid, "?"))
                        errors.append(f"{jid}: overrun max {1e3 * mx:.1f} ms vượt {thr['max_frac_max']}·τ")
            if blocks:
                errors.append(f"khối cần chạy lại (tối đa một lần, ghi nguyên nhân): {sorted(blocks, key=str)} → scripts/rerun_blocks.py")
        if stop:
            errors.append("Vi phạm ngưỡng tổng hợp: dừng nghiệm thu để kiểm tra kỹ thuật, không chạy lại tuỳ ý.")
    return errors


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
