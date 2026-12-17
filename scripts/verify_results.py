#!/usr/bin/env python3
"""Nghiệm thu một thư mục kết quả so với kịch bản: đủ đúng từng lần chạy, mọi lần chạy `ok`, checker đạt, lời giải và báo cáo
checker còn nguyên (khớp SHA-256 đã ghi), cùng một mã nguồn (không `+dirty`) và đúng checker của kho mã hiện tại.

Dùng:  python3 scripts/verify_results.py <kịch_bản.toml> <thư_mục_kết_quả>
In "PASS: ..." và thoát 0 nếu đạt; ngược lại in từng lỗi và thoát 1.

rc8 (đặc tả RC8 v1.2.1): thêm các kiểm tra
- bất biến: `policy_violations`, `commitment_violations`, `br_completion_failed`, `br_invariant_failed`, `br_policy_violations` phải bằng 0; bộ đếm nhánh
  khớp nhau (`br_attempts = br_outcomes`);
- chạy theo khối (`schedule`): lịch khớp tệp đã commit; mọi lần chạy của một khối trên cùng runner/job;
- toàn vẹn (rc8, nghiệm thu v1.2.1): mỗi dòng CSV khớp dòng JSONL tương ứng; mọi số đo trong `summary` của lời giải (đã khoá
  SHA-256) có mặt trong CSV và bằng nhau; lợi nhuận, doanh thu, chi phí khớp giá trị checker tính lại; tham số (`cfg_*`, lệnh chạy,
  tham số in lại trong `summary`) khớp kịch bản; đủ bộ đếm bắt buộc (`REQUIRED`, và mọi trường `br_` với ALNS);
- overrun (fixed_time, Mục 12.5): o = thời gian lần họp − τ. Tỉ lệ epoch có o > 1 ms và P99(o) tính trên toàn bộ epoch của mỗi
  (cấu hình, phương pháp); max(o) theo từng lần chạy. Ngưỡng lấy từ bảng `[overrun]` của kịch bản (`rate_1ms_max`,
  `p99_frac_max`, `max_frac_max`, phân số của τ); chưa có bảng này thì chỉ in số đo. Vượt max(o) → liệt kê khối cần chạy lại
  (rerun_blocks.py, tối đa một lần); vượt ngưỡng tổng hợp hoặc khối đã chạy lại vẫn vi phạm → DỪNG NGHIỆM THU.

Stage 5 v1.1.2: số đọc nghiêm ngặt (thiếu/sai định dạng là lỗi, không coi là 0); `commitment_violations = 0`; từ chối bản ghi trùng
hoặc hỏng trong results.jsonl; mỗi dòng phải ghi đủ nguồn gốc (git, SHA bản dịch, SHA checker, SHA instance, kịch bản); kịch bản có
`stage5_mode` được đối chiếu với manifest 48 instance (scripts/stage5.py).
"""
import csv
import itertools
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402


