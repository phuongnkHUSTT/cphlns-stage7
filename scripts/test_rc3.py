#!/usr/bin/env python3
"""Independent synthetic tests for RC3 (no Rust binary needed)."""
import copy
import json
import pathlib
import tempfile
import unittest
import check_solution as cs
import run_scenario as runner


class CheckHistory(unittest.TestCase):
    def setUp(self):
        fleet = dict(speed_mps=10, capacity_kg=10, cost_per_m=1,
                     turnaround_s=0, endurance_s=None, count=1)
        self.inst = dict(horizon_s=600, decision_interval_s=300,
                         pickup_to_depot_limit_s=600,
                         fleets=dict(truck=fleet, drone=dict(fleet, count=0)),
                         requests=[dict(id=1, x_m=600, y_m=0, demand_kg=1,
                                        drone_eligible=False, release_s=300,
                                        earliest_s=300, latest_s=500, service_s=10, value=2000)])
        self.trip = dict(start_node=0, returns_to_depot=True, stops=[0],
                         depart=300, arrivals=[360], service_starts=[360], return_=430)
        self.trip["return"] = self.trip.pop("return_")

    def check(self, early):
        trip = copy.deepcopy(self.trip)
        if early:
            trip.update(depart=250, arrivals=[310], service_starts=[310])
            trip["return"] = 380
        empty = [dict(mode="truck", index=0, trips=[])]
        active = [dict(mode="truck", index=0, trips=[trip])]
        sol = dict(source_ids=[1], summary=dict(value=2000, cost=1200, profit=800),
                   epochs=[dict(t=t, accepted=[0] if t == 300 else [], rejected=[])
                           for t in (0, 300, 600)],
                   plans=[dict(t=0, lanes=empty), dict(t=300, lanes=active),
                          dict(t=600, lanes=active)], final=dict(lanes=active))
        with tempfile.TemporaryDirectory() as d:
            a, b = pathlib.Path(d)/"i.json", pathlib.Path(d)/"s.json"
            a.write_text(json.dumps(self.inst)); b.write_text(json.dumps(sol))
            rep, _ = cs.check(a, b)
            return rep.errors

    def test_depart_exactly_at_epoch(self):
        self.assertEqual(self.check(False), [])

    def test_retroactive_departure(self):
        errs = self.check(True)
        self.assertEqual([e["constraint"] for e in errs], ["past_modified"])


class Resume(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        for p in ("solutions", "checks"):
            (self.root/p).mkdir()
        self.sol = self.root/"solutions"/"job.json"
        self.rep = self.root/"checks"/"job.json"
        self.sol.write_text('{"summary": {}}')
        self.rep.write_text('{"ok": true, "n_errors": 0, "errors": []}')
        self.row = dict(_job="job", _key="key", status="ok", check_errors=0,
                        solution_sha256=runner.sha256(self.sol), report_sha256=runner.sha256(self.rep))

    def reusable(self):
        return runner.reusable_result(self.row, {"job": "key"}, self.root)

    def test_valid(self): self.assertTrue(self.reusable())
    def test_failed(self):
        self.row["status"] = "check_failed"; self.assertFalse(self.reusable())
    def test_missing_solution(self):
        self.sol.unlink(); self.assertFalse(self.reusable())
    def test_missing_report(self):
        self.rep.unlink(); self.assertFalse(self.reusable())
    def test_modified_solution(self):
        self.sol.write_text("{}"); self.assertFalse(self.reusable())
    def test_modified_report(self):
        self.rep.write_text("{}"); self.assertFalse(self.reusable())
    def test_negative_report_even_with_hash(self):
        self.rep.write_text('{"ok": false, "n_errors": 1, "errors": [{}]}')
        self.row["report_sha256"] = runner.sha256(self.rep)
        self.assertFalse(self.reusable())
    def test_corrupt_report_even_with_hash(self):
        self.rep.write_text("{")
        self.row["report_sha256"] = runner.sha256(self.rep)
        self.assertFalse(self.reusable())
    def test_old_row_without_hash(self):
        del self.row["solution_sha256"]; self.assertFalse(self.reusable())
    def test_deleted_solution_allowed_when_not_kept(self):
        self.sol.unlink()
        self.assertTrue(runner.reusable_result(self.row, {"job": "key"}, self.root, keep_solutions=False))
    def test_modified_solution_rejected_even_when_not_kept(self):
        self.sol.write_text("{}")
        self.assertFalse(runner.reusable_result(self.row, {"job": "key"}, self.root, keep_solutions=False))
    def test_wrong_key(self):
        self.row["_key"] = "other"; self.assertFalse(self.reusable())


if __name__ == "__main__":
    unittest.main(verbosity=2)
