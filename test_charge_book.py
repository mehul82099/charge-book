import contextlib
import io
import json
import os
import tempfile
import unittest
from decimal import Decimal
from unittest import mock

import charge_book as cb


def run(path, *argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cb.main(["--file", path] + list(argv))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "book.json")

    def r(self, *argv):
        return run(self.path, *argv)


class Parsing(unittest.TestCase):
    def test_amount_and_kwh(self):
        self.assertEqual(cb.parse_amount("400"), 40000)
        self.assertEqual(cb.parse_kwh("20"), 2000)
        self.assertEqual(cb.parse_kwh("8.75"), 875)
        self.assertEqual(cb.fmt_kwh(875), "8.75 kWh")

    def test_rejects(self):
        for bad in ("-1", "abc", "1.234"):
            with self.assertRaises(cb.BookError):
                cb.parse_amount(bad)
            with self.assertRaises(cb.BookError):
                cb.parse_kwh(bad)

    def test_minutes(self):
        self.assertEqual(cb.parse_minutes("30", "minutes"), 30)
        with self.assertRaises(cb.BookError):
            cb.parse_minutes("-1", "minutes")

    def test_fmt_kw(self):
        self.assertEqual(str(cb.fmt_kw(2000, 30)), "40.0")
        self.assertEqual(str(cb.fmt_kw(900, 90)), "6.0")
        self.assertIsNone(cb.fmt_kw(1000, 0))

    def test_slug(self):
        self.assertEqual(cb.slug("Highway Plaza (NH-48)"), "highway-plaza-nh-48")


class Chargers(Base):
    def test_add_charger(self):
        code, out, _ = self.r("charger", "Highway Plaza", "--site", "NH-48")
        self.assertEqual(code, 0)
        self.assertIn("charger highway-plaza: Highway Plaza, NH-48", out)

    def test_duplicate_charger(self):
        self.r("charger", "Highway Plaza")
        code, _, err = self.r("charger", "highway plaza", "--site", "NH-48")
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)

    def test_stop_on_unknown_charger(self):
        code, _, err = self.r("stop", "Ghost", "--on", "2026-12-10", "--minutes", "30",
                              "--kwh", "20", "--cost", "400")
        self.assertEqual(code, 2)
        self.assertIn("add it first", err)


class Stops(Base):
    def setUp(self):
        super().setUp()
        self.r("charger", "Highway Plaza")

    def test_stop_logged(self):
        code, out, _ = self.r("stop", "Highway Plaza", "--on", "2026-12-10", "--minutes", "30",
                              "--kwh", "20", "--cost", "400")
        self.assertEqual(code, 0)
        self.assertIn("stop s1 at highway-plaza on 2026-12-10: 20.00 kWh in 30 min (40.0 kW), "
                      "Rs 400.00", out)

    def test_zero_minutes_rejected(self):
        code, _, err = self.r("stop", "Highway Plaza", "--on", "2026-12-10", "--minutes", "0",
                              "--kwh", "20", "--cost", "400")
        self.assertEqual(code, 2)
        self.assertIn("more than zero", err)

    def test_negative_cost(self):
        code, _, err = self.r("stop", "Highway Plaza", "--on", "2026-12-10", "--minutes", "30",
                              "--kwh", "20", "--cost", "-400")
        self.assertEqual(code, 2)
        self.assertIn("zero or more", err)


