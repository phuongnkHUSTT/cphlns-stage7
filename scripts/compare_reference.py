#!/usr/bin/env python3
"""rc7: hồi quy trực tiếp với kết quả đã chạy trước đó (cùng instance, seed, tham số, ngân sách số vòng lặp).

Dùng:  python3 scripts/compare_reference.py <thư_mục_kết_quả> <reference.csv>

Mỗi dòng kết quả được so với dòng tham chiếu cùng (config, instance, seed): lợi nhuận, doanh thu, chi phí, số đơn nhận / từ chối,
số vòng lặp, số ứng viên và các bộ đếm JCAR phải trùng (sai khác ≤ 1e-6). In "PASS: n/n" và thoát 0 nếu mọi dòng trùng và mọi dòng
có tham chiếu; ngược lại in từng chỗ lệch và thoát 1.
"""
import csv
import os
import sys

FIELDS = ["profit", "value", "cost", "accepted", "rejected", "iterations", "candidates", "jcar", "jcar_success", "jcar_rollback", "jcar_accepted"]


def main(out_dir, ref_path):
    ref = {(r["config"], r["instance"], r["seed"]): r for r in csv.DictReader(open(ref_path))}
    rows = list(csv.DictReader(open(os.path.join(out_dir, "results.csv"))))
    bad, n = [], 0
    for r in rows:
        k = (r["config"], r["instance"], r["seed"])
        if k not in ref:
            bad.append(f"không có tham chiếu cho {k}")
            continue
        n += 1
        for f in FIELDS:
            a, b = r.get(f, ""), ref[k].get(f, "")
            if a == "" or b == "":
                continue
            if abs(float(a) - float(b)) > 1e-6 * max(1.0, abs(float(b))):
                bad.append(f"{k}: {f} = {a}, tham chiếu {b}")
    if bad or not rows:
        print("\n".join(bad[:50]) or "không có dòng kết quả")
        print(f"FAIL: {len(bad)} chỗ lệch trên {len(rows)} lần chạy")
        return 1
    print(f"PASS: {n}/{len(rows)} lần chạy trùng tham chiếu ({os.path.basename(ref_path)}) ở {len(FIELDS)} chỉ số")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