def main(scenario, out_dir):
    sc = rs.load_scenario(scenario)
    grid = rs.job_grid(sc)
    expected = {rs.job_id(*g) for g in grid}
    errors = []
    if not os.path.exists(os.path.join(out_dir, "results.csv")):
        print(f"FAIL: thiếu {os.path.join(out_dir, 'results.csv')}")
        return 1
    rows = list(csv.DictReader(open(os.path.join(out_dir, "results.csv"))))
    ids = [f"{r['config']}__{os.path.splitext(os.path.basename(r['instance']))[0]}__{r['method']}__s{r['seed']}" for r in rows]
    if len(ids) != len(set(ids)):
        errors.append("có lần chạy bị ghi trùng")
    missing, extra = expected - set(ids), set(ids) - expected
    errors += [f"thiếu lần chạy {j}" for j in sorted(missing)[:20]]
    errors += [f"thừa lần chạy {j}" for j in sorted(extra)[:20]]
    checker_now = rs.sha256(rs.CHECKER)
    revs, checkers, bins = set(), set(), set()
    inst_sha = {i["path"]: i["sha256"] for i in sc["instances"]}
    for jid, r in zip(ids, rows):
        revs.add(r.get("git_rev"))
        checkers.add(r.get("checker_sha256"))
        bins.add(r.get("vrp_sha256"))
        if r["status"] != "ok" or r.get("check_errors") not in ("0", 0):
            errors.append(f"{jid}: status={r['status']} check_errors={r.get('check_errors')} {r.get('error', '')}")
            continue
        if inst_sha.get(r["instance"]) != r.get("instance_sha256"):
            errors.append(f"{jid}: checksum instance không khớp kịch bản")
        sol = os.path.join(out_dir, "solutions", jid + ".json")
        rep = os.path.join(out_dir, "checks", jid + ".json")
        try:
            if sc.get("keep_solutions", True) and rs.sha256(sol) != r.get("solution_sha256"):
                errors.append(f"{jid}: lời giải không khớp SHA-256 đã ghi")
            if rs.sha256(rep) != r.get("report_sha256"):
                errors.append(f"{jid}: báo cáo checker không khớp SHA-256 đã ghi")
            report = json.load(open(rep))
            if not (report.get("ok") is True and report.get("n_errors") == 0):
                errors.append(f"{jid}: báo cáo checker không đạt")
        except OSError as ex:
            errors.append(f"{jid}: thiếu tệp ({ex.filename})")
        except ValueError:
            errors.append(f"{jid}: báo cáo checker hỏng (không đọc được JSON)")
    if len(revs) != 1 or any((v or "").endswith("+dirty") for v in revs):
        errors.append(f"git revision không thống nhất hoặc có thay đổi chưa commit: {sorted(map(str, revs))}")
    if checkers != {checker_now}:
        errors.append(f"checker đã dùng {sorted(map(str, checkers))} khác checker của kho mã hiện tại {checker_now}")
    errors += integrity_checks(sc, out_dir, rows, ids, {rs.job_id(*g): g for g in grid})
    errors += rc8_checks(sc, out_dir, rows, ids)
    if sc.get("stage5_mode"):
        import stage5  # noqa: E402  (Stage 5 v1.1.2: kịch bản phải trùng bản chuẩn — tập instance, seed, mọi tham số đóng băng)
        errors += stage5.scenario_errors(sc)
        kept = os.path.join(out_dir, "scenario.toml")
        std = stage5.canonical(sc["stage5_mode"]).get(f"{sc['name']}.toml")
        if not os.path.exists(kept) or open(kept, "rb").read() != std:
            errors.append("scenario.toml lưu cùng kết quả không trùng kịch bản chuẩn")
    if sc.get("rc9_audit"):
        import rc9_audit  # noqa: E402  (RC9.0: kịch bản trùng bản chuẩn; mọi lời giải giả định hợp lệ)
        errors += rc9_audit.scenario_errors(sc)
        kept = os.path.join(out_dir, "scenario.toml")
        if not os.path.exists(kept) or open(kept, "rb").read() != rc9_audit.canonical().get(f"{sc['name']}.toml"):
            errors.append("scenario.toml lưu cùng kết quả không trùng kịch bản chuẩn")
        for jid, r in zip(ids, rows):
            if r.get("status") != "ok":
                continue
            for k in ("audit_snapshots", "audit_invalid", "audit_pred_mismatch", "audit_g_cra", "audit_seconds"):
                try:
                    float(r.get(k, ""))
                except (TypeError, ValueError):
                    errors.append(f"{jid}: {k} = {r.get(k)!r} thiếu hoặc sai định dạng")
            if r.get("audit_invalid") not in ("0", 0) or r.get("audit_pred_mismatch") not in ("0", 0):
                errors.append(f"{jid}: khảo sát có lời giải giả định không hợp lệ ({r.get('audit_invalid')}) hoặc lệch dự đoán ({r.get('audit_pred_mismatch')})")
            if str(r.get("audit_snapshots")) != str(r.get("epochs")):
                errors.append(f"{jid}: số trạng thái chụp {r.get('audit_snapshots')} khác số lần họp {r.get('epochs')}")
    if sc.get("stage7_mode"):
        import stage7  # noqa: E402  (Stage 7 S7-C: kịch bản trùng bản chuẩn, đã ghim bản dịch; đội xe đúng; phân rã đủ)
        errors += stage7.scenario_errors(sc)
        kept = os.path.join(out_dir, "scenario.toml")
        if not os.path.exists(kept) or open(kept, "rb").read() != stage7.canonical(sc["stage7_mode"]).get(f"{sc['name']}.toml"):
            errors.append("scenario.toml lưu cùng kết quả không trùng kịch bản chuẩn")
        errors += stage7.row_errors(sc, rows, ids)
    if sc.get("stage6_mode"):
        import stage6  # noqa: E402  (Stage 6 v1.0: kịch bản trùng bản chuẩn, đã ghim bản dịch; đủ bộ đếm cơ chế ở mọi dòng)
        errors += stage6.scenario_errors(sc)
        kept = os.path.join(out_dir, "scenario.toml")
        std = stage6.canonical(sc["stage6_mode"]).get(f"{sc['name']}.toml")
        if not os.path.exists(kept) or open(kept, "rb").read() != std:
            errors.append("scenario.toml lưu cùng kết quả không trùng kịch bản chuẩn")
        errors += stage6.row_errors(sc, rows, ids)
    errors += rerun_log_checks(out_dir)
    if errors:
        for e in errors[:100]:
            print("LỖI:", e)
        print(f"FAIL: {len(errors)} lỗi")
        return 1
    print(f"PASS: {len(expected)}/{len(expected)} lần chạy đúng kịch bản, checker đạt, lời giải và báo cáo khớp SHA-256; "
          f"git {next(iter(revs))}; {len(bins)} bản dịch vrp")
    return 0


