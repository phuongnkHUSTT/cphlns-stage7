#!/usr/bin/env python3
"""A8: bộ chạy kịch bản thực nghiệm. Sinh viên chỉ chạy:

    python3 scripts/run_scenario.py scenarios/<tên>.toml

Bộ chạy:
  1. từ chối chạy nếu mã nguồn có thay đổi chưa commit, hoặc tệp instance sai checksum ghi trong kịch bản;
  2. biên dịch bản release (`cargo build --release --locked`);
  3. chạy mọi tổ hợp (cấu hình x instance x phương pháp x seed) bằng `vrp --run`, xuất lời giải từng lần chạy;
  4. chạy bộ kiểm tra độc lập `check_solution.py` trên từng lời giải;
  5. ghi `results.csv` (mọi lần chạy, kể cả lần lỗi, có cột `status`), `manifest.json` và log; không bỏ lần chạy nào.

Tuỳ chọn: `--resume` (chỉ bỏ qua lần chạy ok có lời giải và báo cáo checker nguyên vẹn), `--jobs N` (ghi đè số tiến trình song song;
ở chế độ fixed_time luôn bị giới hạn bởi số lõi vật lý), `--allow-dirty` (chỉ để thử; mọi dòng CSV bị đánh dấu),
`--vrp-bin <tệp>` (dùng bản dịch có sẵn, không gọi Cargo; SHA-256 ghim trong kịch bản được kiểm trước khi chạy).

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

PARAM_KEYS = {"gamma": "gamma", "n_jcar": "njcar", "n_anc": "nanc", "k": "k", "delta": "delta", "epochs": "epochs",
              "max_iterations": "iters", "time_limit": "time",
              # ablation và nhóm B (0/1, riêng jcar_topk là số ứng viên)
              "sa": "sa", "jcar": "jcar", "jcar_target": "jcar_target", "jcar_topk": "jcar_topk", "jcar_pairs": "jcar_pairs",
              # rc6: jcar_mode 1..4 (M1 mandatory-first, M2 không forward check, M3 không quay lui, M4 JCAR gốc);
              # policy 0/1/2 (fully-flexible, mode-fixed, vehicle-fixed); par_exp = số lần chèn thử của PAR-S-EXP mỗi lần gọi PAR
              "jcar_mode": "jcar_mode", "policy": "policy", "par_exp": "par_exp",
              # rc7: jcar_mode 5 = M5 Equal-priority; tham số ALNS-DAOB-inspired (method = "alns")
              "alns_rho": "arho", "alns_segment": "aseg", "alns_eta": "aeta", "alns_delta": "adelta",
              # rc7.1: bật/tắt meta-destroy của ALNS (0/1)
              "alns_meta": "ameta",
              # rc8: nhánh bổ sung của ALNS (0 Off, 5 M5, 2 M2, 4 M4) và ngưỡng H
              "alns_branch": "alns_branch", "alns_h": "alns_h",
              # Stage 6: cách tái thiết trong khung ALNS (0 V0 DAOB, 1 V1 tích hợp, 2 V2 cam kết trước, 3 V3 Greedy/Regret+PAR, 4 V4 R1/R2/R3+PAR)
              "alns_repair": "alns_repair",
              # RC9.0: khảo sát cơ hội tái phân công (chỉ đọc bản sao của BEST)
              "audit": "audit"}
POLICY_LABELS = {0: "fully_flexible", 1: "mode_fixed", 2: "vehicle_fixed"}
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
    budget_key = "max_iterations" if sc["budget_mode"] == "fixed_iteration" else "time_limit"
    other_key = "time_limit" if budget_key == "max_iterations" else "max_iterations"
    for m in sc["methods"]:
        if m not in ("greedy", "std", "full", "alns"):
            die(f"phương pháp không hợp lệ: {m}")
    base = sc.get("params", {})
    configs = sc.get("configs") or [{"label": "base"}]
    for c in configs:
        if "label" not in c:
            die("mỗi [[configs]] cần `label`")
    # rc7: một cấu hình có thể tự khai `methods` và `seeds` riêng (ghi đè cấp kịch bản), để một kịch bản ghép được các phương pháp
    # khác nhau (Greedy, Std, Full, M5, ALNS) chạy tuần tự trên cùng máy.
    special = ("label", "methods", "seeds")
    for c in configs:
        for m in c.get("methods", []):
            if m not in ("greedy", "std", "full", "alns"):
                die(f"cấu hình {c['label']}: phương pháp không hợp lệ {m}")
    sc["_configs"] = [{"label": c["label"], **base, **{k: v for k, v in c.items() if k not in special}} for c in configs]
    sc["_grid_spec"] = {c["label"]: (c.get("methods", sc["methods"]), c.get("seeds", sc["seeds"])) for c in configs}
    labels = [c["label"] for c in sc["_configs"]]
    if len(set(labels)) != len(labels):
        die("nhãn cấu hình bị trùng")
    for c in sc["_configs"]:
        # ngân sách: khoá cấp kịch bản, hoặc ghi đè theo từng cấu hình (khảo sát N)
        c.setdefault(budget_key, sc.get(budget_key))
        if c[budget_key] is None:
            die(f"{sc['budget_mode']} cần {budget_key} (ở cấp kịch bản hoặc trong từng [[configs]])")
        if c.get(other_key) is not None:
            die(f"cấu hình {c['label']}: {other_key} không dùng được ở chế độ {sc['budget_mode']}")
        c.pop(other_key, None)
    for c in sc["_configs"]:
        for k, v in c.items():
            if k == "label":
                continue
            if k not in PARAM_KEYS:
                die(f"tham số không hợp lệ `{k}` (cho phép: {', '.join(PARAM_KEYS)})")
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                die(f"cấu hình {c['label']}: tham số `{k}` chưa được điền số ({v!r})")

    return sc


def job_grid(sc):
    """Mọi lần chạy (cấu hình, instance, phương pháp, seed) của kịch bản, theo thứ tự cấu hình → instance → phương pháp → seed."""
    out = []
    for cfg in sc["_configs"]:
        methods, seeds = sc["_grid_spec"][cfg["label"]]
        out += list(itertools.product([cfg], sc["instances"], methods, seeds))
    return out


def block_key(sc, cfg, inst, seed):
    """rc8: khối = (instance, seed, ngân sách). Ngân sách lấy từ cấu hình, không có thì từ kịch bản.
    Stage 7: instance khai `block_with = "<path instance gốc>"` (biến thể đội xe của cùng instance gốc) thì vào chung khối với
    instance gốc, để mọi tổ hợp (đội xe, chính sách) của một (instance gốc, seed) chạy liền nhau trên cùng runner."""
    budget = cfg.get("time_limit", sc.get("time_limit")) if sc["budget_mode"] == "fixed_time" else cfg.get("max_iterations", sc.get("max_iterations"))
    return (inst.get("block_with", inst["path"]), int(seed), str(budget))


def load_schedule(sc, grid):
    """rc8: đọc lịch chạy theo khối (`schedule = "…csv"`, sinh bằng make_schedule.py và commit trước khi chạy). Lịch phải phủ đúng
    lưới chạy của kịch bản (không thiếu, không thừa, không trùng); trả danh sách job_id theo thứ tự chạy."""
    path = os.path.join(ROOT, sc["schedule"])
    if not os.path.exists(path):
        die(f"không có tệp lịch {sc['schedule']}; sinh bằng: python3 scripts/make_schedule.py <kịch_bản.toml>")
    order = [r["job_id"] for r in csv.DictReader(open(path))]
    ids = [job_id(*g) for g in grid]
    if len(order) != len(set(order)) or set(order) != set(ids):
        die(f"lịch {sc['schedule']} không khớp lưới chạy của kịch bản (thiếu/thừa/trùng); sinh lại bằng make_schedule.py")
    return order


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
    global BIN
    if getattr(args, "vrp_bin", None):
        # Stage 5 v1.1.2: dùng bản dịch có sẵn (từ job preflight); KHÔNG gọi Cargo.
        BIN = os.path.abspath(args.vrp_bin)
        if not (os.path.isfile(BIN) and os.access(BIN, os.X_OK)):
            die(f"--vrp-bin {args.vrp_bin}: không có tệp thực thi")
    else:
        build = subprocess.run(["cargo", "build", "--release", "--locked"], cwd=ROOT, capture_output=True, text=True)
        if build.returncode != 0:
            die("biên dịch thất bại:\n" + build.stderr[-3000:])
    if sc.get("stage5_mode"):
        import stage5  # Stage 5 v1.1.2: kịch bản phải trùng bộ chuẩn (tham số đóng băng) trước khi chạy
        errs = stage5.scenario_errors(sc)
        if errs:
            die("kịch bản Stage 5 không hợp lệ:\n  " + "\n  ".join(errs))
    if sc.get("rc9_audit"):
        import rc9_audit  # RC9.0: kịch bản phải trùng bộ chuẩn
        errs = rc9_audit.scenario_errors(sc)
        if errs:
            die("kịch bản RC9.0 không hợp lệ:\n  " + "\n  ".join(errs))
    if sc.get("stage7_mode"):
        import stage7  # Stage 7 S7-C: kịch bản phải trùng bộ chuẩn và đã ghim bản dịch
        errs = stage7.scenario_errors(sc)
        if errs:
            die("kịch bản Stage 7 không hợp lệ:\n  " + "\n  ".join(errs))
    if sc.get("stage6_mode"):
        import stage6  # Stage 6 v1.0: kịch bản phải trùng bộ chuẩn và đã ghim bản dịch Stage 6
        errs = stage6.scenario_errors(sc)
        if errs:
            die("kịch bản Stage 6 không hợp lệ:\n  " + "\n  ".join(errs))
    check_pins(sc)
    return rev


def check_pins(sc):
    """Stage 5 v1.1.2: kịch bản ghim SHA-256 của bản dịch và checker thì kiểm NGAY trước khi chạy; sai là dừng, không tự cập nhật."""
    for key, path in (("expect_vrp_sha256", BIN), ("expect_checker_sha256", CHECKER)):
        if sc.get(key) and sha256(path) != sc[key]:
            die(f"SHA-256 của {os.path.relpath(path, ROOT) if path.startswith(ROOT) else path} là {sha256(path)}, khác giá trị đóng băng "
                f"{sc[key]} ({key}). Dừng, không chạy; không được sửa giá trị đóng băng.")


def job_key(sc, cfg, inst, method, seed, rev, checker_hash, bin_hash):
    """Khoá tái sử dụng kết quả khi --resume: đổi bất kỳ thành phần nào (mã, bản dịch, bộ kiểm tra, dữ liệu, tham số, ngân sách,
    phương pháp, seed) thì lần chạy phải chạy lại."""
    blob = json.dumps({"rev": rev, "bin": bin_hash, "checker": checker_hash, "budget_mode": sc["budget_mode"],
                       "cfg": cfg, "inst": inst["sha256"], "method": method, "seed": seed}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def job_id(cfg, inst, method, seed):
    stem = os.path.splitext(os.path.basename(inst["path"]))[0]
    return f"{cfg['label']}__{stem}__{method}__s{seed}"


def reusable_result(row, keys, out_dir, keep_solutions=True):
    """Chỉ dùng lại kết quả thành công với hai artifact nguyên vẹn. Kịch bản `keep_solutions = false` xoá lời giải của lần
    chạy ok, nên khi đó chỉ đòi báo cáo checker nguyên vẹn (lời giải phải vắng mặt hoặc khớp mã băm đã ghi)."""
    jid = row.get("_job")
    if not isinstance(jid, str) or jid not in keys or keys[jid] != row.get("_key"):
        return False
    if row.get("status") != "ok" or row.get("check_errors") != 0:
        return False
    try:
        sol = os.path.join(out_dir, "solutions", jid + ".json")
        rep = os.path.join(out_dir, "checks", jid + ".json")
        if not row.get("solution_sha256") or sha256(rep) != row.get("report_sha256"):
            return False
        if (keep_solutions or os.path.exists(sol)) and sha256(sol) != row.get("solution_sha256"):
            return False
        with open(rep) as f:
            report = json.load(f)
        return (report.get("ok") is True and report.get("n_errors") == 0
                and report.get("errors") == [])
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def run_job(sc, cfg, inst, method, seed, out_dir):
    jid = job_id(cfg, inst, method, seed)
    sol = os.path.join(out_dir, "solutions", jid + ".json")
    rep = os.path.join(out_dir, "checks", jid + ".json")
    # Không cho lần chạy mới vô tình sử dụng artifact của lần chạy cũ.
    for path in (sol, rep):
        if os.path.exists(path):
            os.remove(path)
    cmd = [BIN, "--run", os.path.join(ROOT, inst["path"]), f"method={method}", f"seed={seed}", f"out={sol}"]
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
    chk_cmd = [sys.executable, CHECKER, os.path.join(ROOT, inst["path"]), sol, "--json", rep, "--legacy-h", str(cfg.get("epochs", 40))]
    if "delta" in cfg:
        chk_cmd += ["--delta", str(cfg["delta"])]
    # rc7: chính sách cam kết kỳ vọng lấy từ kịch bản (mặc định 0 = fully-flexible), checker không tin chính sách solver tự khai.
    chk_cmd += ["--expect-policy", POLICY_LABELS[int(cfg.get("policy", 0))]]
    chk = subprocess.run(chk_cmd, capture_output=True, text=True)
    try:
        report = json.load(open(rep))
    except (OSError, ValueError):
        row.update(status="check_error", error=(chk.stderr or chk.stdout).strip()[-500:])
        return jid, row
    row["check_errors"] = report.get("n_errors", len(report.get("errors", [])))
    if chk.returncode == 0 and report.get("ok") is True and row["check_errors"] == 0 and report.get("errors") == []:
        row["status"] = "ok"
    else:
        first = (report.get("errors") or [{}])[0]
        row.update(status="check_failed", error=f"{first.get('constraint')}: {first.get('detail')} @ {first.get('where')}")
    if row.get("commitment_violations") or row.get("continuation_repairs") or row.get("split_failures"):
        row["status"] = "invariant_broken" if row["status"] == "ok" else row["status"]
    if row["status"] == "ok":
        row["solution_sha256"] = sha256(sol)
        row["report_sha256"] = sha256(rep)
    if not sc.get("keep_solutions", True) and row["status"] == "ok":
        os.remove(sol)
    return jid, row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--jobs", type=int)
    ap.add_argument("--allow-dirty", action="store_true")
    ap.add_argument("--vrp-bin", help="dùng bản dịch có sẵn, không gọi Cargo (Stage 5: bản dịch của job preflight)")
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

    # rc8: chạy theo khối với lịch định trước: mọi phương pháp của một khối chạy nối tiếp trên cùng runner, một tiến trình.
    schedule = None
    if sc.get("schedule"):
        if jobs != 1:
            print(f"schedule: chạy theo khối nên dùng 1 tiến trình (thay vì {jobs})")
            jobs = 1
        shutil.copy(os.path.join(ROOT, sc["schedule"]), os.path.join(out_dir, "schedule.csv"))

    partial = os.path.join(out_dir, "results.jsonl")
    checker_hash, bin_hash = sha256(CHECKER), sha256(BIN)
    grid = job_grid(sc)
    if sc.get("schedule"):
        schedule = load_schedule(sc, grid)
    keys = {job_id(*g): job_key(sc, *g, rev, checker_hash, bin_hash) for g in grid}
    done, stale = {}, 0
    if args.resume and os.path.exists(partial):
        for line in open(partial):
            try:
                r = json.loads(line)
            except ValueError:
                stale += 1
                continue
            if not isinstance(r, dict):
                stale += 1
                continue
            if reusable_result(r, keys, out_dir, sc.get("keep_solutions", True)):
                done[r["_job"]] = r
            else:
                stale += 1
        if stale:
            print(f"--resume: bỏ {stale} kết quả cũ không hợp lệ, thiếu artifact hoặc không khớp cấu hình")
        # viết lại nhật ký chỉ với các dòng còn dùng được
        with open(partial, "w") as f:
            for r in done.values():
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    todo = [g for g in grid if job_id(*g) not in done]
    if schedule is not None:
        pos = {j: k for k, j in enumerate(schedule)}
        todo.sort(key=lambda g: pos[job_id(*g)])
    manifest = {
        "scenario": sc["name"], "git_rev": rev, "started": datetime.datetime.now().isoformat(timespec="seconds"),
        "cpu": cpu_model(), "physical_cores": cores, "jobs": jobs, "python": sys.version.split()[0],
        "rustc": subprocess.run(["rustc", "--version"], capture_output=True, text=True).stdout.strip(),
        "total_runs": len(grid), "resumed_runs": len(grid) - len(todo), "checker_sha256": checker_hash, "vrp_sha256": bin_hash,
        "schedule": sc.get("schedule"), "schedule_sha256": sha256(os.path.join(ROOT, sc["schedule"])) if sc.get("schedule") else None,
    }
    print(f"Kịch bản {sc['name']}: {len(grid)} lần chạy ({len(todo)} cần chạy), {jobs} tiến trình, mã {rev}")
    with open(partial, "a") as log, ThreadPoolExecutor(max_workers=jobs) as pool:
        futs = {pool.submit(run_job, sc, *g, out_dir): g for g in todo}
        for n, fut in enumerate(as_completed(futs), 1):
            jid, row = fut.result()
            row.update(_job=jid, _key=keys[jid], git_rev=rev, cpu=manifest["cpu"], jobs=jobs, checker_sha256=checker_hash, vrp_sha256=bin_hash,
                       runner=os.environ.get("RUNNER_NAME", ""), gh_job=os.environ.get("GITHUB_JOB", "") + ":" + os.environ.get("GITHUB_RUN_ID", ""),
                       finished_at=datetime.datetime.now().isoformat(timespec="seconds"))
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            done[jid] = row
            print(f"[{n}/{len(todo)}] {jid}: {row['status']}" + (f" ({row.get('error')})" if row["status"] != "ok" else ""), flush=True)

    rows = [done[job_id(*g)] for g in grid]
    cols = CSV_FIRST + sorted({k for r in rows for k in r} - set(CSV_FIRST) - {"_job", "_key"})
    with open(os.path.join(out_dir, "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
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
