#!/usr/bin/env python3
"""rc8: kiểm thử các script và giao diện dòng lệnh mới (T21, T22, T32 và lịch khối). Chạy: python3 scripts/test_rc8.py"""
import csv
import io
import os
import subprocess
import sys
import tempfile
import contextlib
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_schedule  # noqa: E402
import run_scenario as rs  # noqa: E402
import rc8_stage  # noqa: E402
import select_architecture  # noqa: E402
import select_h  # noqa: E402
import shutil  # noqa: E402
import json  # noqa: E402
import verify_results  # noqa: E402

ROOT = rs.ROOT
INST = [f"dataset/x/I{k:02d}.json" for k in range(12)]


def write_rows(d, rows):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["config", "instance", "method", "seed", "status", "check_errors", "profit"])
        w.writeheader()
        for r in rows:
            w.writerow(r)


def rows_for(label, method, seeds, profit_fn):
    return [{"config": label, "instance": i, "method": method, "seed": s, "status": "ok", "check_errors": 0, "profit": profit_fn(k, s)}
            for k, i in enumerate(INST) for s in seeds]


def quiet(fn, *a):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            code = fn(*a)
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


class Cli(unittest.TestCase):
    """T21: giá trị sai / xung đột của giao diện dòng lệnh bị từ chối, không lặng lẽ bỏ qua."""

    def run_bin(self, *args):
        inst = os.path.join(ROOT, "dataset", "pilot_v3", sorted(os.listdir(os.path.join(ROOT, "dataset", "pilot_v3")))[0])
        return subprocess.run([rs.BIN, "--run", inst, "iters=2", *args], capture_output=True, text=True)

    def test_rejects_bad_branch_and_h(self):
        self.assertNotEqual(self.run_bin("method=alns", "alns_branch=3").returncode, 0)
        self.assertNotEqual(self.run_bin("method=alns", "alns_branch=4", "alns_h=0").returncode, 0)
        self.assertNotEqual(self.run_bin("method=full", "alns_branch=4").returncode, 0)
        self.assertEqual(self.run_bin("method=alns", "alns_branch=4", "alns_h=5").returncode, 0)


class SelectH(unittest.TestCase):
    def base(self, h100_better):
        rows = []
        for h in (27, 100):
            for m in ("M5", "M2", "M4"):
                bump = 2.0 if (h == 100) == h100_better else 0.0
                rows += rows_for(f"{m}_H{h}_std", "alns", [1, 2, 3, 4, 5], lambda k, s, b=bump: 1000 + k + b)
        return rows

    def test_picks_lower_mean_rpd_and_keeps_27_on_tie(self):
        self.assertEqual(select_h.decide(self.base(True))[0], 100)
        self.assertEqual(select_h.decide(self.base(False))[0], 27)
        tie = []
        for h in (27, 100):
            for m in ("M5", "M2", "M4"):
                tie += rows_for(f"{m}_H{h}_std", "alns", [1, 2, 3, 4, 5], lambda k, s: 1000 + k)
        self.assertEqual(select_h.decide(tie)[0], 27)

    def test_non_positive_reference_is_not_decided(self):
        rows = self.base(True)
        for r in rows:
            if r["instance"] == INST[0]:
                r["profit"] = -5
        self.assertIsNone(select_h.decide(rows)[0])

    def test_missing_seed_is_rejected(self):
        rows = [r for r in self.base(True) if not (r["config"] == "M4_H27_std" and r["seed"] == 3 and r["instance"] == INST[1])]
        with self.assertRaises(SystemExit):
            select_h.decide(rows)


