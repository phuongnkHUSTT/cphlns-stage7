#!/usr/bin/env python3
"""Kiểm thử Stage 5 v1.1.2: dữ liệu và manifest 48 instance, chế độ smoke/production, ghim bản dịch, bộ chạy không gọi Cargo khi
dùng bản dịch có sẵn, nghiệm thu nghiêm ngặt (đột biến), báo cáo từ chối dữ liệu không đủ hoặc không phải production.
Không cần tệp benchmark (CI chạy trước khi đưa tập benchmark vào repo)."""
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402
import stage5  # noqa: E402
import stage5_collect  # noqa: E402
import stage5_report  # noqa: E402
import rerun_blocks  # noqa: E402
import test_rc8  # noqa: E402
import verify_results  # noqa: E402

ROOT = rs.ROOT
SMOKE = os.path.join(ROOT, "scenarios", "stage5_smoke")


def write_manifest(tmp, rows):
    """Ghi manifest và SHA256SUMS giả (giữ nguyên mọi dòng khác của bộ gốc) để thử kiểm tra nội dung manifest."""
    m = os.path.join(tmp, "manifest.csv")
    with open(stage5.MANIFEST, newline="") as f:
        cols = next(csv.reader(f))
    with open(m, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    sums = os.path.join(tmp, "SHA256SUMS.txt")
    lines = [ln for ln in open(stage5.SUMS) if not ln.rstrip().endswith("./manifest.csv")]
    open(sums, "w").write("".join(lines) + f"{stage5.sha(m)}  ./manifest.csv\n")
    return m, sums


class Manifest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.rows = list(csv.DictReader(open(stage5.MANIFEST, newline="")))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def bad(self, rows, msg):
        m, s = write_manifest(self.tmp, rows)
        with self.assertRaises(stage5.DataError) as cm:
            stage5.manifest_rows(m, s, stage5.sha(m))
        self.assertIn(msg, str(cm.exception))

    def test_frozen_manifest_ok(self):
        rows = stage5.manifest_rows()
        self.assertEqual(len(rows), 48)
        self.assertEqual(sum(r["split"] == "benchmark" for r in rows), 30)

    def test_manifest_not_frozen_is_refused(self):
        m, s = write_manifest(self.tmp, self.rows)
        open(m, "a").write("\n")
        with self.assertRaises(stage5.DataError):
            stage5.manifest_rows(m, s)  # SHA ghim của bản gốc

    def test_single_calibration_instance(self):
        self.bad([r for r in self.rows if r["split"] == "calibration"][:1], "cần đúng 48")

    def test_thirty_duplicates(self):
        b = [r for r in self.rows if r["split"] == "benchmark"][0]
        self.bad([r for r in self.rows if r["split"] != "benchmark"] + [b] * 30, "trùng")

    def test_wrong_split(self):
        rows = [dict(r) for r in self.rows]
        next(r for r in rows if r["split"] == "benchmark")["split"] = "calibration"
        self.bad(rows, "")

    def test_family_overlap(self):
        rows = [dict(r) for r in self.rows]
        cal = next(r for r in rows if r["split"] == "calibration")
        ben = next(r for r in rows if r["split"] == "benchmark")
        ben["source"] = cal["source"]
        self.bad(rows, "source")


class Data(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = dict(stage5.SPLIT_DIR)
        stage5.SPLIT_DIR["benchmark"] = self.tmp  # đường dẫn tuyệt đối: os.path.join(ROOT, …) giữ nguyên

    def tearDown(self):
        stage5.SPLIT_DIR.update(self.old)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_smoke_uses_three_calibration_instances(self):
        insts = stage5.check_data("smoke")
        self.assertEqual(len(insts), 3)
        self.assertTrue(all(i["path"].startswith("dataset/solomon_v3/calibration/") for i in insts))

    def test_production_refuses_missing_or_partial_benchmark(self):
        shutil.rmtree(self.tmp)
        with self.assertRaises(stage5.DataError):
            stage5.check_data("production")
        os.makedirs(self.tmp)
        with self.assertRaises(stage5.DataError):
            stage5.check_data("production")

    def test_production_refuses_calibration_copy_and_wrong_bytes(self):
        cal = os.path.join(ROOT, "dataset/solomon_v3/calibration")
        f = sorted(x for x in os.listdir(cal) if x.endswith(".json"))[0]
        shutil.copy(os.path.join(cal, f), self.tmp)
        with self.assertRaises(stage5.DataError) as cm:
            stage5.check_data("production")
        self.assertIn("đúng 30", str(cm.exception))
        os.remove(os.path.join(self.tmp, f))
        for r in stage5.manifest_rows():
            if r["split"] == "benchmark":
                shutil.copy(os.path.join(cal, f), os.path.join(self.tmp, r["instance_id"] + ".json"))
        with self.assertRaises(stage5.DataError) as cm:
            stage5.check_data("production")
        self.assertIn("không trùng byte", str(cm.exception))

    def test_parts(self):
        self.assertEqual(stage5.parts("smoke", "std", "all"), ["1", "2", "3"])
        self.assertEqual(stage5.parts("smoke", "short", "2-3"), ["2", "3"])
        self.assertEqual(stage5.parts("smoke", "greedy", "all"), ["0"])
        for bad in ("0-2", "4", "x", ""):
            with self.assertRaises(stage5.DataError):
                stage5.parts("smoke", "std", bad)


class Scenarios(unittest.TestCase):
    def test_committed_smoke_scenarios(self):
        n = {}
        for e in stage5.EXPERIMENTS:
            sc = rs.load_scenario(os.path.join(SMOKE, f"stage5_smoke_{e}.toml"))
            self.assertEqual(stage5.scenario_errors(sc), [])
            n[e] = len(rs.job_grid(sc))
        self.assertEqual(n, stage5.MODES["smoke"]["runs"])
        self.assertEqual(sum(n.values()), 81)

    def test_tampered_scenario_is_caught(self):
        sc = rs.load_scenario(os.path.join(SMOKE, "stage5_smoke_std.toml"))
        pilot = sorted(f for f in os.listdir(os.path.join(ROOT, "dataset/pilot_v3")) if f.endswith(".json"))[0]
        p = f"dataset/pilot_v3/{pilot}"
        sc2 = dict(sc, instances=sc["instances"][:2] + [{"path": p, "sha256": rs.sha256(os.path.join(ROOT, p))}])
        self.assertTrue(stage5.scenario_errors(sc2))
        sc3 = dict(sc, configs=[dict(c, seeds=[1]) for c in sc["configs"]])
        self.assertTrue(stage5.scenario_errors(sc3))
        sc4 = dict(sc, expect_vrp_sha256="0" * 64)
        self.assertTrue(stage5.scenario_errors(sc4))
        sc5 = dict(sc, stage5_mode="production")
        self.assertTrue(stage5.scenario_errors(sc5))


class Pins(unittest.TestCase):
    """Sai SHA bản dịch → dừng trước khi chạy; khi dùng --vrp-bin không gọi Cargo."""

    def test_wrong_binary_stops_without_cargo(self):
        tmp = tempfile.mkdtemp()
        try:
            fake = os.path.join(tmp, "vrp")
            shutil.copy(shutil.which("true"), fake)
            self.assertEqual(stage5.check_pins(fake), ["vrp"])
            bindir = os.path.join(tmp, "bin")
            os.makedirs(bindir)
            marker = os.path.join(tmp, "cargo_called")
            open(os.path.join(bindir, "cargo"), "w").write(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
            os.chmod(os.path.join(bindir, "cargo"), 0o755)
            sc = os.path.join(SMOKE, "stage5_smoke_greedy.toml")  # kịch bản chuẩn (không sửa), chỉ bản dịch sai
            out = os.path.join(ROOT, "results", "stage5_smoke_greedy")
            existed = os.path.exists(out)
            env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
            p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "run_scenario.py"), sc, "--vrp-bin", fake, "--allow-dirty"],
                               capture_output=True, text=True, env=env)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("khác giá trị đóng băng", p.stdout + p.stderr)
            self.assertFalse(os.path.exists(marker), "không được gọi Cargo khi có --vrp-bin")
            self.assertEqual(os.path.exists(out), existed, "không được chạy lần nào")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class StrictVerifier(test_rc8.VerifierMutations):
    """Nghiệm thu v1.1.2: commitment_violations = 0; thiếu hoặc sai định dạng không coi là 0; bản ghi trùng/hỏng trong JSONL;
    thiếu nguồn gốc. (Kế thừa dữ liệu và các phép đột biến của test_rc8.)"""

    def all_errors(self, d):
        sc = rs.load_scenario(self.sc)
        rows = list(csv.DictReader(open(os.path.join(d, "results.csv"))))
        ids = [f"{r['config']}__{os.path.splitext(os.path.basename(r['instance']))[0]}__{r['method']}__s{r['seed']}" for r in rows]
        return self.errors_of(d) + verify_results.rc8_checks(sc, d, rows, ids)

    def copy(self):
        d = tempfile.mkdtemp(dir=self.tmp)
        shutil.rmtree(d)
        shutil.copytree(self.base, d)
        return d

    def edit_csv(self, d, fn):
        rows = list(csv.DictReader(open(os.path.join(d, "results.csv"))))
        cols = list(rows[0])
        fn(rows)
        with open(os.path.join(d, "results.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)

    def test_clean_strict(self):
        self.assertEqual(self.all_errors(self.base), [])

    def test_commitment_violation(self):
        d = self.copy()
        self.edit_csv(d, lambda rows: rows[0].update(commitment_violations="1"))
        self.assertTrue(any("commitment_violations = 1" in e for e in self.all_errors(d)))

    def test_missing_or_malformed_is_not_zero(self):
        for bad in ("", "abc", "nan"):
            d = self.copy()
            self.edit_csv(d, lambda rows: rows[0].update(policy_violations=bad, commitment_violations=bad))
            errs = self.all_errors(d)
            self.assertTrue(any("thiếu hoặc sai định dạng" in e for e in errs), (bad, errs))

    def test_duplicate_or_broken_jsonl(self):
        d = self.copy()
        p = os.path.join(d, "results.jsonl")
        lines = open(p).read().splitlines()
        open(p, "w").write("\n".join(lines + [lines[0]]) + "\n")
        self.assertTrue(any("ghi trùng" in e for e in self.errors_of(d)))
        open(p, "w").write("\n".join(lines + ["{hỏng"]) + "\n")
        self.assertTrue(any("không đọc được JSON" in e for e in self.errors_of(d)))

    def test_missing_provenance(self):
        d = self.copy()

        def j(path):
            rows = [json.loads(x) for x in open(path)]
            rows[0]["vrp_sha256"] = ""
            open(path, "w").write("".join(json.dumps(r) + "\n" for r in rows))
        self.edit_csv(d, lambda rows: rows[0].update(vrp_sha256=""))
        j(os.path.join(d, "results.jsonl"))
        self.assertTrue(any("nguồn gốc vrp_sha256" in e for e in self.errors_of(d)))


class Report(unittest.TestCase):
    def test_refuses_non_stage5_and_mixed_modes(self):
        tmp = tempfile.mkdtemp()
        try:
            dirs = []
            for e in stage5.EXPERIMENTS:
                d = os.path.join(tmp, e)
                os.makedirs(d)
                shutil.copy(os.path.join(SMOKE, f"stage5_smoke_{e}.toml"), os.path.join(d, "scenario.toml"))
                dirs.append(d)
            std, short, greedy = dirs[2], dirs[1], dirs[0]
            # thư mục không có dữ liệu → verify không PASS → từ chối
            with self.assertRaises(stage5_report.ReportError):
                stage5_report.main(std, short, greedy)
            # trộn chế độ
            t = open(os.path.join(greedy, "scenario.toml")).read().replace('stage5_mode = "smoke"', 'stage5_mode = "production"')
            open(os.path.join(greedy, "scenario.toml"), "w").write(t)
            with self.assertRaises(stage5_report.ReportError) as cm:
                stage5_report.main(std, short, greedy)
            self.assertIn("không cùng chế độ", str(cm.exception))
            # không phải kết quả Stage 5
            open(os.path.join(greedy, "scenario.toml"), "w").write('name = "x"\n')
            with self.assertRaises(stage5_report.ReportError):
                stage5_report.main(std, short, greedy)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_scipy_pin_matches_workflow(self):
        wf = open(os.path.join(ROOT, ".github", "workflows", "stage5.yml")).read()
        self.assertIn(f"scipy=={stage5_report.SCIPY_PIN}", wf)

    def test_baseline_must_be_positive(self):
        t = {"A": {"i": [{"profit": "5"}]}, "B": {"i": [{"profit": "0"}]}}
        with self.assertRaises(stage5_report.ReportError):
            stage5_report.compare(t, "A", "B", ["i"])


class FrozenScenario(unittest.TestCase):
    """Góp ý 1 của đồng nghiệp: mọi tham số đóng băng (τ, chính sách, H, ρ, bảng overrun, …) bị đổi đều phải bị từ chối."""

    def setUp(self):
        self.sc = rs.load_scenario(os.path.join(SMOKE, "stage5_smoke_std_part2.toml"))

    def mut(self, f):
        import copy
        s = copy.deepcopy(self.sc)
        f(s)
        return stage5.scenario_errors(s)

    def test_canonical_ok(self):
        self.assertEqual(stage5.scenario_errors(self.sc), [])
        self.assertEqual(stage5.check_scenarios("smoke"), 17)

    def test_five_mutations_rejected(self):
        idx = {c["label"]: c for c in self.sc["configs"]}
        cases = {
            "tau 1 → 2 s": lambda s: s.__setitem__("time_limit", 2.0),
            "policy FF → VF": lambda s: next(c for c in s["configs"] if c["label"] == "DAOB_FF_std").__setitem__("policy", 2),
            "H 100 → 27": lambda s: next(c for c in s["configs"] if c["label"] == "M4_H100_std").__setitem__("alns_h", 27),
            "rho 0.3 → 0.9": lambda s: next(c for c in s["configs"] if c["label"] == "DAOB_FF_std").__setitem__("alns_rho", 0.9),
            "xoá [overrun]": lambda s: s.pop("overrun"),
            "gamma": lambda s: s["params"].__setitem__("gamma", 0.3),
            "thêm cấu hình": lambda s: s["configs"].append(dict(idx["DAOB_FF_std"], label="X")),
        }
        for name, f in cases.items():
            self.assertTrue(self.mut(f), name)

    def test_edited_committed_file_is_caught_by_preflight(self):
        p = os.path.join(SMOKE, "stage5_smoke_short_part1.toml")
        orig = open(p, "rb").read()
        try:
            open(p, "wb").write(orig.replace(b"time_limit = 0.2", b"time_limit = 0.4"))
            with self.assertRaises(stage5.DataError):
                stage5.check_scenarios("smoke")
        finally:
            open(p, "wb").write(orig)
        stage5.check_scenarios("smoke")

    def test_runner_refuses_tampered_scenario(self):
        tmp = tempfile.mkdtemp()
        try:
            txt = open(os.path.join(SMOKE, "stage5_smoke_short_part1.toml")).read()
            sc = os.path.join(tmp, "s.toml")
            open(sc, "w").write(txt.replace("time_limit = 0.2", "time_limit = 0.4").replace('output_dir = "results/', f'output_dir = "{tmp}/'))
            fake = os.path.join(tmp, "vrp")
            shutil.copy(shutil.which("true"), fake)
            p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "run_scenario.py"), sc, "--vrp-bin", fake, "--allow-dirty"],
                               capture_output=True, text=True)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("kịch bản Stage 5 không hợp lệ", p.stdout + p.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class SameCommit(unittest.TestCase):
    """Góp ý 2: Standard, Short, Greedy phải cùng một commit; production phải là commit đang lập bảng."""

    def rows(self, a, b, c):
        return {"std": [{"git_rev": a}], "short": [{"git_rev": b}], "greedy": [{"git_rev": c}]}

    def test_rules(self):
        self.assertEqual(stage5_report.same_commit(self.rows("x", "x", "x"), "smoke"), "x")
        with self.assertRaises(stage5_report.ReportError):
            stage5_report.same_commit(self.rows("x", "y", "x"), "smoke")
        self.assertEqual(stage5_report.same_commit(self.rows("h", "h", "h"), "production", head="h"), "h")
        with self.assertRaises(stage5_report.ReportError):
            stage5_report.same_commit(self.rows("x", "x", "x"), "production", head="h")
        with self.assertRaises(stage5_report.ReportError):
            stage5_report.same_commit(self.rows("h", "h", "h"), "production", head="h+dirty")


class RerunChain(unittest.TestCase):
    """Góp ý 3: gom nhiều lần bấm, thay phần đã chạy lại: lịch sử hợp lệ, khối khác giữ nguyên, không chạy lại lần hai từ artifact gốc.
    Dùng rerun_blocks.py thật trên dữ liệu tổng hợp theo lịch khối của phần smoke short 1."""

    SC = os.path.join(SMOKE, "stage5_smoke_short_part1.toml")
    NAME = "stage5_smoke_short"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        sched = os.path.join(ROOT, "scenarios", "stage5_smoke", "stage5_smoke_short_part1_schedule.csv")
        self.jobs = [r["job_id"] for r in csv.DictReader(open(sched))]
        self.blocks = sorted({r["block"] for r in csv.DictReader(open(sched))})
        self.orig = self.make_part(os.path.join(self.tmp, "run1"), tag="goc")
        shutil.copy(sched, os.path.join(self.orig, "schedule.csv"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_part(self, run, tag):
        d = os.path.join(run, f"{self.NAME}_part1")
        for sub in ("solutions", "checks"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        with open(os.path.join(d, "results.jsonl"), "w") as f:
            for j in self.jobs:
                f.write(json.dumps({"_job": j, "status": "ok", "profit": 1.0, "tag": tag}) + "\n")
                for sub in ("solutions", "checks"):
                    open(os.path.join(d, sub, j + ".json"), "w").write(json.dumps({"job": j, "tag": tag}))
        return d

    def block_jobs(self, b):
        sched = os.path.join(self.orig, "schedule.csv")
        return [r["job_id"] for r in csv.DictReader(open(sched)) if r["block"] == b]

    def drop(self, d, jobs):
        """Mô phỏng GitHub gián đoạn: các lần chạy `jobs` không có kết quả (dòng JSONL, lời giải, báo cáo checker)."""
        p = os.path.join(d, "results.jsonl")
        keep = [x for x in open(p) if json.loads(x)["_job"] not in set(jobs)]
        open(p, "w").write("".join(keep))
        for j in jobs:
            for sub in ("solutions", "checks"):
                os.remove(os.path.join(d, sub, j + ".json"))

    def rerun(self, src, run, block, reason="ha_tang: runner mất kết nối giữa chừng", skip=(), extra=()):
        d = os.path.join(self.tmp, run, f"{self.NAME}_part1")
        shutil.copytree(src, d)
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            rerun_blocks.main(self.SC, d, reason, [block])
        ids = [j for e in json.load(open(os.path.join(d, "rerun", "log.json"))) if e["block"] == block for j in e["jobs"]]
        with open(os.path.join(d, "results.jsonl"), "a") as f:
            for j in [x for x in ids if x not in skip] + list(extra):
                f.write(json.dumps({"_job": j, "status": "ok", "profit": 2.0, "tag": run}) + "\n")
                for sub in ("solutions", "checks"):
                    open(os.path.join(d, sub, j + ".json"), "w").write(json.dumps({"job": j, "tag": run}))
        return d

    def collect(self, *runs):
        return stage5_collect.collect(self.NAME, 1, os.path.join(self.tmp, "out"), [os.path.join(self.tmp, r) for r in runs])

    def test_original_only(self):
        errs, log = self.collect("run1")
        self.assertEqual(errs, [])

    def test_valid_rerun_replaces_part(self):
        self.rerun(self.orig, "run2", self.blocks[0])
        errs, log = self.collect("run1", "run2")
        self.assertEqual(errs, [])
        self.assertTrue(log[f"{self.NAME}_part1"]["chain"][-1].startswith(os.path.join(self.tmp, "run2")))

    def test_chained_second_block_ok(self):
        r2 = self.rerun(self.orig, "run2", self.blocks[0])
        self.rerun(r2, "run3", self.blocks[1])
        self.assertEqual(self.collect("run1", "run2", "run3")[0], [])

    def test_missing_original(self):
        self.rerun(self.orig, "run2", self.blocks[0])
        self.assertTrue(any("thiếu artifact gốc" in e for e in self.collect("run2")[0]))

    def test_second_rerun_from_original_rejected(self):
        self.rerun(self.orig, "run2", self.blocks[0])
        self.rerun(self.orig, "run3", self.blocks[0])  # lần hai, lại từ artifact gốc
        self.assertTrue(self.collect("run1", "run2", "run3")[0])
        self.rerun(self.orig, "run4", self.blocks[1])  # khối khác nhưng vẫn từ artifact gốc
        self.assertTrue(self.collect("run1", "run2", "run4")[0])

    def test_same_block_twice_rejected(self):
        r2 = self.rerun(self.orig, "run2", self.blocks[0])
        with self.assertRaises(SystemExit):  # rerun_blocks.py tự từ chối
            self.rerun(r2, "run3", self.blocks[0])
        # nhật ký giả mạo có cùng khối hai lần cũng bị gom và nghiệm thu từ chối
        lp = os.path.join(r2, "rerun", "log.json")
        log = json.load(open(lp))
        r3 = os.path.join(self.tmp, "run3x", f"{self.NAME}_part1")
        shutil.copytree(r2, r3)
        json.dump(log + log, open(os.path.join(r3, "rerun", "log.json"), "w"))
        self.assertTrue(self.collect("run1", "run2", "run3x")[0])
        self.assertTrue(any("hai lần" in e for e in verify_results.rerun_log_checks(r3)))

    def test_untouched_block_changed_rejected(self):
        d = self.rerun(self.orig, "run2", self.blocks[0])
        lines = [json.loads(x) for x in open(os.path.join(d, "results.jsonl"))]
        rerun_ids = {j for e in json.load(open(os.path.join(d, "rerun", "log.json"))) for j in e["jobs"]}
        other = next(r for r in lines if r["_job"] not in rerun_ids)
        other["profit"] = 9.0
        open(os.path.join(d, "results.jsonl"), "w").write("".join(json.dumps(r) + "\n" for r in lines))
        self.assertTrue(any("không thuộc khối chạy lại" in e for e in self.collect("run1", "run2")[0]))

    def test_original_not_preserved_rejected(self):
        d = self.rerun(self.orig, "run2", self.blocks[0])
        od = os.path.join(d, "rerun", "original", f"block_{self.blocks[0]}")
        j = next(iter(os.listdir(os.path.join(od, "solutions"))))
        open(os.path.join(od, "solutions", j), "w").write("{}")
        self.assertTrue(any("lưu nguyên vẹn" in e for e in self.collect("run1", "run2")[0]))

    def test_bad_reason_rejected(self):
        d = self.rerun(self.orig, "run2", self.blocks[0])
        lp = os.path.join(d, "rerun", "log.json")
        log = json.load(open(lp))
        log[0]["reason"] = "loi_nhuan: muốn kết quả tốt hơn"
        json.dump(log, open(lp, "w"))
        self.assertTrue(any("lý do" in e for e in self.collect("run1", "run2")[0]))


class InterruptedOriginal(RerunChain):
    """GitHub gián đoạn làm khối gốc thiếu một hoặc nhiều lần chạy (kế thừa dữ liệu tổng hợp và cách chạy lại thật của RerunChain)."""

    def test_partial_block_rerun_ha_tang_ok(self):
        b = self.blocks[1]
        self.drop(self.orig, self.block_jobs(b)[-2:])  # gián đoạn giữa khối: mất 2 lần chạy cuối
        d = self.rerun(self.orig, "run2", b)
        self.assertEqual(self.collect("run1", "run2")[0], [])
        self.assertEqual(verify_results.rerun_log_checks(d), [])
        kept = os.path.join(d, "rerun", "original", f"block_{b}", "results.jsonl")
        self.assertEqual(len(open(kept).read().splitlines()), len(self.block_jobs(b)) - 2)  # lưu đúng các lần chạy đã có

    def test_whole_block_missing_rerun_ha_tang_ok(self):
        b = self.blocks[1]
        self.drop(self.orig, self.block_jobs(b))
        d = self.rerun(self.orig, "run2", b)
        self.assertEqual(self.collect("run1", "run2")[0], [])
        self.assertEqual(verify_results.rerun_log_checks(d), [])

    def test_missing_original_with_overrun_reason_rejected(self):
        b = self.blocks[1]
        self.drop(self.orig, self.block_jobs(b)[-1:])
        d = self.rerun(self.orig, "run2", b, reason="overrun: max vượt 25% ngân sách ở lần họp 12")
        self.assertTrue(any("overrun cần đủ" in e for e in self.collect("run1", "run2")[0]))
        self.assertTrue(any("chỉ chấp nhận với lý do ha_tang" in e for e in verify_results.rerun_log_checks(d)))

    def test_incomplete_part_without_rerun_rejected(self):
        self.drop(self.orig, self.block_jobs(self.blocks[1])[-1:])
        self.assertTrue(any("chưa đủ" in e for e in self.collect("run1")[0]))

    def test_silent_fill_outside_declared_blocks_rejected(self):
        b0, b1 = self.blocks[0], self.blocks[1]
        miss = self.block_jobs(b1)[-1:]
        self.drop(self.orig, miss)
        self.rerun(self.orig, "run2", b0, extra=miss)  # chạy lại khối 0, nhưng --resume bù âm thầm lần chạy thiếu ở khối 1
        self.assertTrue(any("ngoài các khối khai báo" in e for e in self.collect("run1", "run2")[0]))

    def test_rerun_still_incomplete_rejected(self):
        b = self.blocks[1]
        self.drop(self.orig, self.block_jobs(b)[-2:])
        self.rerun(self.orig, "run2", b, skip=self.block_jobs(b)[-1:])  # lần chạy lại cũng bị gián đoạn
        errs = self.collect("run1", "run2")[0]
        self.assertTrue(any("thiếu 1 lần chạy" in e for e in errs) and any("chưa đủ" in e for e in errs), errs)

    def test_interrupted_then_second_rerun_chain_ok(self):
        b0, b1 = self.blocks[0], self.blocks[1]
        self.drop(self.orig, self.block_jobs(b1)[-1:])
        r2 = self.rerun(self.orig, "run2", b0, reason="overrun: max vượt 25% ngân sách ở lần họp 7")
        self.assertTrue(any("chưa đủ" in e for e in self.collect("run1", "run2")[0]))  # khối 1 vẫn thiếu
        self.rerun(r2, "run3", b1)
        self.assertEqual(self.collect("run1", "run2", "run3")[0], [])

    def test_lost_job_rejected(self):
        d = self.rerun(self.orig, "run2", self.blocks[0])
        other = self.block_jobs(self.blocks[1])[0]
        self.drop(d, [other])
        self.assertTrue(any("mất 1 lần chạy" in e for e in self.collect("run1", "run2")[0]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
