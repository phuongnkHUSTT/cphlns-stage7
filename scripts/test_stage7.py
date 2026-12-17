#!/usr/bin/env python3
"""Kiểm thử Stage 7 v1.1 (S7-C): dữ liệu biến thể đội xe, kịch bản và khối, kiểm dòng kết quả, bảng báo cáo (dữ liệu giả)."""
import contextlib
import csv
import io
import json
import os
import random
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenario as rs  # noqa: E402
import stage5  # noqa: E402
import stage7  # noqa: E402
import stage7_data  # noqa: E402
import stage7_report  # noqa: E402


class Data(unittest.TestCase):
    def test_committed_data_matches_and_only_fleet_changes(self):
        self.assertEqual(stage7_data.check(), 96)

    def test_transform(self):
        man = stage7_data.manifest()
        self.assertEqual(sum(r["fleet"] == "REF" for r in man), 32)
        for r in man:
            if r["fleet"] == "REF":
                self.assertEqual(r["path"], r["base_path"], "REF là tệp gốc, không sao chép")
                continue
            d = json.load(open(os.path.join(rs.ROOT, r["path"])))
            want = stage7_data.FLEETS[r["fleet"]]
            self.assertEqual((d["fleets"]["truck"]["count"], d["fleets"]["drone"]["count"]), want)
            self.assertIn(stage7_data.TOKEN[r["fleet"]], d["instance_id"])
            self.assertEqual(d["derived_from"]["sha256"], r["base_sha256"])
            self.assertFalse(r["path"].startswith("dataset/benchmark") or r["path"].startswith("dataset/pilot_v3"), "không ghi đè dữ liệu gốc")

    def test_transform_rejects_non_reference_fleet(self):
        raw = open(os.path.join(rs.ROOT, stage7_data.manifest()[0]["base_path"]), "rb").read()
        d = json.loads(raw)
        d["fleets"]["drone"]["count"] = 1
        with self.assertRaises(stage7_data.DataError):
            stage7_data.transform(json.dumps(d).encode(), "D-", "x", "p", "s")


class Design(unittest.TestCase):
    def test_configs_are_stage5_daob_plus_audit(self):
        s5 = {c["label"]: c for c in stage5.configs("std")}
        C = stage7.configs()
        self.assertEqual([c["label"] for c in C], ["VF", "MF", "FF"])
        for c in C:
            self.assertEqual(c["audit"], 2)
            self.assertEqual({k: v for k, v in c.items() if k not in ("label", "audit")},
                             {k: v for k, v in s5[f"DAOB_{c['label']}_std"].items() if k != "label"})

    def test_run_counts_blocks_parts(self):
        for mode, (n_base, n_seed) in {"pilot": (2, 1), "production": (30, 10)}.items():
            files = stage7.canonical(mode)
            pre = stage7.MODES[mode]["prefix"]
            tmp = tempfile.mkdtemp()
            try:
                p = os.path.join(tmp, "s.toml")
                open(p, "wb").write(files[f"{pre}.toml"])
                sc = rs.load_scenario(p)
                self.assertEqual(len(rs.job_grid(sc)), 9 * n_base * n_seed)
                self.assertEqual(sc["time_limit"], 1.0)
            finally:
                shutil.rmtree(tmp)
            rows = list(csv.DictReader(files[f"{pre}_schedule.csv"].decode().splitlines()))
            blocks = {}
            for r in rows:
                blocks.setdefault(r["block"], []).append(r)
            self.assertEqual(len(blocks), n_base * n_seed, "khối = (instance gốc, seed)")
            for b in blocks.values():
                self.assertEqual(len(b), 9)
                self.assertEqual(len({r["seed"] for r in b}), 1)
                self.assertEqual(len({os.path.basename(r["instance"]).split("_")[0] for r in b}), 1)
                self.assertEqual(sorted(r["config"] for r in b), sorted(["VF", "MF", "FF"] * 3))
                self.assertEqual(len({r["instance"] for r in b}), 3)
            parts = [f for f in files if f.endswith(".toml") and "_part" in f]
            self.assertEqual(len(parts), n_base)
        self.assertEqual(stage7.parts("production", "all"), [str(k) for k in range(1, 31)])

    def test_old_scenarios_unaffected_by_block_with(self):
        # instance không khai block_with: khối = đường dẫn của chính nó (như trước)
        sc = {"budget_mode": "fixed_time", "time_limit": 1.0}
        self.assertEqual(rs.block_key(sc, {}, {"path": "a"}, 3), rs.block_key(sc, {}, {"path": "b", "block_with": "a"}, 3))
        self.assertEqual(rs.block_key(sc, {}, {"path": "a"}, 3)[0], "a")

    def test_committed_scenarios(self):
        for mode in stage7.MODES:
            self.assertGreater(stage7.check_scenarios(mode), 0)