# Bộ đếm bắt buộc trong mọi dòng (rc8); với `method = alns` còn bắt buộc mọi trường `br_` mà bản dịch rc8 in ra.
REQUIRED = ["profit", "value", "cost", "accepted", "rejected", "iterations", "search_iterations", "candidates", "accepted_candidates",
            "new_best_candidates", "policy_violations", "commitment_violations", "jcar", "jcar_success", "jcar_pool", "jcar_removed",
            "jcar_removed_commit", "jcar_removed_new", "alns_branch", "alns_h", "overrun_epochs_1ms", "search_seconds",
            "regular_search_iterations", "br_attempts", "br_outcomes", "br_completion_failed", "br_invariant_failed", "br_rate",
            "br_time_share"]
# Tham số kịch bản → khoá in lại trong `summary` của bản dịch (để đối chiếu với lời giải đã khoá SHA-256).
ECHO = {"gamma": "gamma", "n_jcar": "n_jcar", "n_anc": "n_anc", "max_iterations": "max_iterations", "time_limit": "time_limit",
        "jcar_mode": "jcar_mode", "par_exp": "par_exp", "alns_rho": "alns_rho", "alns_segment": "alns_segment", "alns_eta": "alns_eta",
        "alns_delta": "alns_delta", "alns_meta": "alns_meta", "alns_branch": "alns_branch", "alns_h": "alns_h", "sa": "sa",
        "alns_repair": "alns_repair", "audit": "audit"}
SUMMARY_SKIP = {"instance", "seed", "method", "status"}


def _same(a, b, tol=1e-9):
    """So một ô CSV (chuỗi) với giá trị gốc (JSON). Số so theo sai số tương đối `tol`; còn lại so chuỗi như csv.DictWriter ghi."""
    if isinstance(b, bool) or b is None or isinstance(b, (str, list, dict)):
        return a == ("" if b is None else str(b))
    try:
        x = float(a)
    except (TypeError, ValueError):
        return False
    return abs(x - float(b)) <= tol * max(1.0, abs(float(b)))


