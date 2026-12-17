#!/usr/bin/env python3
"""Kiểm thử Stage 6 v1.1 (S7-A): ba cấu hình đúng thiết kế (V0 = DAOB_FF_<ngân sách> của Stage 5, audit=2), kịch bản trùng bộ chuẩn và
từ chối khi chưa ghim bản dịch, lệnh ghim, kiểm dòng kết quả (bộ đếm cơ chế), bộ so sánh hồi quy, thống kê (Hodges–Lehmann, khoảng
tin cậy chính xác, TOST signed-rank, bốn trường hợp kết luận, Holm) và bảng báo cáo trên dữ liệu giả."""
import csv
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
import stage6  # noqa: E402
import stage6_regress  # noqa: E402
import stage6_report  # noqa: E402

ROOT = rs.ROOT


def stage5_std_configs():
    return {c["label"]: c for c in stage5.configs("std")}


class Design(unittest.TestCase):
    def test_three_configurations_in_order(self):
        for b in ("std", "short"):
            C = stage6.configs(b)
            self.assertEqual([c["label"] for c in C], ["V0_DAOB", "V1_INTEGRATED", "V2_COMMIT_FIRST"])
            self.assertEqual([c.get("alns_repair") for c in C], [0, 1, 2])
            self.assertTrue(all(c["policy"] == 0 and c["audit"] == 2 for c in C), "Fully-flexible, audit=2")

    def test_v0_is_the_stage5_algorithm(self):
        for b in ("std", "short"):
            s5 = {c["label"]: c for c in stage5.configs(b)}
            v0 = {k: v for k, v in stage6.configs(b)[0].items() if k not in ("label", "alns_repair", "audit")}
            self.assertEqual(v0, {k: v for k, v in s5[f"DAOB_FF_{b}"].items() if k != "label"})

    def test_frozen_parameters_unchanged(self):
        self.assertEqual(stage6.BASE, stage5.BASE)
        self.assertEqual(stage6.TAU, stage5.TAU["std"])
        self.assertEqual(stage6.ALNS, stage5.ALNS["std"])
        self.assertEqual(stage6.OVERRUN, stage5.OVERRUN)
        self.assertEqual(stage6.FROZEN_CHECKER, stage5.FROZEN_CHECKER)
        for c in stage6.CONFIGS[:5]:
            self.assertEqual({k: c[k] for k in stage6.ALNS}, stage6.ALNS)
            self.assertEqual(c["alns_branch"], 0)

    def test_run_counts_and_blocks(self):
        for mode, (n_inst, n_seed, tau) in {"pilot": (6, 2, 1.0), "short_pilot": (6, 2, 0.2), "production": (30, 10, 1.0), "short": (30, 10, 0.2)}.items():
            files = stage6.canonical(mode)
            sc_text = files[f"{stage6.MODES[mode]['prefix']}.toml"].decode()
            tmp = tempfile.mkdtemp()
            try:
                p = os.path.join(tmp, "s.toml")
                open(p, "w").write(sc_text)
                sc = rs.load_scenario(p)
                grid = rs.job_grid(sc)
                self.assertEqual(len(grid), 3 * n_inst * n_seed)
                self.assertEqual(sc["time_limit"], tau)
                self.assertEqual(sc["seeds"], stage6.MODES[mode]["seeds"])
            finally:
                shutil.rmtree(tmp)
            rows = list(csv.DictReader(files[f"{stage6.MODES[mode]['prefix']}_schedule.csv"].decode().splitlines()))
            blocks = {}
            for r in rows:
                blocks.setdefault(r["block"], []).append(r)
            self.assertEqual(len(blocks), n_inst * n_seed)
            for b in blocks.values():
                self.assertEqual(sorted(r["config"] for r in b), sorted(stage6.LABELS), "mỗi khối đủ ba cấu hình")
                self.assertEqual(len({(r["instance"], r["seed"]) for r in b}), 1)
            offs = {r["offset"] for r in rows}
            self.assertGreater(len(offs), 1, "thứ tự trong khối phải xoay vòng")
            parts = [f for f in files if f.endswith(".toml") and "_part" in f]
            self.assertEqual(len(parts), n_inst, "mỗi phần một instance")


