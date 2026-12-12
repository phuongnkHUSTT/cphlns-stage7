#!/usr/bin/env python3
"""rc8 (đặc tả RC8 v1.2.1, Mục 12.5): chuẩn bị chạy lại TOÀN BỘ một số khối, theo điều kiện định trước.

Dùng:  python3 scripts/rerun_blocks.py <kịch_bản_phần.toml> <thư_mục_kết_quả_phần> <lý_do> <khối> [<khối> ...]
rồi:   python3 scripts/run_scenario.py <kịch_bản_phần.toml> --resume

Chỉ dùng khi (1) verify_results.py báo một lần chạy vượt ngưỡng overrun max, hoặc (2) lỗi hạ tầng (job bị huỷ, runner mất kết nối,
thiếu output, checker không chạy được). <lý_do> ghi nguyên nhân ĐÃ kiểm tra (log runner, thời gian, CPU) và bắt đầu bằng
"overrun:" hoặc "ha_tang:". Không dùng vì lợi nhuận.

Việc làm: chuyển nguyên kết quả gốc của mọi lần chạy trong khối (dòng results.jsonl, lời giải, báo cáo checker) vào
`rerun/original/block_<khối>/` (không xoá, không ghi đè), bỏ các dòng đó khỏi results.jsonl, xoá results.csv, ghi `rerun/log.json`.
Mỗi khối chạy lại tối đa MỘT lần: khối đã có trong log thì từ chối (dừng nghiệm thu để kiểm tra kỹ thuật).
"""
import csv
import datetime
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402


def main(scenario, out_dir, reason, blocks):
    if not (reason.startswith("overrun:") or reason.startswith("ha_tang:")) or len(reason.split(":", 1)[1].strip()) < 10:
        sys.exit("LỖI: lý do phải bắt đầu bằng 'overrun:' hoặc 'ha_tang:' và mô tả nguyên nhân đã kiểm tra")
    sc = rs.load_scenario(scenario)
    if not sc.get("schedule"):
        sys.exit("LỖI: kịch bản không chạy theo khối")
    sched = list(csv.DictReader(open(os.path.join(out_dir, "schedule.csv"))))
    log_path = os.path.join(out_dir, "rerun", "log.json")
    log = json.load(open(log_path)) if os.path.exists(log_path) else []
    done_blocks = {e["block"] for e in log}
    jobs_by_block = {}
    for s in sched:
        jobs_by_block.setdefault(s["block"], []).append(s["job_id"])
    for b in blocks:
        if b not in jobs_by_block:
            sys.exit(f"LỖI: không có khối {b} trong lịch")
        if b in done_blocks:
            sys.exit(f"DỪNG: khối {b} đã chạy lại một lần; không chạy lại nữa, cần kiểm tra kỹ thuật")
    jsonl = os.path.join(out_dir, "results.jsonl")
    lines = [json.loads(x) for x in open(jsonl)]
    for b in blocks:
        dest = os.path.join(out_dir, "rerun", "original", f"block_{b}")
        if os.path.exists(dest):
            sys.exit(f"LỖI: {dest} đã tồn tại")
        os.makedirs(dest)
        ids = set(jobs_by_block[b])
        with open(os.path.join(dest, "results.jsonl"), "w") as f:
            for r in lines:
                if r.get("_job") in ids:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
        for jid in ids:
            for sub in ("solutions", "checks"):
                src = os.path.join(out_dir, sub, jid + ".json")
                if os.path.exists(src):
                    os.makedirs(os.path.join(dest, sub), exist_ok=True)
                    shutil.move(src, os.path.join(dest, sub, jid + ".json"))
        lines = [r for r in lines if r.get("_job") not in ids]
        log.append({"block": b, "jobs": sorted(ids), "reason": reason, "time": datetime.datetime.now().isoformat(timespec="seconds")})
    with open(jsonl, "w") as f:
        for r in lines:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if os.path.exists(os.path.join(out_dir, "results.csv")):
        os.remove(os.path.join(out_dir, "results.csv"))
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    json.dump(log, open(log_path, "w"), ensure_ascii=False, indent=1)
    print(f"Đã chuẩn bị chạy lại {len(blocks)} khối; kết quả gốc lưu ở {os.path.join(out_dir, 'rerun', 'original')}.")
    print(f"Tiếp theo: python3 scripts/run_scenario.py {scenario} --resume")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 5:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]))