def _echo_value(k, v):
    if k == "alns_meta":
        return bool(int(v))
    if k == "sa":
        return bool(int(v))
    return v


def integrity_checks(sc, out_dir, rows, ids, grid_of):
    errors = []
    jsonl = os.path.join(out_dir, "results.jsonl")
    if not os.path.exists(jsonl):
        return ["thiếu results.jsonl"]
    raw = {}
    with open(jsonl) as f:
        for n, line in enumerate(f, 1):
            try:
                r = json.loads(line)
            except ValueError:
                errors.append(f"results.jsonl dòng {n}: không đọc được JSON")
                continue
            if not isinstance(r, dict) or not isinstance(r.get("_job"), str):
                errors.append(f"results.jsonl dòng {n}: bản ghi không hợp lệ (thiếu _job)")
                continue
            if r["_job"] in raw:
                errors.append(f"results.jsonl: lần chạy {r['_job']} bị ghi trùng (dòng {n})")
                continue
            raw[r["_job"]] = r
    if set(raw) != set(ids):
        errors.append(f"results.csv và results.jsonl không cùng tập lần chạy ({len(set(ids) ^ set(raw))} khác biệt)")
    for jid, r in zip(ids, rows):
        j = raw.get(jid)
        if j is None:
            continue
        for k, v in j.items():
            if k in ("_job", "_key"):
                continue
            if k not in r:
                errors.append(f"{jid}: cột {k} có trong JSONL nhưng thiếu trong CSV")
            elif not _same(r[k], v):
                errors.append(f"{jid}: {k} trong CSV ({r[k]}) khác JSONL ({v})")
        for k in r:
            if k not in j and r[k] not in ("", None):
                errors.append(f"{jid}: cột {k} có giá trị trong CSV nhưng không có trong JSONL")
        if r["status"] != "ok":
            continue
        # nguồn gốc (Stage 5 v1.1.2): mỗi dòng phải ghi đủ mã nguồn, bản dịch, checker, dữ liệu và đúng kịch bản
        for k in ("git_rev", "vrp_sha256", "checker_sha256", "instance_sha256", "scenario"):
            if r.get(k, "") in ("", None):
                errors.append(f"{jid}: thiếu trường nguồn gốc {k}")
        if r.get("scenario") not in (sc["name"], *(f"{sc['name']}_part{k}" for k in range(1, 1000))):
            errors.append(f"{jid}: scenario = {r.get('scenario')} không thuộc kịch bản {sc['name']}")
        # tham số so với kịch bản
        g = grid_of.get(jid)
        if g is not None:
            cfg, inst, method, seed = g
            want = [f"method={method}", f"seed={seed}"] + [f"{flag}={cfg[k]}" for k, flag in rs.PARAM_KEYS.items() if k in cfg]
            toks = str(j.get("command", "")).split()
            got = [t for t in toks if not t.startswith("out=") and t != "--run" and not t.endswith(".json")]
            if got != want:
                errors.append(f"{jid}: lệnh chạy {got} khác kịch bản {want}")
            for k in rs.PARAM_KEYS:
                if k in cfg and not _same(r.get(f"cfg_{k}", ""), cfg[k]):
                    errors.append(f"{jid}: cfg_{k} = {r.get(f'cfg_{k}')} khác kịch bản ({cfg[k]})")
        # summary trong lời giải (khoá SHA-256) so với CSV
        try:
            summ = _load(os.path.join(out_dir, "solutions", jid + ".json"))["summary"]
        except (OSError, ValueError, KeyError):
            if sc.get("keep_solutions", True):
                errors.append(f"{jid}: không đọc được summary của lời giải")
            summ = None
        if summ is not None:
            for k, v in summ.items():
                if k in SUMMARY_SKIP:
                    continue
                if k not in r:
                    errors.append(f"{jid}: thiếu cột {k} (có trong lời giải)")
                elif not _same(r[k], v):
                    errors.append(f"{jid}: {k} trong CSV ({r[k]}) khác lời giải ({v})")
            if g is not None:
                cfg = g[0]
                for k, ek in ECHO.items():
                    if k in cfg and ek in summ and not _echo_ok(summ[ek], _echo_value(k, cfg[k])):
                        errors.append(f"{jid}: tham số {ek} trong lời giải ({summ[ek]}) khác kịch bản ({cfg[k]})")
        # giá trị checker tính lại
        try:
            rec = _load(os.path.join(out_dir, "checks", jid + ".json"))["recomputed"]
            for k in ("profit", "value", "cost"):
                if k not in rec or not _same(r.get(k, ""), rec[k], tol=1e-6):
                    errors.append(f"{jid}: {k} trong CSV ({r.get(k)}) khác giá trị checker tính lại ({rec.get(k)})")
        except (OSError, ValueError, KeyError):
            errors.append(f"{jid}: không đọc được giá trị checker tính lại")
        # bộ đếm bắt buộc
        # bản dịch rc8 (summary có `alns_branch`): đủ REQUIRED và mọi `br_` (ALNS); kết quả cũ (rc7.1): đủ các số đo cơ bản
        rc8 = summ is None or "alns_branch" in summ
        need = (list(REQUIRED) if rc8 else REQUIRED[:10]) + ([k for k in (summ or {}) if k.startswith("br_")] if method_is_alns(r) else [])
        for k in need:
            if r.get(k, "") in ("", None):
                errors.append(f"{jid}: thiếu bộ đếm bắt buộc {k}")
    return errors


