#!/usr/bin/env python3
"""Ghép kết quả của nhiều phần một kịch bản (chạy song song trên nhiều máy) thành một thư mục kết quả duy nhất.

Dùng:  python3 scripts/merge_results.py <kịch_bản_đầy_đủ.toml> <thư_mục_ra> <thư_mục_phần_1> <thư_mục_phần_2> ...

Không sửa dòng kết quả nào: chỉ nối `results.jsonl`, chép lời giải và báo cáo checker, dựng lại `results.csv` và
`manifest.json`. Từ chối ghép khi trùng lần chạy giữa các phần. Sau khi ghép, chạy `verify_results.py` với kịch bản đầy đủ.
"""
import csv
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario  # noqa: E402


def main(scenario, out_dir, parts):
    if os.path.exists(out_dir) and os.listdir(out_dir):
        sys.exit(f"LỖI: {out_dir} đã có dữ liệu")
    for sub in ("solutions", "checks"):
        os.makedirs(os.path.join(out_dir, sub), exist_ok=True)
    rows, seen, manifests = [], set(), []
    for part in parts:
        with open(os.path.join(part, "results.jsonl")) as f:
            for line in f:
                r = json.loads(line)
                if r["_job"] in seen:
                    sys.exit(f"LỖI: lần chạy {r['_job']} có ở nhiều phần")
                seen.add(r["_job"])
                rows.append(r)
        for sub in ("solutions", "checks"):
            src = os.path.join(part, sub)
            if os.path.isdir(src):
                for name in os.listdir(src):
                    shutil.copy2(os.path.join(src, name), os.path.join(out_dir, sub, name))
        with open(os.path.join(part, "manifest.json")) as f:
            manifests.append(json.load(f))
    with open(os.path.join(out_dir, "results.jsonl"), "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    cols = run_scenario.CSV_FIRST + sorted({k for r in rows for k in r} - set(run_scenario.CSV_FIRST) - {"_job", "_key"})
    with open(os.path.join(out_dir, "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    shutil.copy(scenario, os.path.join(out_dir, "scenario.toml"))
    # rc8: lịch khối của kịch bản đầy đủ (số khối của các phần giữ nguyên theo lịch đầy đủ) và nhật ký chạy lại của các phần.
    sc = run_scenario.load_scenario(scenario)
    if sc.get("schedule"):
        shutil.copy(os.path.join(run_scenario.ROOT, sc["schedule"]), os.path.join(out_dir, "schedule.csv"))
    rerun_log = []
    for part in parts:
        lp = os.path.join(part, "rerun", "log.json")
        if os.path.exists(lp):
            rerun_log += json.load(open(lp))
            shutil.copytree(os.path.join(part, "rerun", "original"), os.path.join(out_dir, "rerun", "original"), dirs_exist_ok=True)
    if rerun_log:
        json.dump(rerun_log, open(os.path.join(out_dir, "rerun", "log.json"), "w"), ensure_ascii=False, indent=1)
    status = {}
    for r in rows:
        status[r["status"]] = status.get(r["status"], 0) + 1
    manifest = {"merged_from": [os.path.basename(os.path.normpath(p)) for p in parts], "parts": manifests,
                "git_revs": sorted({m["git_rev"] for m in manifests}), "rows_written": len(rows), "status_counts": status}
    with open(os.path.join(out_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"Đã ghép {len(parts)} phần: {len(rows)} lần chạy, trạng thái {status}")


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(2)
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
