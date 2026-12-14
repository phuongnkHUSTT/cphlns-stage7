#!/usr/bin/env python3
"""Stage 5 v1.1.2: gom các phần từ nhiều lần bấm workflow (theo thứ tự thời gian) trước khi ghép, kiểm lịch sử chạy lại.

Dùng:  python3 scripts/stage5_collect.py <tên_kịch_bản> <số_phần> <thư_mục_ra> <run_1> [<run_2> …]
  <run_i> là thư mục chứa artifact của lần bấm thứ i (mỗi phần là thư mục con <tên>_part<k>), xếp theo thứ tự chạy.

Với mỗi phần k, chuỗi artifact của phần đó qua các lần bấm phải hợp lệ:
  - artifact đầu tiên là bản GỐC (không có rerun/log.json); thiếu bản gốc → dừng;
  - mỗi artifact sau là một lần chạy lại DẪN XUẤT từ artifact ngay trước nó: nhật ký chạy lại (rerun/log.json) chứa nguyên nhật ký
    của artifact trước làm tiền tố và thêm ít nhất một khối mới; khối mới chưa từng chạy lại (mỗi khối tối đa một lần) — vì vậy
    không thể chạy lại lần hai từ artifact gốc khi đã có một lần chạy lại;
  - các khối KHÔNG được chạy lại giữ nguyên từng dòng kết quả, lời giải và báo cáo checker (so SHA-256) của artifact trước;
  - kết quả gốc của khối chạy lại được lưu nguyên vẹn ở rerun/original/block_<b>/ (trùng dòng và tệp của artifact trước);
  - lý do chạy lại bắt đầu bằng "overrun:" hoặc "ha_tang:".
Phần được chọn là artifact cuối của chuỗi (toàn bộ kết quả lần chạy lại hợp lệ, không chọn kết quả tốt hơn). Ghi <thư_mục_ra>/<tên>_part<k>
và nhật ký gom <thư_mục_ra>/collect_log.json. Sai bất kỳ điều kiện nào → in lỗi, thoát 1.
"""
import hashlib
import json
import os
import shutil
import sys


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest() if os.path.exists(path) else None


def jsonl(path):
    out = {}
    for line in open(path):
        if line.strip():
            r = json.loads(line)
            out[r["_job"]] = r
    return out


def rerun_log(d):
    p = os.path.join(d, "rerun", "log.json")
    return json.load(open(p)) if os.path.exists(p) else []


def files(d, jid):
    return (sha(os.path.join(d, "solutions", jid + ".json")), sha(os.path.join(d, "checks", jid + ".json")))


def check_step(prev, cur):
    """cur phải là lần chạy lại dẫn xuất từ prev."""
    errs = []
    lp, lc = rerun_log(prev), rerun_log(cur)
    if lc[:len(lp)] != lp:
        return [f"{cur}: nhật ký chạy lại không chứa nhật ký của artifact trước ({prev}) — chạy lại không dẫn xuất từ kết quả mới nhất "
                "(ví dụ chạy lại lần hai từ artifact gốc)"]
    new = lc[len(lp):]
    if not new:
        return [f"{cur}: thay thế phần mà không có khối chạy lại mới"]
    old_blocks = [e["block"] for e in lp]
    seen = set(old_blocks)
    for e in new:
        if e["block"] in seen:
            errs.append(f"{cur}: khối {e['block']} chạy lại lần thứ hai")
        seen.add(e["block"])
        if not str(e.get("reason", "")).startswith(("overrun:", "ha_tang:")):
            errs.append(f"{cur}: khối {e['block']}: lý do chạy lại không hợp lệ ({e.get('reason')!r})")
    jp, jc = jsonl(os.path.join(prev, "results.jsonl")), jsonl(os.path.join(cur, "results.jsonl"))
    rerun_jobs = {j for e in new for j in e["jobs"]}
    if set(jp) != set(jc):
        errs.append(f"{cur}: tập lần chạy khác artifact trước")
    for jid in sorted(set(jp) & set(jc)):
        if jid in rerun_jobs:
            continue
        if jp[jid] != jc[jid] or files(prev, jid) != files(cur, jid):
            errs.append(f"{cur}: lần chạy {jid} không thuộc khối chạy lại nhưng khác artifact trước")
    for e in new:
        od = os.path.join(cur, "rerun", "original", f"block_{e['block']}")
        if not os.path.isdir(od):
            errs.append(f"{cur}: thiếu kết quả gốc của khối {e['block']}")
            continue
        orig = jsonl(os.path.join(od, "results.jsonl"))
        for jid in e["jobs"]:
            if jid not in jp:
                errs.append(f"{cur}: khối {e['block']}: {jid} không có trong artifact trước")
            elif orig.get(jid) != jp[jid] or files(od, jid) != files(prev, jid):
                errs.append(f"{cur}: khối {e['block']}: kết quả gốc của {jid} không được lưu nguyên vẹn")
    for b in old_blocks:  # kết quả gốc của các lần chạy lại trước phải được mang theo nguyên vẹn
        a, c = os.path.join(prev, "rerun", "original", f"block_{b}"), os.path.join(cur, "rerun", "original", f"block_{b}")
        fa = {os.path.relpath(os.path.join(r, f), a): sha(os.path.join(r, f)) for r, _, fs in os.walk(a) for f in fs}
        fc = {os.path.relpath(os.path.join(r, f), c): sha(os.path.join(r, f)) for r, _, fs in os.walk(c) for f in fs}
        if fa != fc:
            errs.append(f"{cur}: kết quả gốc của khối {b} (lần chạy lại trước) không được giữ nguyên")
    return errs


def collect(name, nparts, out, runs):
    errs, log = [], {}
    os.makedirs(out, exist_ok=True)
    for k in range(1, nparts + 1):
        part = f"{name}_part{k}"
        chain = [os.path.join(r, part) for r in runs if os.path.isdir(os.path.join(r, part))]
        if not chain:
            errs.append(f"thiếu phần {part}")
            continue
        if rerun_log(chain[0]):
            errs.append(f"{part}: thiếu artifact gốc (artifact sớm nhất {chain[0]} đã là lần chạy lại); thêm run ID gốc vào merge_runs")
            continue
        step_errs = []
        for prev, cur in zip(chain, chain[1:]):
            step_errs += check_step(prev, cur)
        errs += step_errs
        if step_errs:
            continue
        dest = os.path.join(out, part)
        if os.path.exists(dest):
            shutil.rmtree(dest)
        shutil.copytree(chain[-1], dest)
        log[part] = {"chain": chain, "reruns": rerun_log(chain[-1])}
    json.dump(log, open(os.path.join(out, "collect_log.json"), "w"), ensure_ascii=False, indent=1)
    return errs, log


def main(argv):
    if len(argv) < 4:
        print(__doc__)
        return 2
    errs, log = collect(argv[0], int(argv[1]), argv[2], argv[3:])
    for part, e in log.items():
        print(f"{part}: {' → '.join(e['chain'])}" + (f"; chạy lại khối {[x['block'] for x in e['reruns']]}" if e["reruns"] else ""))
    if errs:
        for e in errs:
            print("LỖI:", e)
        print(f"FAIL: {len(errs)} lỗi; không ghép")
        return 1
    print(f"Gom đủ {len(log)} phần; lịch sử chạy lại hợp lệ")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
