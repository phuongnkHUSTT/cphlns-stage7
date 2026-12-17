#!/usr/bin/env python3
"""Stage 7 (đặc tả Stage 7 v1.1, Mục S7-C): sinh biến thể đội xe từ instance đã đóng băng. KHÔNG ghi đè dữ liệu Stage 5.

Phép biến đổi (xác định, chốt trước): chỉ đổi `fleets.truck.count` / `fleets.drone.count` và `instance_id`; thêm khối
`derived_from` (instance gốc, đường dẫn, SHA-256, phép biến đổi). Mọi trường khác (yêu cầu, thời điểm xuất hiện, giá trị, cửa
sổ, tốc độ, chi phí, metadata `scenario`) giữ nguyên giá trị. ID mới thay token đội xe `_t2_d2_` của ID gốc:

  REF  2 truck + 2 drone   = tệp gốc (không sao chép)
  D-   2 truck + 1 drone   `_t2_d1_`
  T-   1 truck + 2 drone   `_t1_d2_`

Nguồn: 30 instance benchmark (production) và 2 instance pilot C101, RC101 (pilot kỹ thuật S7-C), trùng từng byte với manifest 48
instance đóng băng. Đích: dataset/stage7_fleet/{benchmark,pilot}/, kèm manifest.csv và SHA256SUMS.txt.

Dùng:
  python3 scripts/stage7_data.py generate    sinh lại toàn bộ dataset/stage7_fleet/ (xoá bản cũ trong thư mục này)
  python3 scripts/stage7_data.py check       kiểm: bộ chuẩn sinh lại trùng từng byte, phép biến đổi đúng từng trường, checksum
"""
import csv
import hashlib
import io
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stage5  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = "dataset/stage7_fleet"
DataError = stage5.DataError
FLEETS = {"REF": (2, 2), "D-": (2, 1), "T-": (1, 2)}
TOKEN = {"D-": "_t2_d1_", "T-": "_t1_d2_"}
PILOT_BASES = ["C101", "RC101"]
FIELDS = ["instance_id", "path", "sha256", "fleet", "trucks", "drones", "split", "base_instance_id", "base_path", "base_sha256"]


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sources():
    """(split, manifest row) của các instance gốc: 30 benchmark và 2 pilot; dữ liệu phải khớp manifest đóng băng."""
    stage5.check_data("production")
    stage5.check_data("smoke")
    rows = stage5.manifest_rows()
    bench = sorted((r for r in rows if r["split"] == "benchmark"), key=lambda r: r["instance_id"])
    pilot = sorted((r for r in rows if r["split"] == "pilot" and r["instance_id"].split("_")[0] in PILOT_BASES), key=lambda r: r["instance_id"])
    if len(bench) != 30 or len(pilot) != 2:
        raise DataError("cần 30 instance benchmark và 2 pilot C101, RC101")
    return [("benchmark", r) for r in bench] + [("pilot", r) for r in pilot]


def transform(raw, fleet, base_id, base_path, base_sha):
    d = json.loads(raw)
    t, dr = FLEETS[fleet]
    if "_t2_d2_" not in d["instance_id"] or (d["fleets"]["truck"]["count"], d["fleets"]["drone"]["count"]) != (2, 2):
        raise DataError(f"{base_id}: instance gốc không phải đội 2T+2D")
    d["instance_id"] = d["instance_id"].replace("_t2_d2_", TOKEN[fleet])
    d["fleets"]["truck"]["count"] = t
    d["fleets"]["drone"]["count"] = dr
    d["derived_from"] = {"instance_id": base_id, "path": base_path, "sha256": base_sha,
                         "transform": f"stage7 S7-C fleet {fleet}: fleets.truck.count 2->{t}, fleets.drone.count 2->{dr}; instance_id token _t2_d2_ -> {TOKEN[fleet]}"}
    return (json.dumps(d, ensure_ascii=False, indent=1) + "\n").encode()