class SelectArchitecture(unittest.TestCase):
    def make(self, d, jcar_std_gain, jcar_short_gain, m2_gain=0.0, wins=12):
        st3, st4 = os.path.join(d, "s3"), os.path.join(d, "s4")
        r3, r4 = [], []
        for m in ("FULL", "DAOB", "M5", "M2", "M4"):
            lab = m if m in ("FULL", "DAOB") else f"{m}_H27"
            meth = "full" if m == "FULL" else "alns"

            def p(k, s, m=m):
                base = 1000.0 + 10 * k
                if m == "M4":
                    return base * (1 + (jcar_std_gain if k < wins else -jcar_std_gain))
                if m == "M2":
                    return base * (1 + m2_gain)
                return base
            r3 += rows_for(f"{lab}_std", meth, [1, 2, 3, 4, 5], p)
            r4 += rows_for(f"{lab}_std", meth, [6, 7, 8, 9, 10], p)
        for m in ("FULL", "DAOB", "M5", "M4"):
            lab = m if m in ("FULL", "DAOB") else f"{m}_H27"
            r4 += rows_for(f"{lab}_short", "full" if m == "FULL" else "alns", list(range(1, 11)),
                           lambda k, s, m=m: 1000.0 * (1 + (jcar_short_gain if m == "M4" else 0)))
        write_rows(st3, r3)
        write_rows(st4, r4)
        return st3, st4

    def test_rule(self):
        with tempfile.TemporaryDirectory() as d:
            st3, st4 = self.make(d, 0.01, 0.0)
            code, out = quiet(select_architecture.main, "27", st3, st4, None, False)
            self.assertEqual(code, 0)
            self.assertIn("ALNS-JCAR là phương pháp chính", out)
        with tempfile.TemporaryDirectory() as d:
            st3, st4 = self.make(d, 0.01, 0.0, m2_gain=0.02)  # M2 tốt hơn → điều kiện 3 trượt
            code, out = quiet(select_architecture.main, "27", st3, st4, None, False)
            self.assertIn("ALNS-DAOB là phương pháp chính", out)
        with tempfile.TemporaryDirectory() as d:
            st3, st4 = self.make(d, 0.01, 0.0, wins=7)  # chỉ thắng 7/12
            code, out = quiet(select_architecture.main, "27", st3, st4, None, False)
            self.assertIn("ALNS-DAOB là phương pháp chính", out)
        with tempfile.TemporaryDirectory() as d:
            st3, st4 = self.make(d, 0.01, -0.001)  # Short thấp hơn
            code, out = quiet(select_architecture.main, "27", st3, st4, None, False)
            self.assertIn("ALNS-DAOB là phương pháp chính", out)
        with tempfile.TemporaryDirectory() as d:
            st3, st4 = self.make(d, 0.01, 1e-12)  # trong dung sai: "không thấp hơn"
            code, out = quiet(select_architecture.main, "27", st3, st4, None, False)
            self.assertIn("ALNS-JCAR là phương pháp chính", out)

    def test_refuses_incomplete_or_invalid_data(self):
        with tempfile.TemporaryDirectory() as d:
            st3, st4 = self.make(d, 0.01, 0.0)
            rows = list(csv.DictReader(open(os.path.join(st4, "results.csv"))))
            write_rows(st4, rows[1:])  # thiếu một lần chạy
            code, out = quiet(select_architecture.main, "27", st3, st4, None, False)
            self.assertEqual(code, 1)
            self.assertIn("không đưa ra quyết định", out)