class Report(Base):
    def setUp(self):
        super().setUp()
        self.r("charger", "Highway Plaza", "--site", "NH-48")
        self.r("stop", "Highway Plaza", "--on", "2026-12-10", "--minutes", "30",
               "--kwh", "20", "--cost", "400")
        self.r("charger", "Mall basement")
        self.r("stop", "Mall basement", "--on", "2026-12-11", "--minutes", "90",
               "--kwh", "9", "--cost", "180")
        self.r("charger", "Office tower")
        self.r("stop", "Office tower", "--on", "2026-12-12", "--minutes", "60",
               "--kwh", "30", "--cost", "450", "--queue", "15")

    def test_charger_lines(self):
        code, out, _ = self.r("report", "--from", "2026-12-01", "--to", "2026-12-15")
        self.assertEqual(code, 0)
        self.assertIn("highway-plaza (Highway Plaza): 1 stop, 20.00 kWh in 30 min, avg 40.0 kW, "
                      "Rs 400.00, Rs 20.00 per kWh", out)
        self.assertIn("mall-basement (Mall basement): 1 stop, 9.00 kWh in 90 min, avg 6.0 kW, "
                      "Rs 180.00, Rs 20.00 per kWh", out)
        self.assertIn("office-tower (Office tower): 1 stop, 30.00 kWh in 60 min, avg 30.0 kW, "
                      "Rs 450.00, Rs 15.00 per kWh, queued 15 min", out)

    def test_ordering(self):
        _, out, _ = self.r("report", "--from", "2026-12-01", "--to", "2026-12-15")
        order = [line.strip().split(" ")[0] for line in out.split("\n")
                 if line.startswith("  ") and " stop" in line and " kWh in " in line]
        self.assertEqual(order, ["office-tower", "highway-plaza", "mall-basement"])

    def test_totals(self):
        _, out, _ = self.r("report", "--from", "2026-12-01", "--to", "2026-12-15")
        self.assertIn("total: 3 stops, 59.00 kWh, Rs 1030.00, Rs 17.46 per kWh, 15 min queued", out)

    def test_flags(self):
        _, out, _ = self.r("report", "--from", "2026-12-01", "--to", "2026-12-15")
        self.assertIn("! SLOW CHARGER: mall-basement averaged 6.0 kW, under 10 kW", out)
        self.assertIn("! QUEUE LOGGED: office-tower, 15 min waiting over 1 stop", out)
        self.assertIn("! SINGLE STOP: office-tower logged once", out)
        self.assertNotIn("! SLOW CHARGER: highway-plaza", out)

    def test_min_kw_override(self):
        _, out, _ = self.r("report", "--from", "2026-12-01", "--to", "2026-12-15", "--min-kw", "5")
        self.assertNotIn("SLOW CHARGER", out)

    def test_charger_filter(self):
        _, out, _ = self.r("report", "--from", "2026-12-01", "--to", "2026-12-15", "Mall basement")
        self.assertIn("mall-basement", out)
        self.assertNotIn("office-tower", out)

    def test_window(self):
        _, out, _ = self.r("report", "--from", "2026-12-12", "--to", "2026-12-12")
        self.assertIn("office-tower", out)
        self.assertNotIn("highway-plaza", out)

    def test_empty_window(self):
        _, out, _ = self.r("report", "--from", "2026-12-20", "--to", "2026-12-25")
        self.assertIn("no stops in this window", out)

    def test_bad_window(self):
        code, _, err = self.r("report", "--from", "2026-12-15", "--to", "2026-12-01")
        self.assertEqual(code, 2)
        self.assertIn("is before", err)

    def test_report_is_read_only(self):
        with open(self.path, "rb") as fh:
            before = fh.read()
        self.r("report", "--from", "2026-12-01", "--to", "2026-12-15")
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), before)


class Durability(Base):
    def test_failed_write_keeps_old_file(self):
        self.r("charger", "Highway Plaza")
        with open(self.path, "rb") as fh:
            before = fh.read()
        with mock.patch("os.replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                run(self.path, "charger", "Other")
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        leftovers = [n for n in os.listdir(self.dir.name) if n.startswith(".charge-book-")]
        self.assertEqual(leftovers, [])

    def test_corrupt_file(self):
        with open(self.path, "w") as fh:
            fh.write("{not json")
        code, _, err = self.r("report", "--from", "2026-12-01", "--to", "2026-12-15")
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)

    def test_store_shape(self):
        self.r("charger", "Highway Plaza")
        self.r("stop", "Highway Plaza", "--on", "2026-12-10", "--minutes", "30",
               "--kwh", "20", "--cost", "400")
        with open(self.path) as fh:
            data = json.load(fh)
        self.assertEqual(data["stops"][0]["kwh"], 2000)
        self.assertEqual(data["next_stop"], 2)

    def test_missing_required_arg_exit_2(self):
        self.assertEqual(self.r("stop", "Highway Plaza")[0], 2)


if __name__ == "__main__":
    unittest.main()