class Scenarios(unittest.TestCase):
    def test_committed_scenarios_match_canonical(self):
        for mode in stage6.MODES:
            self.assertGreater(stage6.check_scenarios(mode), 0)

    def _sc(self, mode="pilot", name=None, edit=None):
        name = name or f"{stage6.MODES[mode]['prefix']}_part1"
        tmp = tempfile.mkdtemp()
        p = os.path.join(tmp, "s.toml")
        txt = stage6.canonical(mode)[f"{name}.toml"].decode()
        if edit:
            txt = edit(txt)
        with open(p, "w") as f:
            f.write(txt)
        sc = rs.load_scenario(p)
        shutil.rmtree(tmp)
        return sc

    def test_unpinned_scenarios_are_refused(self):
        if stage6.STAGE6_VRP:
            self.skipTest("đã ghim")
        errs = stage6.scenario_errors(self._sc())
        self.assertTrue(any("chưa ghim" in e for e in errs), errs)

    def test_mutations_are_detected(self):
        old = stage6.STAGE6_VRP
        try:
            fake = "a" * 64
            stage6.STAGE6_VRP = fake
            stage6.canonical.cache_clear()
            base = self._sc()
            self.assertEqual(stage6.scenario_errors(base), [])
            muts = {
                "time_limit": lambda t: t.replace("time_limit = 1.0", "time_limit = 2.0"),
                "alns_rho": lambda t: t.replace("alns_rho = 0.3", "alns_rho = 0.2", 1),
                "alns_repair": lambda t: t.replace("alns_repair = 2", "alns_repair = 1", 1),
                "policy": lambda t: t.replace("policy = 0", "policy = 1", 1),
                "seeds": lambda t: t.replace("seeds = [1, 2]", "seeds = [1, 3]"),
                "vrp pin": lambda t: t.replace(fake, "b" * 64),
                "checker pin": lambda t: t.replace(stage6.FROZEN_CHECKER, "c" * 64),
                "params": lambda t: t.replace("gamma = 0.25", "gamma = 0.3"),
            }
            for what, f in muts.items():
                with self.subTest(what):
                    txt = stage6.canonical("pilot")["stage6_pilot_part1.toml"].decode()
                    self.assertNotEqual(f(txt), txt, f"đột biến {what} không áp được")
                    self.assertTrue(stage6.scenario_errors(self._sc(edit=f)), f"không phát hiện đột biến {what}")
        finally:
            stage6.STAGE6_VRP = old
            stage6.canonical.cache_clear()

    def test_hand_edited_scenario_file_is_detected(self):
        tmp = tempfile.mkdtemp()
        old = stage6.ROOT
        try:
            d = os.path.join(tmp, "scenarios", "stage6_pilot")
            shutil.copytree(os.path.join(ROOT, "scenarios", "stage6_pilot"), d)
            p = os.path.join(d, "stage6_pilot_part3.toml")
            open(p, "a").write("# sửa tay\n")
            stage6.ROOT = tmp
            with self.assertRaises(stage6.DataError):
                stage6.check_scenarios("pilot")
        finally:
            stage6.ROOT = old
            shutil.rmtree(tmp)

    def test_pin_command(self):
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "stage6.py")
            shutil.copy(os.path.join(ROOT, "scripts", "stage6.py"), p)
            src = open(p).read()
            if "STAGE6_VRP = None\n" not in src:
                self.skipTest("đã ghim")
            old_gen, old_val = stage6.generate, stage6.STAGE6_VRP
            stage6.generate = lambda mode: None  # không ghi vào repo trong kiểm thử (Stage 6 và Stage 7)
            try:
                with self.assertRaises(stage6.DataError):
                    stage6.pin("XYZ", path=p, regen=lambda: None)
                stage6.pin("d" * 64, path=p, regen=lambda: None)
                self.assertIn(f'STAGE6_VRP = "{"d" * 64}"\n', open(p).read())
                self.assertEqual(sum(ln.startswith("STAGE6_VRP = ") for ln in open(p).read().splitlines()), 1)
                with self.assertRaises(stage6.DataError):
                    stage6.pin("e" * 64, path=p, regen=lambda: None)  # không ghim lại
            finally:
                stage6.generate, stage6.STAGE6_VRP = old_gen, old_val
                stage6.canonical.cache_clear()
        finally:
            shutil.rmtree(tmp)

    def test_parts(self):
        self.assertEqual(stage6.parts("production", "all"), [str(k) for k in range(1, 31)])
        self.assertEqual(stage6.parts("pilot", "2-3"), ["2", "3"])
        for bad in ("0", "31", "x", "1-40"):
            with self.assertRaises(stage6.DataError):
                stage6.parts("production", bad)