def build():
    """{đường dẫn tương đối: bytes} của mọi tệp sinh ra, cộng các dòng manifest (gồm REF trỏ về tệp gốc)."""
    files, man = {}, []
    for split, r in sources():
        base_path = stage5.repo_path(r)
        raw = open(os.path.join(ROOT, base_path), "rb").read()
        man.append({"instance_id": r["instance_id"], "path": base_path, "sha256": r["sha256"], "fleet": "REF", "trucks": 2, "drones": 2,
                    "split": split, "base_instance_id": r["instance_id"], "base_path": base_path, "base_sha256": r["sha256"]})
        for fleet in ("D-", "T-"):
            b = transform(raw, fleet, r["instance_id"], base_path, r["sha256"])
            iid = json.loads(b)["instance_id"]
            rel = f"{DIR}/{split}/{iid}.json"
            files[rel] = b
            man.append({"instance_id": iid, "path": rel, "sha256": sha_bytes(b), "fleet": fleet, "trucks": FLEETS[fleet][0],
                        "drones": FLEETS[fleet][1], "split": split, "base_instance_id": r["instance_id"], "base_path": base_path,
                        "base_sha256": r["sha256"]})
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(man)
    files[f"{DIR}/manifest.csv"] = buf.getvalue().encode()
    sums = "".join(f"{sha_bytes(files[p])}  {os.path.relpath(p, DIR)}\n" for p in sorted(files) if p.endswith(".json"))
    files[f"{DIR}/SHA256SUMS.txt"] = sums.encode()
    return files, man


def generate():
    files, man = build()
    d = os.path.join(ROOT, DIR)
    if os.path.isdir(d):
        shutil.rmtree(d)
    for rel, b in files.items():
        p = os.path.join(ROOT, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b)
    print(f"Stage 7: {sum(1 for m in man if m['fleet'] != 'REF')} biến thể đội xe (30 benchmark + 2 pilot × D-, T-) ghi vào {DIR}/")


def manifest():
    """Các dòng manifest đã commit (kiểm trước bằng `check`)."""
    with open(os.path.join(ROOT, DIR, "manifest.csv")) as f:
        return list(csv.DictReader(f))


def check():
    files, man = build()
    d = os.path.join(ROOT, DIR)
    have = sorted(os.path.relpath(os.path.join(dp, f), ROOT) for dp, _, fs in os.walk(d) for f in fs) if os.path.isdir(d) else []
    if have != sorted(files):
        raise DataError(f"{DIR}/: tập tệp khác bộ chuẩn; sinh lại bằng scripts/stage7_data.py generate")
    bad = [p for p in have if open(os.path.join(ROOT, p), "rb").read() != files[p]]
    if bad:
        raise DataError(f"{DIR}/: {len(bad)} tệp khác bộ chuẩn: {bad[:3]}")
    # Kiểm phép biến đổi từng trường, độc lập với hàm sinh.
    for m in man:
        if m["fleet"] == "REF":
            continue
        a = json.load(open(os.path.join(ROOT, m["base_path"])))
        b = json.load(open(os.path.join(ROOT, m["path"])))
        if stage5.sha(os.path.join(ROOT, m["base_path"])) != m["base_sha256"]:
            raise DataError(f"{m['base_path']}: SHA khác manifest")
        der = b.pop("derived_from")
        if der["sha256"] != m["base_sha256"] or der["instance_id"] != a["instance_id"]:
            raise DataError(f"{m['path']}: derived_from sai")
        if (b["fleets"]["truck"]["count"], b["fleets"]["drone"]["count"]) != FLEETS[m["fleet"]]:
            raise DataError(f"{m['path']}: đội xe sai")
        for k in ("truck", "drone"):
            a["fleets"][k].pop("count")
            b["fleets"][k].pop("count")
        if b.pop("instance_id") != a.pop("instance_id").replace("_t2_d2_", TOKEN[m["fleet"]]):
            raise DataError(f"{m['path']}: instance_id sai")
        if a != b:
            raise DataError(f"{m['path']}: có trường khác ngoài đội xe và instance_id")
    return len(man)


def main(argv):
    try:
        if argv == ["generate"]:
            generate()
        elif argv == ["check"]:
            n = check()
            print(f"Dữ liệu Stage 7 đạt: {n} dòng manifest (REF trỏ tệp gốc), biến thể trùng bộ chuẩn, chỉ đổi đội xe và instance_id")
        else:
            print(__doc__)
            return 2
    except DataError as ex:
        print(f"LỖI: {ex}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
