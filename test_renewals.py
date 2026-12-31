"""Offline acceptance tests. Run from the project folder with python -m unittest -v."""
import csv
from datetime import timedelta
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from make_sample import REFERENCE as DAY, records
from renewals import ROOT, analyse, parse_pdf, run, summary, validate

SOURCE = ROOT / "sample_contracts.pdf"


def sample(**changes):
    row = next(records())
    row.update(changes)
    return row


class PortfolioTests(unittest.TestCase):
    def classify(self, days, **changes):
        r = sample(renewal_date=(DAY + timedelta(days=days)).isoformat(), **changes)
        return analyse([r], DAY)[0]

    def test_pdf_matches_all_source_fields(self):
        self.assertEqual(parse_pdf(SOURCE.read_bytes()), list(records()))

    def test_window_boundaries(self):
        for days, band in [(-1, "Overdue"), (0, "0-30"), (30, "0-30"), (31, "31-60"),
                           (60, "31-60"), (61, "61-90"), (90, "61-90"), (91, "Later")]:
            with self.subTest(days=days):
                self.assertEqual(self.classify(days)["bucket"], band)

    def test_notice_boundaries(self):
        for left, priority in [(-1, "Missed"), (0, "Today"), (7, "Next 7 days"), (8, "Upcoming")]:
            row = self.classify(30, notice_days=30-left)
            self.assertEqual(row["priority"], priority)
            self.assertEqual(summary([row])["at_risk"]["count"], int(left <= 7))

    def test_no_double_count_or_closed_exposure(self):
        for status in ["Renewed", "Cancelled"]:
            row = self.classify(12, status=status)
            self.assertEqual(row["bucket"], "Closed")
            self.assertEqual(summary([row])["within_90"]["count"], 0)
        for d in [-1, 91]:
            row = self.classify(d, notice_days=120)
            self.assertEqual(summary([row])["at_risk"]["count"], 0)

    def test_invalid_records(self):
        for args in ({"contract_id": ""}, {"supplier": "=Formula"}, {"notice_days": -1},
                     {"annual_gbp": 0}, {"status": "Unknown"}, {"renewal_date": "2026-02-29"},
                     {"payment_terms": "??"}, {"owner": ""}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                validate([sample(**args)])
        for rows in ([], [sample(), sample()], [{"contract_id": "CR-004"}]):
            with self.assertRaises(ValueError):
                validate(rows)

    def test_bad_pdf_rejected(self):
        from reportlab.pdfgen.canvas import Canvas
        stream = BytesIO()
        page = Canvas(stream)
        page.drawString(60, 720, "Contract Id: CR-101")
        page.save()
        for data in [b"", b"invalid", stream.getvalue()]:
            with self.assertRaises(ValueError):
                parse_pdf(data)

    def test_all_outputs_and_replays(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            stats, new = run(SOURCE, out, DAY, 24)
            self.assertEqual(new, 16)
            self.assertEqual(stats["all"], dict(count=24, annual_gbp=666000))
            self.assertEqual(stats["at_risk"], dict(count=8, annual_gbp=252000))
            self.assertEqual(stats["within_90"], dict(count=16, annual_gbp=457200))
            self.assertEqual(json.loads((out/"summary.json").read_text()), stats)
            with (out/"contracts.csv").open(encoding="utf8", newline="") as f:
                data = list(csv.DictReader(f))
            self.assertEqual(sum(int(r["at_risk_gbp"]) for r in data), 252000)
            self.assertEqual(sum(int(r["in_window"]) for r in data), 16)
            html = (out/"dashboard.html").read_text(encoding="utf8")
            self.assertNotIn("__RENEWAL_DATA__", html)
            self.assertIn("Harbourlight Compute", html)
            before = (out/"reminders.csv").read_bytes()
            self.assertEqual(run(SOURCE, out, DAY)[1], 0)
            self.assertEqual((out/"reminders.csv").read_bytes(), before)
            with self.assertRaises(ValueError):
                run(SOURCE, out, DAY, 25)
            self.assertEqual((out/"reminders.csv").read_bytes(), before)
            # Two renewals enter closer windows and one enters the 90-day range.
            self.assertEqual(run(SOURCE, out, DAY+timedelta(days=1))[1], 3)
            db = sqlite3.connect(out/"portfolio.sqlite")
            try:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0], 19)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM contracts").fetchone()[0], 24)
            finally:
                db.close()
            with (out/"reminders.csv").open(encoding="utf8") as f:
                self.assertNotIn("CR-001", {r["contract_id"] for r in csv.DictReader(f)})


if __name__ == "__main__":
    unittest.main()