def rej_fields(**kw):
    """Phân rã hợp lệ: 30 đơn bị từ chối = 0 + 10 + 15 + 5 + 0; rejected = audit_rejected."""
    r = {"audit": 2, "audit_snapshots": 49, "epochs": 49, "rejected": 30, "audit_rejected": 30, "audit_rej_exec_fail": 0,
         "audit_rej_depot_infeasible_truck_ok": 0}
    for k, n, dp in (("plan_profitable", 0, 0), ("plan_unprofitable", 10, 0), ("blocked_by_plan", 15, 6), ("blocked_by_exec", 5, 1),
                     ("depot_infeasible", 0, 0)):
        r.update({f"audit_rej_{k}": n, f"audit_rej_{k}_depot_profitable": dp, f"audit_rej_{k}_value": 1000.0 * n,
                  f"audit_rej_{k}_depot_profit": 250.0 * dp})
    r.update(kw)
    return r


# Đột biến phân rã: mỗi dòng phải bị bộ nghiệm thu bắt (đặc tả Stage 7 v1.2, Mục S7-B2).
REJ_MUTANTS = [
    {"audit": 0}, {"audit_snapshots": 48}, {"audit_rej_exec_fail": 1},
    {"audit_rej_blocked_by_plan": 16},                                   # năm nhóm không cộng đủ
    {"rejected": 31},                                                    # audit_rejected ≠ rejected
    {"audit_rejected": 31, "audit_rej_blocked_by_plan": 16},             # cộng đủ nhưng khác rejected
    {"audit_rej_blocked_by_exec": -5, "audit_rej_plan_unprofitable": 20},  # âm
    {"audit_rej_blocked_by_exec": 4.5, "audit_rej_plan_unprofitable": 10.5},  # không nguyên
    {"audit_rej_blocked_by_exec_depot_profitable": 6},                   # bộ đếm phụ vượt nhóm
    {"audit_rej_blocked_by_plan_depot_profit": 0.0},                     # có đơn lãi mà tổng lãi = 0
    {"audit_rej_plan_unprofitable_depot_profit": 5.0},                   # tổng lãi > 0 mà không có đơn lãi
    {"audit_rej_depot_infeasible_truck_ok": 1},                          # vượt nhóm depot_infeasible
    {"audit_rej_depot_infeasible": 1, "audit_rej_plan_unprofitable": 9, "audit_rej_depot_infeasible_depot_profitable": 1,
     "audit_rej_depot_infeasible_depot_profit": 3.0},                    # không khả thi tại kho mà lại có lãi tại kho
    {"audit_rej_blocked_by_exec_value": "nan"}, {"audit_rej_blocked_by_exec": ""}, {"rejected": "inf"},
]


