#!/usr/bin/env python3
"""In khối [[instances]] (đường dẫn + sha256) cho tệp kịch bản, từ một hoặc nhiều tệp / thư mục instance.

Dùng:  python3 scripts/pin_instances.py dataset/pilot_v3/*.json >> scenarios/<tên>.toml
Chỉ người lập kịch bản (thầy, đồng nghiệp) chạy lệnh này; sinh viên không sửa kịch bản.
"""
import glob
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(paths):
    files = []
    for p in paths:
        files += sorted(glob.glob(os.path.join(p, "*.json"))) if os.path.isdir(p) else [p]
    for f in files:
        h = hashlib.sha256(open(f, "rb").read()).hexdigest()
        rel = os.path.relpath(os.path.abspath(f), ROOT)
        print(f'[[instances]]\npath = "{rel}"\nsha256 = "{h}"\n')


if __name__ == "__main__":
    main(sys.argv[1:])
