#!/usr/bin/env python3
"""Kiểm thử RC9.0: kịch bản (calibration, đúng cấu hình DAOB_FF của Stage 5, audit=1), quy tắc quyết định chốt trước (ba vùng,
REVIEW, kết hợp hai ngân sách), trọng số bằng nhau theo instance, chặn kết quả khảo sát không hợp lệ, và bảng trên dữ liệu giả."""
import contextlib
import csv
import io
import os
import random
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rc9_audit  # noqa: E402
import rc9_audit_report as R  # noqa: E402
import run_scenario as rs  # noqa: E402
import stage5  # noqa: E402


class Scenarios(unittest.TestCase):
    def test_committed_scenarios_match_canonical(self):
        self.assertEqual(rc9_audit.check_scenarios(), 52)

    def test_calibration_only_and_run_counts(self):
        insts = rc9_audit.check_data()
        self.assertEqual(len(insts), 12)
        self.assertTrue(all("/calibration/" in i["path"] for i in insts))
        for b in rc9_audit.BUDGETS:
            tmp = tempfile.mkdtemp()
            try:
                p = os.path.join(tmp, "s.toml")
                with open(p, "wb") as fh:
                    fh.write(rc9_audit.canonical()[f"rc9_audit_{b}.toml"])
                sc = rs.load_scenario(p)
                self.assertEqual(len(rs.job_grid(sc)), 36)
                self.assertEqual(sc["time_limit"], stage5.TAU[b])
                self.assertEqual(sc["seeds"], [1, 2, 3])
            finally:
                shutil.rmtree(tmp)

    def test_config_is_frozen_daob_ff_plus_audit(self):
        for b in rc9_audit.BUDGETS:
            s5 = {c["label"]: c for c in stage5.configs(b)}[f"DAOB_FF_{b}"]
            c = rc9_audit.config(b)
            self.assertEqual({k: v for k, v in c.items() if k not in ("label", "audit")}, {k: v for k, v in s5.items() if k != "label"})
            self.assertEqual(c["audit"], 1)

    def test_mutation_detected(self):
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "s.toml")
            txt = rc9_audit.canonical()["rc9_audit_std_part3.toml"].decode()
            for a, b in (("audit = 1", "audit = 0"), ("time_limit = 1.0", "time_limit = 2.0"), ("alns_eta = 0.8", "alns_eta = 0.2")):
                with open(p, "w") as fh:
                    fh.write(txt.replace(a, b))
                self.assertTrue(rc9_audit.scenario_errors(rs.load_scenario(p)), a)
            with open(p, "w") as fh:
                fh.write(txt)
            self.assertEqual(rc9_audit.scenario_errors(rs.load_scenario(p)), [])
        finally:
            shutil.rmtree(tmp)

    def test_parts(self):
        p = rc9_audit.parts()
        self.assertEqual(len(p), 24)
        self.assertEqual((p[0], p[-1]), ("short:1", "std:12"))


def fake_rows(budget, gains, rnd=None, invalid=0):
    """36 dòng giả: `gains[k]` là G_CRA tương đối của instance k (giống nhau qua 3 seed)."""
    rnd = rnd or random.Random(1)
    rows = []
    for k, g in enumerate(gains):
        for s in (1, 2, 3):
            prof = 500000.0 * (1 + 0.1 * rnd.random())
            r = {"instance": f"dataset/solomon_v3/calibration/I{k:02d}_s1_x.json", "seed": str(s), "profit": str(prof),
                 "audit_g_cra": str(g * prof), "audit_invalid": str(invalid if k == 0 and s == 1 else 0), "audit_pred_mismatch": "0"}
            for key in ("audit_g_direct", "audit_g_ordinary", "audit_g_cra_direct", "audit_g_cra_follow", "audit_g_fi"):
                r[key] = str(0.5 * g * prof)
            for ms in R.ANYTIME:
                r[f"audit_g_fi_{ms}ms"] = str(0.25 * g * prof)
            for key in ("audit_rejected", "audit_direct_inserted", "audit_ordinary_inserted", "audit_cra_inserted", "audit_moves",
                        "audit_moves_syn_pos", "audit_moves_single_unprofitable", "audit_pairs", "audit_pairs_feasible", "audit_pairs_positive",
                        "audit_snapshots", "audit_seconds", "audit_s2_limit_hits", "audit_cra_limit_hits"):
                r[key] = "1"
            for c in R.CATS:
                r[f"audit_moves_{c}"], r[f"audit_gain_{c}"] = "1", "0"
            for t in R.TYPES:
                r[f"audit_moves_{t}"], r[f"audit_gain_{t}"], r[f"audit_pairs_pos_{t}"] = "1", "0", "1"
            rows.append(r)
    return rows