def good_row(cfg="V1_INTEGRATED", **kw):
    code = {c["label"]: c.get("alns_repair", 0) for c in stage6.CONFIGS}[cfg]
    r = {"status": "ok", "config": cfg, "alns_repair": code, "s6_reconstructions": 90, "s6_new_admitted": 40, "s6_new_before_com": 5,
         "s6_reconstruct_seconds": 0.1, "repair_attempts": 100, "repair_infeasible": 8, "repair_timeout": 1, "candidate_timeout": 1,
         "nb_removed": 500, "search_iterations": 100, "new_best_candidates": 3, "iterations": 100, **rej_fields()}
    if cfg == "V2_COMMIT_FIRST":
        r["s6_new_before_com"] = 0
    r.update(kw)
    return {k: str(v) for k, v in r.items()}


class RowChecks(unittest.TestCase):
    def errs(self, r):
        return stage6.row_errors({}, [r], ["j"])

    def test_good_rows_pass(self):
        for lab in stage6.LABELS:
            self.assertEqual(self.errs(good_row(lab)), [], lab)

    def test_rejection_decomposition_mutants_are_caught(self):
        self.assertEqual(stage6.rejection_errors("j", {k: str(v) for k, v in rej_fields().items()}), [])
        for m in REJ_MUTANTS:
            self.assertTrue(self.errs(good_row(**m)), f"đột biến không bị bắt: {m}")
            self.assertTrue(stage6.rejection_errors("j", {k: str(v) for k, v in rej_fields(**m).items()}), m)
        for k in stage6.REJ_INT + stage6.REJ_REAL:
            r = good_row()
            del r[k]
            self.assertTrue(self.errs(r), f"thiếu {k} không bị bắt")

    def test_missing_or_malformed_counter(self):
        for k in ("s6_reconstructions", "s6_new_admitted", "s6_new_before_com", "s6_reconstruct_seconds", "alns_repair"):
            self.assertTrue(self.errs(good_row(**{k: ""})), k)
            self.assertTrue(self.errs(good_row(**{k: "nan?"})), k)

    def test_wrong_variant_code(self):
        self.assertTrue(self.errs(good_row("V2_COMMIT_FIRST", alns_repair=1)))
        self.assertTrue(self.errs(good_row(cfg="V1_INTEGRATED") | {"config": "V9"}))

    def test_commit_first_variants_never_insert_new_before_commitments(self):
        self.assertTrue(self.errs(good_row("V2_COMMIT_FIRST", s6_new_before_com=1)))
        self.assertEqual(self.errs(good_row("V1_INTEGRATED", s6_new_before_com=7)), [])

    def test_reconstruction_accounting(self):
        self.assertTrue(self.errs(good_row(s6_reconstructions=91)))
        self.assertTrue(self.errs(good_row("V0_DAOB", s6_reconstructions=89)))


