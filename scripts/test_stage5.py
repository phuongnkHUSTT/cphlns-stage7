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
import stage5_report  # noqa: E402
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
            sc = os.path.join(tmp, "s.toml")
            txt = open(os.path.join(SMOKE, "stage5_smoke_greedy.toml")).read()
            open(sc, "w").write(txt.replace('output_dir = "results/stage5_smoke_greedy"', f'output_dir = "{tmp}/res"'))
            env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
            p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "run_scenario.py"), sc, "--vrp-bin", fake, "--allow-dirty"],
                               capture_output=True, text=True, env=env)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("khác giá trị đóng băng", p.stdout + p.stderr)
            self.assertFalse(os.path.exists(marker), "không được gọi Cargo khi có --vrp-bin")
            self.assertFalse(os.path.exists(os.path.join(tmp, "res", "results.jsonl")), "không được chạy lần nào")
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