def rerun_log_checks(out_dir):
    """Nhật ký chạy lại: mỗi khối tối đa một lần, lý do hợp lệ, kết quả gốc của mọi lần chạy đã có trong khối được lưu (kèm lời giải và
    báo cáo checker). Khối gốc thiếu lần chạy (GitHub gián đoạn) chỉ chấp nhận với lý do ha_tang:."""
    log_path = os.path.join(out_dir, "rerun", "log.json")
    if not os.path.exists(log_path):
        return []
    errors, seen = [], set()
    try:
        log = json.load(open(log_path))
    except ValueError:
        return ["rerun/log.json hỏng"]
    for e in log:
        b = e.get("block")
        if b in seen:
            errors.append(f"nhật ký chạy lại: khối {b} xuất hiện hai lần")
        seen.add(b)
        if not str(e.get("reason", "")).startswith(("overrun:", "ha_tang:")):
            errors.append(f"nhật ký chạy lại: khối {b} có lý do không hợp lệ")
        od = os.path.join(out_dir, "rerun", "original", f"block_{b}")
        orig = os.path.join(od, "results.jsonl")
        if not os.path.isdir(od):
            errors.append(f"nhật ký chạy lại: thiếu thư mục kết quả gốc của khối {b}")
            continue
        try:
            lines = [json.loads(x) for x in open(orig) if x.strip()] if os.path.exists(orig) else []
            kept = {r["_job"] for r in lines}
            ok_jobs = {r["_job"] for r in lines if r.get("status") == "ok"}
        except (OSError, ValueError, KeyError):
            errors.append(f"nhật ký chạy lại: hỏng kết quả gốc của khối {b}")
            continue
        jobs = set(e.get("jobs", []))
        if kept - jobs:
            errors.append(f"nhật ký chạy lại: kết quả gốc của khối {b} chứa lần chạy ngoài khối")
        if jobs - kept and not str(e.get("reason", "")).startswith("ha_tang:"):
            # gián đoạn hạ tầng có thể làm khối gốc thiếu lần chạy (lưu được bao nhiêu thì lưu); overrun phải có đủ kết quả gốc
            errors.append(f"nhật ký chạy lại: khối {b} thiếu kết quả gốc của {sorted(jobs - kept)[:3]} (chỉ chấp nhận với lý do ha_tang:)")
        for jid in ok_jobs:
            for sub in ("solutions", "checks"):
                if not os.path.exists(os.path.join(od, sub, jid + ".json")):
                    errors.append(f"nhật ký chạy lại: khối {b}: thiếu {sub} gốc của {jid}")
    return errors


