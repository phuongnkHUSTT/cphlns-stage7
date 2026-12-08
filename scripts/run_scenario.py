#!/usr/bin/env python3
"""A8: bộ chạy kịch bản thực nghiệm. Sinh viên chỉ chạy:

    python3 scripts/run_scenario.py scenarios/<tên>.toml

Bộ chạy:
  1. từ chối chạy nếu mã nguồn có thay đổi chưa commit, hoặc tệp instance sai checksum ghi trong kịch bản;
  2. biên dịch bản release (`cargo build --release --locked`);
  3. chạy mọi tổ hợp (cấu hình x instance x phương pháp x seed) bằng `vrp --run`, xuất lời giải từng lần chạy;
  4. chạy bộ kiểm tra độc lập `check_solution.py` trên từng lời giải;
  5. ghi `results.csv` (mọi lần chạy, kể cả lần lỗi, có cột `status`), `manifest.json` và log; không bỏ lần chạy nào.

Tuỳ chọn: `--resume` (bỏ qua lần chạy đã có kết quả trong thư mục đầu ra), `--jobs N` (ghi đè số tiến trình song song;
ở chế độ fixed_time luôn bị giới hạn bởi số lõi vật lý), `--allow-dirty` (chỉ để thử; mọi dòng CSV bị đánh dấu).

Định dạng kịch bản: xem `scenarios/README.md`.
"""
import argparse
import csv
import datetime
import hashlib
import itertools
import json
import os
import platform
import shutil
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "target", "release", "vrp")
CHECKER = os.path.join(ROOT, "scripts", "check_solution.py")

PARAM_KEYS = {"gamma": "gamma", "n_jcar": "njcar", "n_anc": "nanc", "k": "k", "delta": "delta", "epochs": "epochs"}
CSV_FIRST = ["scenario", "config", "instance", "method", "seed", "status", "check_errors", "error",
             "profit", "value", "cost", "accepted", "rejected"]