class Schedule(unittest.TestCase):
    def test_rotation_blocks_and_parts(self):
        with tempfile.TemporaryDirectory() as d:
            sc_path = os.path.join(d, "s.toml")
            insts = "".join(f'\n[[instances]]\npath = "{p}"\nsha256 = "x"\n' for p in INST[:3])
            open(sc_path, "w").write('name = "t"\nbudget_mode = "fixed_time"\ntime_limit = 0.1\nmethods = ["alns"]\nseeds = [1, 2]\n'
                                     '[[configs]]\nlabel = "A"\n[[configs]]\nlabel = "B"\n[[configs]]\nlabel = "C"\nmethods = ["full"]\n' + insts)
            sc = rs.load_scenario(sc_path)
            rows = make_schedule.schedule_rows(sc)
            self.assertEqual(len(rows), 3 * 2 * 3)
            self.assertEqual(rows, make_schedule.schedule_rows(sc), "tất định")
            by_block = {}
            for r in rows:
                by_block.setdefault(r["block"], []).append(r)
            self.assertEqual(len(by_block), 6)
            for b, rs_ in by_block.items():
                self.assertEqual(len({(r["instance"], r["seed"]) for r in rs_}), 1)
                i, s = INST.index(rs_[0]["instance"]), rs_[0]["seed"]
                self.assertEqual(rs_[0]["config"], ["A", "B", "C"][(i + s) % 3])
            self.assertEqual([r["order"] for r in rows], list(range(len(rows))))