class RegressCompare(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def w(self, name, obj):
        p = os.path.join(self.tmp, name)
        json.dump(obj, open(p, "w"))
        return p

    def base(self):
        return {"plans": [{"t": 0, "trips": [[1, 2], [3]]}], "final": {"x": 1.5}, "epochs": [{"seconds": 0.5, "iterations": 10}],
                "summary": {"profit": 10.0, "wall_time": 3.0, "search_seconds": 1.0, "alns_repair_calls": [1, 2]}}

    def test_identical_up_to_timing_and_new_fields(self):
        a = self.base()
        b = self.base()
        b["epochs"][0]["seconds"] = 0.7
        b["summary"].update({"wall_time": 9.0, "search_seconds": 2.0, "alns_repair": 0, "alns_repair_label": "V0", "s6_new_admitted": 4})
        self.assertIsNone(stage6_regress.compare(self.w("a.json", a), self.w("b.json", b)))

    def test_any_solution_difference_is_reported(self):
        a = self.base()
        for mut in (lambda b: b["plans"][0]["trips"][0].reverse(), lambda b: b["final"].update(x=1.5000001),
                    lambda b: b["epochs"][0].update(iterations=11), lambda b: b["summary"].update(profit=10.000001)):
            b = self.base()
            mut(b)
            self.assertIsNotNone(stage6_regress.compare(self.w("a.json", a), self.w("b.json", b)))

    def test_new_build_may_not_drop_fields_and_frozen_may_not_have_s6(self):
        a, b = self.base(), self.base()
        del b["summary"]["alns_repair_calls"]
        self.assertIsNotNone(stage6_regress.compare(self.w("a.json", a), self.w("b.json", b)))
        a, b = self.base(), self.base()
        a["summary"]["s6_new_admitted"] = 1  # trường s6_ chỉ được bỏ qua ở bản Stage 6
        self.assertIsNotNone(stage6_regress.compare(self.w("a.json", a), self.w("b.json", b)))


class Statistics(unittest.TestCase):
    def test_signed_rank_distribution(self):
        cdf = stage6_report.signed_rank_cdf(5)
        self.assertAlmostEqual(cdf[0], 1 / 32)
        self.assertAlmostEqual(cdf[-1], 1.0)
        self.assertAlmostEqual(cdf[1], 2 / 32)
        # đối xứng: P(T ≤ t) = P(T ≥ m − t)
        m = 15
        self.assertAlmostEqual(cdf[3], 1 - cdf[m - 3 - 1])

    def test_hodges_lehmann(self):
        self.assertAlmostEqual(stage6_report.hodges_lehmann([1.0, 2.0, 3.0]), 2.0)
        self.assertAlmostEqual(stage6_report.hodges_lehmann([0.0, 0.0, 10.0]), 2.5)

    def test_ci_coverage_and_tost_agree(self):
        """Với dữ liệu liên tục (không hoà), TOST signed-rank mức 0,05 tương đương với KTC 90 % của HL nằm trọn trong biên."""
        rnd = random.Random(7)
        agree = 0
        for k in range(120):
            mu = rnd.choice([0.0, 0.001, 0.002, 0.0028, 0.004, -0.0025])
            d = [rnd.gauss(mu, rnd.choice([0.001, 0.003, 0.006])) for _ in range(30)]
            p_t, _, _ = stage6_report.tost(d)
            lo, hi = stage6_report.hl_ci(d)
            agree += (p_t < 0.05) == (-stage6_report.MARGIN < lo and hi < stage6_report.MARGIN)
        self.assertGreaterEqual(agree, 118, f"TOST và KTC 90 % lệch nhau ở {120 - agree}/120 trường hợp")

    def test_ci_contains_hl(self):
        rnd = random.Random(3)
        for _ in range(30):
            d = [rnd.gauss(0.01, 0.02) for _ in range(30)]
            lo, hi = stage6_report.hl_ci(d)
            self.assertLessEqual(lo, stage6_report.hodges_lehmann(d))
            self.assertLessEqual(stage6_report.hodges_lehmann(d), hi)

    def test_four_cases(self):
        c = stage6_report.classify
        self.assertIn("CHƯA chứng minh", c(0.01, 0.20))
        self.assertIn("không đáng kể", c(0.01, 0.01))
        self.assertIn("Tương đương", c(0.30, 0.01))
        self.assertIn("Chưa kết luận", c(0.30, 0.20))
        self.assertEqual(len(set(stage6_report.CASES.values())), 4)

    def test_tost_extremes(self):
        rnd = random.Random(1)
        tiny = [rnd.gauss(0, 0.0002) for _ in range(30)]
        self.assertLess(stage6_report.tost(tiny)[0], 0.05)
        big = [rnd.gauss(0.02, 0.002) for _ in range(30)]
        self.assertGreater(stage6_report.tost(big)[0], 0.5)
        self.assertLess(stage6_report.wilcoxon_p(big), 0.05)

    def test_holm(self):
        self.assertEqual(stage6_report.holm([0.01, 0.04, 0.03, 0.2]), [0.04, 0.09, 0.09, 0.2])


def fake_results(tmp, mode="pilot", n_runs=None, rev="abc123"):
    """Thư mục kết quả giả (đúng cấu trúc cột) để thử bảng báo cáo mà không chạy solver."""
    M = stage6.MODES[mode]
    d = os.path.join(tmp, "res")
    os.makedirs(d)
    open(os.path.join(d, "scenario.toml"), "wb").write(stage6.canonical(mode)[f"{M['prefix']}.toml"])
    insts = [i["path"] for i in stage6.check_data(mode)]
    rnd = random.Random(5)
    rows = []
    for k, lab in enumerate(stage6.LABELS):
        for i in insts:
            for s in M["seeds"]:
                prof = 500000 + 1000 * k * (-1) ** k + rnd.gauss(0, 2000)
                r = good_row(lab)
                r.update({"instance": i, "seed": str(s), "profit": str(prof), "value": str(prof + 160000), "cost": "160000", "accepted": "80",
                          "git_rev": rev, "epoch_sec_mean": "1.0", "overrun_max": "0.0001", "overrun_epochs_1ms": "0",
                          "runner": "r1", "cpu": "x", "s6_rule_calls": "[1, 2, 3]"})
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

    def test_pilot_report_is_labelled_and_complete(self):
        d = fake_results(self.tmp)
        out = os.path.join(self.tmp, "bang.md")
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(stage6_report.main(d, out, verify=False), 0)
        txt = open(out).read()
        self.assertIn(stage6_report.PILOT, txt)
        for h in ("Bảng A", "Bảng B", "Bảng B2", "blocked_by_exec", "Bảng C", "Bảng D", "Phụ lục A", "Phụ lục B", "Phụ lục C", "p_TOST",
                  "Hodges–Lehmann", "Kết luận"):
            self.assertIn(h, txt)
        self.assertEqual(sum(txt.count(v) for v in stage6_report.CASES.values()), 1, "đúng một trường hợp kết luận")

    def test_refuses_incomplete_or_wrong_data(self):
        with self.assertRaises(stage6_report.ReportError):
            stage6_report.main(fake_results(self.tmp, n_runs=35), verify=False)
        tmp2 = tempfile.mkdtemp()
        try:
            d = fake_results(tmp2)
            rows = list(csv.DictReader(open(os.path.join(d, "results.csv"))))
            rows[0]["git_rev"] = "other"
            with open(os.path.join(d, "results.csv"), "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
            with self.assertRaises(stage6_report.ReportError):
                stage6_report.main(d, verify=False)
        finally:
            shutil.rmtree(tmp2)

    def test_production_gates(self):
        rows = [{"git_rev": "aaa"}]
        with self.assertRaises(stage6_report.ReportError):
            stage6_report.same_commit(rows, "production", head="bbb")
        with self.assertRaises(stage6_report.ReportError):
            stage6_report.same_commit(rows, "production", head="aaa+dirty")
        self.assertEqual(stage6_report.same_commit(rows, "production", head="aaa"), "aaa")
        import scipy
        old = stage6_report.SCIPY_PIN
        try:
            stage6_report.SCIPY_PIN = "0.0.0" if scipy.__version__ != "0.0.0" else "9.9.9"
            d = os.path.join(self.tmp, "p")
            os.makedirs(d)
            open(os.path.join(d, "scenario.toml"), "wb").write(stage6.canonical("production")["stage6.toml"])
            with self.assertRaises(stage6_report.ReportError):
                stage6_report.main(d, verify=False)
        finally:
            stage6_report.SCIPY_PIN = old

    def test_partial_results_are_refused(self):
        d = os.path.join(self.tmp, "p")
        os.makedirs(d)
        open(os.path.join(d, "scenario.toml"), "wb").write(stage6.canonical("pilot")["stage6_pilot_part1.toml"])
        with self.assertRaises(stage6_report.ReportError):
            stage6_report.main(d, verify=False)


if __name__ == "__main__":
    unittest.main(verbosity=1)