def good_row(fleet="REF", cfg="FF", **kw):
    t, d = {"REF": (2, 2), "D-": (2, 1), "T-": (1, 2)}[fleet]
    r = {"status": "ok", "config": cfg, "trucks": t, "drones": d, "audit": 2, "audit_snapshots": 49, "epochs": 49, "audit_rejected": 30,
         "audit_rej_exec_fail": 0, "audit_rej_plan_profitable": 0, "audit_rej_plan_unprofitable": 12, "audit_rej_blocked_by_plan": 14,
         "audit_rej_blocked_by_exec": 4, "audit_rej_depot_infeasible": 0, "audit_rej_blocked_by_plan_depot_profitable": 5,
         "audit_rej_blocked_by_exec_depot_profitable": 1}
    r.update(kw)
    return {k: str(v) for k, v in r.items()}


class RowChecks(unittest.TestCase):
    sc = {"instances": [{"path": "p_ref", "fleet": "REF"}, {"path": "p_d", "fleet": "D-"}, {"path": "p_t", "fleet": "T-"}]}

    def errs(self, r, inst="p_ref"):
        r = dict(r, instance=inst)
        return stage7.row_errors(self.sc, [r], ["j"])

    def test_good(self):
        self.assertEqual(self.errs(good_row()), [])
        self.assertEqual(self.errs(good_row("D-"), "p_d"), [])
        self.assertEqual(self.errs(good_row("T-"), "p_t"), [])

    def test_fleet_mismatch(self):
        self.assertTrue(self.errs(good_row("REF"), "p_d"))
        self.assertTrue(self.errs(good_row("D-"), "p_t"))

    def test_decomposition(self):
        self.assertTrue(self.errs(good_row(audit=0)))
        self.assertTrue(self.errs(good_row(audit_rej_blocked_by_exec=5)))
        self.assertTrue(self.errs(good_row(audit_rej_exec_fail=2)))
        self.assertTrue(self.errs(good_row(audit_rejected="")))


def fake_results(tmp, mode="pilot", n_runs=None, rev="abc123", ff_bonus=0.01):
    M = stage7.MODES[mode]
    d = os.path.join(tmp, "res")
    os.makedirs(d)
    open(os.path.join(d, "scenario.toml"), "wb").write(stage7.canonical(mode)[f"{M['prefix']}.toml"])
    rnd = random.Random(7)
    rows = []
    for base, g in stage7.groups(mode):
        for i in g:
            scale = {"REF": 1.0, "D-": 0.9, "T-": 0.8}[i["fleet"]]
            for p in ("VF", "MF", "FF"):
                for s in M["seeds"]:
                    prof = 500000 * scale * (1 + {"VF": 0, "MF": ff_bonus / 2, "FF": ff_bonus}[p]) + rnd.gauss(0, 1500)
                    r = good_row(i["fleet"], p)
                    r.update({"instance": i["path"], "seed": str(s), "profit": str(prof), "value": str(prof + 160000), "cost": "160000",
                              "accepted": "80", "git_rev": rev, "epoch_sec_mean": "1.0", "overrun_max": "0.0001", "overrun_epochs_1ms": "0"})
                    rows.append(r)
    rows = rows[:n_runs] if n_runs else rows
    with open(os.path.join(d, "results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return d


class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_pilot_report(self):
        d = fake_results(self.tmp)
        out = os.path.join(self.tmp, "b.md")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(stage7_report.main(d, out, verify=False), 0)
        txt = open(out).read()
        self.assertIn(stage7_report.PILOT, txt)
        for h in ("Bảng E", "Bảng F", "Bảng G", "Bảng H", "Phụ lục E", "g_FF/VF(D-) − g_FF/VF(REF)", "MF không còn phép tái phân công"):
            self.assertIn(h, txt)

    def test_refuses_incomplete(self):
        with self.assertRaises(stage7_report.ReportError):
            stage7_report.main(fake_results(self.tmp, n_runs=17), verify=False)

    def test_production_report_on_fake_data(self):
        d = fake_results(self.tmp, mode="production")
        out = os.path.join(self.tmp, "b.md")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(stage7_report.main(d, out, verify=False, head="abc123"), 0)
        txt = open(out).read()
        self.assertIn("KẾT QUẢ CHÍNH THỨC", txt)
        self.assertIn("30/0/0", txt, "FF cộng 1 % ở mọi instance thì thắng 30/30")

    def test_gains_definition(self):
        C = {("REF", "FF"): {"a": [{"profit": "110"}]}, ("REF", "VF"): {"a": [{"profit": "100"}]}}
        self.assertAlmostEqual(stage7_report.gains(C, "REF", "VF", ["a"])[0], 0.10)


if __name__ == "__main__":
    unittest.main(verbosity=1)
