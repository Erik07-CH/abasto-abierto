import csv
import json
import tempfile
import unittest
from pathlib import Path

from abasto import compare, parse_snapshot, write_reports


DEMO = Path(__file__).resolve().parents[1] / "data" / "demo.json"


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.demo = json.loads(DEMO.read_text(encoding="utf-8"))

    def test_joint_allocation_preserves_the_only_option_for_the_second_request(self):
        report = compare(parse_snapshot(self.demo))
        nearest = report["plans"]["nearest_first"]
        optimized = report["plans"]["optimized"]
        self.assertEqual(report["pending_lines"], 7)
        self.assertEqual(nearest["planned_complete_lines"], 2)
        self.assertEqual(optimized["planned_complete_lines"], 3)
        self.assertEqual(report["additional_planned_complete_lines"], 1)
        self.assertEqual(nearest["cost_mxn"], 75)
        self.assertEqual(optimized["cost_mxn"], 150)
        cases = {case["request_id"]: case for case in optimized["requests"]}
        self.assertEqual((cases["R-01"]["origin"], cases["R-01"]["proposed_units"]), ("IMSS-HUB-B", 2))
        self.assertEqual(cases["R-01"]["already_dispensed"], 1)
        self.assertEqual(cases["R-02"]["origin"], "IMSS-HUB-A")

    def test_each_policy_preserves_reserves_and_flags_ineligible_lots(self):
        report = compare(parse_snapshot(self.demo))
        for plan in report["plans"].values():
            for balance in plan["lot_balances"]:
                floor = balance["committed"] + balance["reserve"]
                original = balance["on_hand_before"]
                self.assertGreaterEqual(balance["on_hand_after_plan"], min(original, floor))

        expected = {
            "R-03": {"different_institution", "insufficient_after_commitments_and_reserve"},
            "R-04": {"lot_expired_at_arrival"},
            "R-05": {"route_unconfirmed"},
            "R-07": {"arrival_after_deadline"},
        }
        for request_id, reasons in expected.items():
            self.assertEqual({row["reason"] for row in report["rejected_options"][request_id]}, reasons)
        optimized = {row["request_id"]: row for row in report["plans"]["optimized"]["requests"]}
        self.assertEqual(optimized["R-05"]["status"], "requires_verification")
        for key in ("R-03", "R-04", "R-07"):
            self.assertEqual(optimized[key]["status"], "no_eligible_transfer")
            self.assertEqual(set(optimized[key]["reasons"]), expected[key])

    def test_arrival_boundaries_and_elapsed_deadline(self):
        request = self.demo["requests"][5]
        self.demo["requests"] = [request]
        lot = next(lot for lot in self.demo["lots"] if lot["lot_id"] == "LOT-E1")
        arrival = self.demo["at_hour"] + 3
        for due, expiry, status, reason in (
            (arrival, arrival + 1, "proposed_transfer", None),
            (arrival, arrival, "no_eligible_transfer", "lot_expired_at_arrival"),
            (9, 120, "deadline_elapsed", "deadline_elapsed"),
        ):
            with self.subTest(due=due, expiry=expiry):
                request["due_at_hour"], lot["expires_at_hour"] = due, expiry
                for plan in compare(parse_snapshot(self.demo))["plans"].values():
                    row = plan["requests"][0]
                    self.assertEqual(row["status"], status)
                    if reason:
                        self.assertIn(reason, row["reasons"])
                    self.assertEqual(row["original_pending"], 2)

    def test_verification_depends_on_residual_stock(self):
        rural = self.demo["requests"][4]
        self.demo["requests"] = [rural, dict(rural, request_id="R-00", requested=6,
                                             facility="ISSSTE-CENTRE", reported_at_hour=0)]
        for plan in compare(parse_snapshot(self.demo))["plans"].values():
            row = next(r for r in plan["requests"] if r["request_id"] == "R-05")
            self.assertEqual(row["status"], "competing_demand")
            self.assertIn("insufficient_remaining_in_plan", row["reasons"])
        lot = next(lot for lot in self.demo["lots"] if lot["lot_id"] == "LOT-D1")
        lot["verified"] = False
        for plan in compare(parse_snapshot(self.demo))["plans"].values():
            row = next(r for r in plan["requests"] if r["request_id"] == "R-05")
            self.assertEqual(row["status"], "requires_verification")
            self.assertEqual(set(row["reasons"]), {"route_unconfirmed", "stock_unverified"})

    def test_identifier_with_trailing_space_is_rejected(self):
        self.demo["requests"].append(dict(self.demo["requests"][0], request_id="R-01 "))
        with self.assertRaisesRegex(ValueError, "surrounding whitespace"):
            parse_snapshot(self.demo)

    def test_shared_lot_cannot_be_promised_twice(self):
        self.demo["requests"] = [self.demo["requests"][5]]
        self.demo["requests"].append(dict(self.demo["requests"][0], request_id="R-08"))
        report = compare(parse_snapshot(self.demo))
        for plan in report["plans"].values():
            self.assertEqual(plan["planned_complete_lines"], 1)
            self.assertEqual(plan["proposed_units"], 2)
            self.assertEqual({row["status"] for row in plan["requests"]},
                             {"proposed_transfer", "competing_demand"})

    def test_unverified_inventory_requires_confirmation(self):
        lot = next(lot for lot in self.demo["lots"] if lot["lot_id"] == "LOT-E1")
        lot["verified"] = False
        report = compare(parse_snapshot(self.demo))
        record = next(row for row in report["plans"]["optimized"]["requests"] if row["request_id"] == "R-06")
        self.assertEqual(record["proposed_units"], 0)
        self.assertEqual(record["status"], "requires_verification")

    def test_duplicate_request_is_rejected(self):
        self.demo["requests"].append(self.demo["requests"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate request: R-01"):
            parse_snapshot(self.demo)

    def test_reports_retain_the_original_backlog(self):
        report = compare(parse_snapshot(self.demo))
        self.assertEqual(sum(row["pending_units"] for row in report["original_backlog"]), 14)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            write_reports(report, path)
            self.assertEqual(json.loads((path / "comparison.json").read_text(encoding="utf-8")), report)
            with (path / "requests.csv").open(encoding="utf-8", newline="") as csv_file:
                records = list(csv.DictReader(csv_file))
            self.assertEqual(len(records), 14)
            self.assertEqual({row["plan"] for row in records}, {"nearest_first", "optimized"})


if __name__ == "__main__":
    unittest.main()