class Decision(unittest.TestCase):
    def v(self, gains):
        return R.verdict(R.budget_stats(fake_rows("std", gains), "std"))[0]

    def test_three_zones(self):
        self.assertEqual(self.v([0.004] * 12), "KHẢ QUAN")
        self.assertEqual(self.v([0.001] * 12), "KÉM")
        self.assertEqual(self.v([0.002] * 12), "KHẢ QUAN", "REVIEW: 12/12 dương, không instance nào > 50 %")
        self.assertEqual(self.v([0.004] * 5 + [0.0] * 7), "KÉM", "REVIEW (0,167 %): chỉ 5/12 instance dương")
        self.assertEqual(self.v([0.024] + [0.0] * 11), "KÉM", "REVIEW (0,2 %) nhưng 1 instance chiếm 100 %")

    def test_equal_instance_weights(self):
        S = R.budget_stats(fake_rows("std", [0.012] + [0.0] * 11), "std")
        self.assertAlmostEqual(S["cra_mean"], 0.001, places=9)

    def test_combination_matrix(self):
        self.assertEqual(R.combine("KHẢ QUAN", "KHẢ QUAN")[0], "GO")
        self.assertEqual(R.combine("KHẢ QUAN", "KÉM")[0], "GO")
        self.assertEqual(R.combine("KÉM", "KHẢ QUAN")[0], "REVIEW")
        self.assertEqual(R.combine("KÉM", "KÉM")[0], "NO-GO")

    def test_invalid_audit_blocks_the_decision(self):
        with self.assertRaises(R.ReportError):
            R.budget_stats(fake_rows("std", [0.004] * 12, invalid=1), "std")


class Report(unittest.TestCase):
    def test_report_on_fake_results(self):
        tmp = tempfile.mkdtemp()
        try:
            dirs = []
            for b, g in (("short", [0.0] * 12), ("std", [0.004] * 12)):
                d = os.path.join(tmp, b)
                os.makedirs(d)
                rows = fake_rows(b, g)
                with open(os.path.join(d, "results.csv"), "w", newline="") as fh:
                    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
                    w.writeheader()
                    w.writerows(rows)
                dirs.append(d)
            out = os.path.join(tmp, "bang.md")
            with contextlib.redirect_stdout(io.StringIO()):
                final = R.main(dirs[0], dirs[1], out, verify=False)
            self.assertEqual(final, "GO")
            txt = open(out).read()
            for h in ("Bảng 1", "Bảng 2", "Bảng 3 (short)", "Bảng 3 (std)", "Bảng 4", "Đường cong", "Quyết định", R.CAVEAT):
                self.assertIn(h, txt)
            with self.assertRaises(R.ReportError):
                bad = os.path.join(tmp, "bad")
                os.makedirs(bad)
                rows = fake_rows("std", [0.0] * 12)[:35]
                with open(os.path.join(bad, "results.csv"), "w", newline="") as fh:
                    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
                    w.writeheader()
                    w.writerows(rows)
                R.main(dirs[0], bad, verify=False)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main(verbosity=1)