def die(msg):
    print(f"LỖI: {msg}", file=sys.stderr)
    sys.exit(2)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def physical_cores():
    try:
        out = subprocess.run(["lscpu", "-p=core,socket"], capture_output=True, text=True).stdout
        cores = {line for line in out.splitlines() if line and not line.startswith("#")}
        if cores:
            return len(cores)
    except OSError:
        pass
    return max(1, (os.cpu_count() or 2) // 2)


def cpu_model():
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def load_scenario(path):
    with open(path, "rb") as f:
        sc = tomllib.load(f)
    for key in ("name", "budget_mode", "methods", "seeds"):
        if key not in sc:
            die(f"kịch bản thiếu khoá `{key}`")
    if not sc.get("instances"):
        die("kịch bản chưa ghim instance nào (python3 scripts/pin_instances.py <thư mục> >> <kịch bản>)")
    if sc["budget_mode"] not in ("fixed_iteration", "fixed_time"):
        die("budget_mode phải là fixed_iteration hoặc fixed_time")
    if sc["budget_mode"] == "fixed_iteration" and "max_iterations" not in sc:
        die("fixed_iteration cần max_iterations (ngân sách số vòng lặp tối đa mỗi lần họp)")
    if sc["budget_mode"] == "fixed_time" and "time_limit" not in sc:
        die("fixed_time cần time_limit (giây mỗi lần họp)")
    for m in sc["methods"]:
        if m not in ("greedy", "std", "full"):
            die(f"phương pháp không hợp lệ: {m}")
    base = sc.get("params", {})
    configs = sc.get("configs") or [{"label": "base"}]
    for c in configs:
        if "label" not in c:
            die("mỗi [[configs]] cần `label`")
    sc["_configs"] = [{"label": c["label"], **base, **{k: v for k, v in c.items() if k != "label"}} for c in configs]
    for c in sc["_configs"]:
        for k, v in c.items():
            if k == "label":
                continue
            if k not in PARAM_KEYS:
                die(f"tham số không hợp lệ `{k}` (cho phép: {', '.join(PARAM_KEYS)})")
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                die(f"cấu hình {c['label']}: tham số `{k}` chưa được điền số ({v!r})")

    return sc


def check_preconditions(sc, args):
    st = git("status", "--porcelain", "--untracked-files=no")
    if st.returncode != 0:
        die("không đọc được trạng thái git; hãy chạy trong kho mã v1.1")
    dirty = bool(st.stdout.strip())
    if dirty and not args.allow_dirty:
        die("mã nguồn có thay đổi chưa commit:\n" + st.stdout + "Không được sửa mã. Hoàn tác thay đổi rồi chạy lại.")
    rev = git("rev-parse", "--short=12", "HEAD").stdout.strip() + ("+dirty" if dirty else "")
    for inst in sc["instances"]:
        p = os.path.join(ROOT, inst["path"])
        if not os.path.exists(p):
            die(f"không có tệp instance {inst['path']}")
        if "sha256" not in inst:
            die(f"instance {inst['path']} thiếu sha256 (dùng scripts/pin_instances.py)")
        actual = sha256(p)
        if actual != inst["sha256"]:
            die(f"tệp {inst['path']} sai checksum: {actual} khác {inst['sha256']}")
    build = subprocess.run(["cargo", "build", "--release", "--locked"], cwd=ROOT, capture_output=True, text=True)
    if build.returncode != 0:
        die("biên dịch thất bại:\n" + build.stderr[-3000:])
    return rev


def job_id(cfg, inst, method, seed):
    stem = os.path.splitext(os.path.basename(inst["path"]))[0]
    return f"{cfg['label']}__{stem}__{method}__s{seed}"


def run_job(sc, cfg, inst, method, seed, out_dir):
    jid = job_id(cfg, inst, method, seed)
    sol = os.path.join(out_dir, "solutions", jid + ".json")
    rep = os.path.join(out_dir, "checks", jid + ".json")
    cmd = [BIN, "--run", os.path.join(ROOT, inst["path"]), f"method={method}", f"seed={seed}", f"out={sol}"]
    if sc["budget_mode"] == "fixed_iteration":
        cmd.append(f"iters={sc['max_iterations']}")
    else:
        cmd.append(f"time={sc['time_limit']}")
    for k, flag in PARAM_KEYS.items():
        if k in cfg:
            cmd.append(f"{flag}={cfg[k]}")
    row = {"scenario": sc["name"], "config": cfg["label"], "instance": inst["path"], "method": method, "seed": seed,
           "instance_sha256": inst["sha256"], "command": " ".join(cmd[1:])}
    for k in PARAM_KEYS:
        if k in cfg:
            row[f"cfg_{k}"] = cfg[k]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=sc.get("job_timeout_s", 24 * 3600))
    except subprocess.TimeoutExpired:
        row.update(status="run_timeout", error="quá job_timeout_s")
        return jid, row
    if res.returncode != 0:
        row.update(status="run_error", error=(res.stderr or res.stdout).strip()[-500:])
        return jid, row
    try:
        summary = json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        row.update(status="run_error", error="không đọc được số đo: " + res.stdout[-300:])
        return jid, row
    row.update({k: v for k, v in summary.items() if k not in ("instance", "seed", "method", "status")})
    row["method_label"] = summary.get("method")
    if res.stderr.strip():
        row["solver_stderr"] = res.stderr.strip()[-500:]
    chk = subprocess.run([sys.executable, CHECKER, os.path.join(ROOT, inst["path"]), sol, "--json", rep], capture_output=True, text=True)
    try:
        report = json.load(open(rep))
    except (OSError, ValueError):
        row.update(status="check_error", error=(chk.stderr or chk.stdout).strip()[-500:])
        return jid, row
    row["check_errors"] = report.get("n_errors", len(report.get("errors", [])))
    if report.get("ok"):
        row["status"] = "ok"
    else:
        first = report.get("errors", [{}])[0]
        row.update(status="check_failed", error=f"{first.get('constraint')}: {first.get('detail')} @ {first.get('where')}")
    if row.get("commitment_violations") or row.get("continuation_repairs") or row.get("split_failures"):
        row["status"] = "invariant_broken" if row["status"] == "ok" else row["status"]
    if not sc.get("keep_solutions", True) and row["status"] == "ok":
        os.remove(sol)
    return jid, row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--jobs", type=int)
    ap.add_argument("--allow-dirty", action="store_true")
    args = ap.parse_args()

    sc = load_scenario(args.scenario)
    rev = check_preconditions(sc, args)
    out_dir = os.path.join(ROOT, sc.get("output_dir", os.path.join("results", sc["name"])))
    if os.path.exists(os.path.join(out_dir, "results.csv")) and not args.resume:
        die(f"{out_dir} đã có kết quả; dùng --resume để chạy tiếp hoặc đổi output_dir")
    for sub in ("solutions", "checks"):
        os.makedirs(os.path.join(out_dir, sub), exist_ok=True)
    shutil.copy(args.scenario, os.path.join(out_dir, "scenario.toml"))

    cores = physical_cores()
    jobs = args.jobs or sc.get("jobs", cores)
    if sc["budget_mode"] == "fixed_time" and jobs > cores:
        print(f"fixed_time: giảm số tiến trình song song từ {jobs} xuống {cores} (một lần chạy trên một lõi vật lý)")
        jobs = cores

    partial = os.path.join(out_dir, "results.jsonl")
    done = {}
    if args.resume and os.path.exists(partial):
        for line in open(partial):
            r = json.loads(line)
            done[r["_job"]] = r
    grid = list(itertools.product(sc["_configs"], sc["instances"], sc["methods"], sc["seeds"]))
    todo = [g for g in grid if job_id(*g) not in done]
    manifest = {
        "scenario": sc["name"], "git_rev": rev, "started": datetime.datetime.now().isoformat(timespec="seconds"),
        "cpu": cpu_model(), "physical_cores": cores, "jobs": jobs, "python": sys.version.split()[0],
        "rustc": subprocess.run(["rustc", "--version"], capture_output=True, text=True).stdout.strip(),
        "total_runs": len(grid), "resumed_runs": len(grid) - len(todo),
    }
    print(f"Kịch bản {sc['name']}: {len(grid)} lần chạy ({len(todo)} cần chạy), {jobs} tiến trình, mã {rev}")
    with open(partial, "a") as log, ThreadPoolExecutor(max_workers=jobs) as pool:
        futs = {pool.submit(run_job, sc, *g, out_dir): g for g in todo}
        for n, fut in enumerate(as_completed(futs), 1):
            jid, row = fut.result()
            row.update(_job=jid, git_rev=rev, cpu=manifest["cpu"], jobs=jobs)
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            done[jid] = row
            print(f"[{n}/{len(todo)}] {jid}: {row['status']}" + (f" ({row.get('error')})" if row["status"] != "ok" else ""), flush=True)

    rows = [done[job_id(*g)] for g in grid]
    keys = CSV_FIRST + sorted({k for r in rows for k in r} - set(CSV_FIRST) - {"_job"})
    with open(os.path.join(out_dir, "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    status = {}
    for r in rows:
        status[r["status"]] = status.get(r["status"], 0) + 1
    manifest.update(finished=datetime.datetime.now().isoformat(timespec="seconds"), status_counts=status,
                    rows_expected=len(grid), rows_written=len(rows))
    json.dump(manifest, open(os.path.join(out_dir, "manifest.json"), "w"), ensure_ascii=False, indent=1)
    print("\nTrạng thái:", ", ".join(f"{k}={v}" for k, v in sorted(status.items())))
    if len(rows) != len(grid):
        print("LỖI: số dòng kết quả khác số lần chạy dự kiến", file=sys.stderr)
        return 1
    if set(status) != {"ok"}:
        print("CÓ LẦN CHẠY LỖI: không dùng kết quả này để báo cáo. Gửi nguyên thư mục kết quả cho thầy.", file=sys.stderr)
        return 1
    print(f"Xong. Kết quả: {os.path.relpath(out_dir, ROOT)}/results.csv; sinh bảng: python3 scripts/make_report.py {os.path.relpath(out_dir, ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
