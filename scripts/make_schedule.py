#!/usr/bin/env python3
"""rc8 (đặc tả RC8 v1.2.1, Mục 7.5): sinh lịch chạy theo khối, xác định trước, để commit TRƯỚC khi chạy.

Dùng:  python3 scripts/make_schedule.py <kịch_bản_đầy_đủ.toml> <lịch.csv> [<kịch_bản_phần.toml> <lịch_phần.csv> ...]

Khối = (instance, seed, ngân sách). Trong một khối, danh sách cố định L gồm các cặp (cấu hình, phương pháp) theo thứ tự khai báo
trong kịch bản; khối của instance thứ i (đếm từ 0 theo thứ tự trong kịch bản ĐẦY ĐỦ) và seed s chạy theo L dịch vòng (i + s) mod |L|.
Các khối xếp theo instance → ngân sách → seed. Không dùng số ngẫu nhiên. Lịch của một phần (một tập con instance) là các dòng của
lịch đầy đủ thuộc phần đó, giữ nguyên thứ tự, nên chỉ số i luôn lấy theo kịch bản đầy đủ.
"""
import csv
import os
import sys
from collections import OrderedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402

FIELDS = ["order", "block", "instance", "seed", "budget", "offset", "position", "config", "method", "job_id"]


def schedule_rows(sc):
    grid = rs.job_grid(sc)
    inst_index = {inst["path"]: k for k, inst in enumerate(sc["instances"])}
    blocks = OrderedDict()
    for cfg, inst, method, seed in grid:
        key = rs.block_key(sc, cfg, inst, seed)
        blocks.setdefault(key, []).append((cfg, inst, method, seed))
    ordered = sorted(blocks, key=lambda k: (inst_index[k[0]], float(k[2]), k[1]))
    rows, order = [], 0
    for b, key in enumerate(ordered):
        entries = blocks[key]  # thứ tự khai báo (cấu hình → phương pháp)
        m = len(entries)
        off = (inst_index[key[0]] + key[1]) % m
        for pos, (cfg, inst, method, seed) in enumerate(entries[off:] + entries[:off]):
            rows.append({"order": order, "block": b, "instance": inst["path"], "seed": seed, "budget": key[2], "offset": off,
                         "position": pos, "config": cfg["label"], "method": method, "job_id": rs.job_id(cfg, inst, method, seed)})
            order += 1
    return rows


def write(rows, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def main(argv):
    if len(argv) < 2 or len(argv) % 2:
        print(__doc__)
        return 2
    full = rs.load_scenario(argv[0])
    rows = schedule_rows(full)
    write(rows, argv[1])
    print(f"{argv[1]}: {len(rows)} lần chạy, {len({r['block'] for r in rows})} khối")
    for part, out in zip(argv[2::2], argv[3::2]):
        sc = rs.load_scenario(part)
        ids = {rs.job_id(*g) for g in rs.job_grid(sc)}
        sub = [r for r in rows if r["job_id"] in ids]
        if len(sub) != len(ids):
            sys.exit(f"LỖI: {part} có lần chạy không thuộc kịch bản đầy đủ")
        write(sub, out)
        print(f"{out}: {len(sub)} lần chạy")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
