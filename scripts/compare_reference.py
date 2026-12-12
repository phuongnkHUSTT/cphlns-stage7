#!/usr/bin/env python3
"""rc7.1 (B1): hồi quy trực tiếp với kết quả đã chạy trước đó, so từng lần chạy.

Dùng:  python3 scripts/compare_reference.py <kịch_bản.toml> <thư_mục_kết_quả> <reference.csv>

- Tập lần chạy kỳ vọng lấy từ kịch bản (cấu hình × instance × phương pháp × seed); mỗi lần chạy phải có đúng một dòng kết quả
  trạng thái `ok` và đúng một dòng tham chiếu cùng khoá (cấu hình, instance, phương pháp, seed). Thiếu, thừa hoặc trùng ở bất kỳ phía
  nào đều là lỗi.
- Ngân sách (số vòng tối đa mỗi lần họp) của kết quả phải khớp kịch bản.
- Chỉ tiêu nguyên phải giống hệt; chỉ tiêu thực sai khác tuyệt đối không quá 1e-9 (lời giải tất định, số được xuất đủ chữ số).
- Thiếu chỉ tiêu bắt buộc ở bất kỳ phía nào là lỗi.
In "PASS: n/n" và thoát 0 nếu đạt; ngược lại in từng lỗi và thoát 1.
"""
import csv
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402

INT_FIELDS = ["accepted", "rejected", "iterations", "candidates", "jcar", "jcar_success", "jcar_rollback", "jcar_accepted"]
REAL_FIELDS = ["profit", "value", "cost"]
TOL = 1e-9


def main(scenario, out_dir, ref_path):
    sc = rs.load_scenario(scenario)
    expected = {(cfg["label"], inst["path"], m, str(seed)): cfg for cfg, inst, m, seed in rs.job_grid(sc)}
    rows = list(csv.DictReader(open(os.path.join(out_dir, "results.csv"))))
    refs = list(csv.DictReader(open(ref_path)))
    errors = []
    key = lambda r: (r["config"], r["instance"], r["method"], str(r["seed"]))
    for name, data in (("kết quả", rows), ("tham chiếu", refs)):
        for k, c in Counter(key(r) for r in data).items():
            if c > 1 and k in expected:
                errors.append(f"{name}: {k} xuất hiện {c} lần")
    res = {key(r): r for r in rows}
    ref = {key(r): r for r in refs}
    for k, cfg in expected.items():
        r, f = res.get(k), ref.get(k)
        if r is None:
            errors.append(f"thiếu kết quả {k}")
            continue
        if f is None:
            errors.append(f"thiếu tham chiếu {k}")
            continue
        if r.get("status") != "ok":
            errors.append(f"{k}: trạng thái {r.get('status')}")
        if str(r.get("max_iterations")) != str(cfg.get("max_iterations")):
            errors.append(f"{k}: ngân sách {r.get('max_iterations')} khác kịch bản {cfg.get('max_iterations')}")
        for fld in INT_FIELDS + REAL_FIELDS:
            a, b = r.get(fld, ""), f.get(fld, "")
            if a == "" or b == "":
                errors.append(f"{k}: thiếu chỉ tiêu {fld} ({'kết quả' if a == '' else 'tham chiếu'})")
                continue
            if fld in INT_FIELDS:
                if int(float(a)) != int(float(b)) or float(a) != int(float(a)):
                    errors.append(f"{k}: {fld} = {a}, tham chiếu {b}")
            elif abs(float(a) - float(b)) > TOL:
                errors.append(f"{k}: {fld} = {a}, tham chiếu {b} (lệch {abs(float(a) - float(b)):.3g})")
    extra = set(res) - set(expected)
    errors += [f"thừa kết quả {k}" for k in sorted(extra)[:20]]
    if errors:
        print("\n".join(errors[:60]))
        print(f"FAIL: {len(errors)} lỗi")
        return 1
    print(f"PASS: {len(expected)}/{len(expected)} lần chạy trùng tham chiếu ({os.path.basename(ref_path)}): "
          f"{len(INT_FIELDS)} chỉ tiêu nguyên giống hệt, {len(REAL_FIELDS)} chỉ tiêu thực lệch ≤ {TOL:g}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3]))