class VerifierMutations(unittest.TestCase):
    """Nghiệm thu v1.2.1: verify_results.py phải phát hiện dữ liệu bị sửa (lợi nhuận, tham số, bộ đếm, CSV/JSONL lệch nhau)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        inst = sorted(os.listdir(os.path.join(ROOT, "dataset", "pilot_v3")))[0]
        path = f"dataset/pilot_v3/{inst}"
        cls.sc = os.path.join(cls.tmp, "mut.toml")
        open(cls.sc, "w").write(f'''name = "mut"
budget_mode = "fixed_iteration"
max_iterations = 15
methods = ["alns"]
seeds = [1]
keep_solutions = true
jobs = 1
output_dir = "{cls.tmp}/res"
[params]
gamma = 0.25
alns_rho = 0.2
[[configs]]
label = "M4"
alns_branch = 4
alns_h = 3
[[configs]]
label = "FULL"
methods = ["full"]
[[instances]]
path = "{path}"
sha256 = "{rs.sha256(os.path.join(ROOT, path))}"
''')
        subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "run_scenario.py"), cls.sc, "--allow-dirty"],
                       capture_output=True, text=True, check=True)
        cls.base = os.path.join(cls.tmp, "res")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def errors_of(self, d):
        sc = rs.load_scenario(self.sc)
        grid = rs.job_grid(sc)
        with open(os.path.join(d, "results.csv")) as f:
            rows = list(csv.DictReader(f))
        ids = [f"{r['config']}__{os.path.splitext(os.path.basename(r['instance']))[0]}__{r['method']}__s{r['seed']}" for r in rows]
        return verify_results.integrity_checks(sc, d, rows, ids, {rs.job_id(*g): g for g in grid})

    def mutate(self, csv_fn=None, jsonl_fn=None):
        d = tempfile.mkdtemp(dir=self.tmp)
        shutil.rmtree(d)
        shutil.copytree(self.base, d)
        if csv_fn:
            with open(os.path.join(d, "results.csv")) as f:
                rows = list(csv.DictReader(f))
            cols = list(rows[0])
            rows, cols = csv_fn(rows, cols)
            with open(os.path.join(d, "results.csv"), "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                for r in rows:
                    w.writerow(r)
        if jsonl_fn:
            lines = [json.loads(x) for x in open(os.path.join(d, "results.jsonl"))]
            lines = jsonl_fn(lines)
            with open(os.path.join(d, "results.jsonl"), "w") as f:
                for x in lines:
                    f.write(json.dumps(x) + "\n")
        return self.errors_of(d)

    def test_clean_results_pass(self):
        self.assertEqual(self.errors_of(self.base), [])

    def test_profit_changed_consistently_is_caught(self):
        def c(rows, cols):
            rows[0]["profit"] = str(float(rows[0]["profit"]) + 100000)
            return rows, cols

        def j(lines):
            for x in lines:
                if x["_job"].startswith(rows0()):
                    x["profit"] += 100000
            return lines
        rows0 = lambda: list(csv.DictReader(open(os.path.join(self.base, "results.csv"))))[0]["config"]
        errs = self.mutate(c, j)
        self.assertTrue(any("checker tính lại" in e for e in errs), errs)
        self.assertTrue(any("khác lời giải" in e for e in errs), errs)

    def test_parameter_changed_is_caught(self):
        def c(rows, cols):
            for r in rows:
                if r["config"] == "M4":
                    r["cfg_alns_rho"] = "0.3"
                    r["alns_rho"] = "0.3"
            return rows, cols

        def j(lines):
            for x in lines:
                if x["config"] == "M4":
                    x["cfg_alns_rho"] = 0.3
                    x["alns_rho"] = 0.3
                    x["command"] = x["command"].replace("arho=0.2", "arho=0.3")
            return lines
        errs = self.mutate(c, j)
        self.assertTrue(any("rho" in e for e in errs), errs)

    def test_counter_deleted_is_caught(self):
        def c(rows, cols):
            return rows, [k for k in cols if k != "br_attempts"]

        def j(lines):
            for x in lines:
                x.pop("br_attempts", None)
            return lines
        errs = self.mutate(c, j)
        self.assertTrue(any("br_attempts" in e for e in errs), errs)

    def test_csv_and_jsonl_disagree_is_caught(self):
        def c(rows, cols):
            rows[0]["iterations"] = str(int(rows[0]["iterations"]) + 1)
            return rows, cols
        errs = self.mutate(c, None)
        self.assertTrue(any("khác JSONL" in e for e in errs), errs)
        errs = self.mutate(None, lambda lines: lines[1:])
        self.assertTrue(any("không cùng tập" in e for e in errs), errs)


class FrozenBinaryPin(unittest.TestCase):
    """Stage 5: verify_results.py từ chối kết quả không chạy bằng bản dịch / checker đã đóng băng."""

    def test_pin(self):
        sc = {"budget_mode": "fixed_iteration", "keep_solutions": False, "expect_vrp_sha256": "a" * 64, "expect_checker_sha256": "b" * 64}
        ok = [{"vrp_sha256": "a" * 64, "checker_sha256": "b" * 64, "status": "ok"}]
        bad = [{"vrp_sha256": "c" * 64, "checker_sha256": "b" * 64, "status": "ok"}]
        self.assertEqual([e for e in verify_results.rc8_checks(sc, "/nonexistent", ok, ["j"]) if "đóng băng" in e], [])
        self.assertTrue(any("đóng băng" in e for e in verify_results.rc8_checks(sc, "/nonexistent", bad, ["j"])))


class SelectorsRequireVerifiedData(unittest.TestCase):
    """Nghiệm thu v1.2.1: bộ chọn từ chối dữ liệu chưa nghiệm thu hoặc thiếu instance/seed."""

    def test_unverified_or_partial_data_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            write_rows(d, rows_for("T1_std", "alns", [1], lambda k, s: 1000))
            code, out = quiet(rc8_stage.require_verified, os.path.join(ROOT, "scenarios", "calibration_alns.toml"), d)
            self.assertIsInstance(code, str)
            self.assertIn("KHÔNG CHỌN", code)
        rows = rows_for("A", "alns", [1, 2, 3, 4, 5], lambda k, s: 1)
        with self.assertRaises(SystemExit):
            rc8_stage.require_grid([r for r in rows if r["instance"] == INST[0]], ["A"])
        with self.assertRaises(SystemExit):
            rc8_stage.require_grid([r for r in rows if r["seed"] == 1], ["A"])
        rc8_stage.require_grid(rows, ["A"])
        one_seed = []
        for h in (27, 100):
            for m in ("M5", "M2", "M4"):
                one_seed += rows_for(f"{m}_H{h}_std", "alns", [1], lambda k, s: 1000 + k)
        with self.assertRaises(SystemExit):
            select_h.decide(one_seed)


if __name__ == "__main__":
    unittest.main(verbosity=1)