def _load(path):
    with open(path) as f:
        return json.load(f)


def _echo_ok(v, exp):
    if isinstance(exp, bool) or isinstance(v, bool):
        return v == exp
    try:
        return v is not None and abs(float(v) - float(exp)) <= 1e-9 * max(1.0, abs(float(exp)))
    except (TypeError, ValueError):
        return False


def method_is_alns(r):
    return r.get("method") == "alns"


def _num(r, k):
    """Đọc số NGHIÊM NGẶT (Stage 5 v1.1.2): ô thiếu, sai định dạng hoặc không hữu hạn KHÔNG được coi là 0 — trả None."""
    v = r.get(k, "")
    if v in ("", None):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def percentile(xs, q):
    """Phân vị kiểu "nearest rank": phần tử thứ ⌈q·n⌉ của dãy đã sắp xếp."""
    xs = sorted(xs)
    if not xs:
        return 0.0
    return xs[min(len(xs), max(1, math.ceil(q * len(xs)))) - 1]


def rc8_checks(sc, out_dir, rows, ids):
    errors = []
    for jid, r in zip(ids, rows):
        if r.get("status") != "ok":
            continue
        rc8row = r.get("alns_branch", "") not in ("", None)  # dòng do bản dịch rc8 sinh: mọi bất biến bắt buộc có mặt
        for k in ("policy_violations", "commitment_violations", "br_completion_failed", "br_invariant_failed", "br_policy_violations"):
            if r.get(k, "") in ("", None) and not rc8row:
                continue  # kết quả cũ (rc7.1) không có trường này
            v = _num(r, k)
            if v is None:
                errors.append(f"{jid}: {k} = {r.get(k)!r} thiếu hoặc sai định dạng (không coi là 0)")
            elif v != 0:
                errors.append(f"{jid}: {k} = {r.get(k)} (phải bằng 0; lỗi bất biến cần điều tra)")
        if rc8row or r.get("br_attempts", "") != "":
            a, o = _num(r, "br_attempts"), _num(r, "br_outcomes")
            if a is None or o is None:
                errors.append(f"{jid}: br_attempts/br_outcomes thiếu hoặc sai định dạng")
            elif a != o:
                errors.append(f"{jid}: br_attempts ≠ br_outcomes (kế toán nhánh sai)")
    # Stage 5: bản dịch và checker phải đúng bản đã đóng băng (ghim trong kịch bản)
    for key, col in (("expect_vrp_sha256", "vrp_sha256"), ("expect_checker_sha256", "checker_sha256")):
        if sc.get(key):
            bad = sorted({r.get(col, "") for r in rows if r.get(col, "") != sc[key]})
            if bad:
                errors.append(f"{col} khác bản đóng băng {sc[key][:12]}…: {[b[:12] for b in bad]}")
    # lịch khối
    if sc.get("schedule"):
        sched_path = os.path.join(rs.ROOT, sc["schedule"])
        kept = os.path.join(out_dir, "schedule.csv")
        if not os.path.exists(kept) or rs.sha256(kept) != rs.sha256(sched_path):
            errors.append("schedule.csv trong kết quả không khớp tệp lịch đã commit")
        else:
            block_of = {s["job_id"]: s["block"] for s in csv.DictReader(open(kept))}
            where = {}
            for jid, r in zip(ids, rows):
                b = block_of.get(jid)
                w = (r.get("runner", ""), r.get("gh_job", ""))
                if b is not None and where.setdefault(b, w) != w:
                    errors.append(f"khối {b}: các lần chạy không cùng runner/job ({where[b]} và {w})")
    # overrun
    if sc["budget_mode"] == "fixed_time" and sc.get("keep_solutions", True):
        thr = sc.get("overrun", {})
        per_run_max, agg = {}, {}
        for jid, r in zip(ids, rows):
            if r["status"] != "ok":
                continue
            tau = _num(r, "time_limit")
            if tau is None or tau <= 0:
                errors.append(f"{jid}: time_limit = {r.get('time_limit')!r} thiếu hoặc sai định dạng")
                continue
            try:
                eps = json.load(open(os.path.join(out_dir, "solutions", jid + ".json")))["epochs"]
            except (OSError, ValueError, KeyError):
                errors.append(f"{jid}: không đọc được epoch log để kiểm overrun")
                continue
            o = [max(0.0, e["seconds"] - tau) for e in eps]
            per_run_max[jid] = (max(o) if o else 0.0, tau)
            agg.setdefault((r["config"], r["method"], tau), []).extend(o)
        print("Overrun theo (cấu hình, phương pháp, τ): tỉ lệ epoch > 1 ms | P99 (ms) | max (ms) | số epoch")
        stop = False
        for (cfg, m, tau), o in sorted(agg.items()):
            rate = sum(x > 1e-3 for x in o) / max(1, len(o))
            p99 = percentile(o, 0.99)
            print(f"  {cfg}/{m} τ={tau}: {100 * rate:.2f}% | {1e3 * p99:.2f} | {1e3 * max(o or [0]):.2f} | {len(o)}")
            if sc.get("part_of"):
                continue  # ngưỡng tổng hợp chỉ áp dụng khi đã ghép đủ các phần (Mục 12.5)
            if "rate_1ms_max" in thr and rate > thr["rate_1ms_max"]:
                errors.append(f"DỪNG NGHIỆM THU: {cfg}/{m}: tỉ lệ epoch overrun > 1 ms = {100 * rate:.2f}% vượt {100 * thr['rate_1ms_max']:.2f}%")
                stop = True
            if "p99_frac_max" in thr and p99 > thr["p99_frac_max"] * tau:
                errors.append(f"DỪNG NGHIỆM THU: {cfg}/{m}: P99 overrun {1e3 * p99:.2f} ms vượt {thr['p99_frac_max']}·τ")
                stop = True
        if not thr:
            print("  (chưa có bảng [overrun] trong kịch bản: chỉ in số đo, chưa áp ngưỡng)")
        elif sc.get("part_of"):
            print(f"  (một phần của {sc['part_of']}: ngưỡng tổng hợp tỉ lệ > 1 ms và P99 áp dụng khi ghép đủ các phần; ở đây chỉ kiểm max)")
        if "max_frac_max" in thr:
            reruns = {}
            log = os.path.join(out_dir, "rerun", "log.json")
            if os.path.exists(log):
                for e in json.load(open(log)):
                    for j in e["jobs"]:
                        reruns[j] = reruns.get(j, 0) + 1
            blocks = set()
            block_of = {}
            if os.path.exists(os.path.join(out_dir, "schedule.csv")):
                block_of = {s["job_id"]: s["block"] for s in csv.DictReader(open(os.path.join(out_dir, "schedule.csv")))}
            for jid, (mx, tau) in per_run_max.items():
                if mx > thr["max_frac_max"] * tau:
                    if reruns.get(jid, 0) >= 1:
                        errors.append(f"DỪNG NGHIỆM THU: {jid} đã chạy lại một lần mà overrun max {1e3 * mx:.1f} ms vẫn vượt ngưỡng")
                    else:
                        blocks.add(block_of.get(jid, "?"))
                        errors.append(f"{jid}: overrun max {1e3 * mx:.1f} ms vượt {thr['max_frac_max']}·τ")
            if blocks:
                errors.append(f"khối cần chạy lại (tối đa một lần, ghi nguyên nhân): {sorted(blocks, key=str)} → scripts/rerun_blocks.py")
        if stop:
            errors.append("Vi phạm ngưỡng tổng hợp: dừng nghiệm thu để kiểm tra kỹ thuật, không chạy lại tuỳ ý.")
    return errors


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
