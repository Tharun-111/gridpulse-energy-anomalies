from datetime import datetime, timedelta, timezone
from pathlib import Path
import csv
import os
import subprocess
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

from examples.evaluate_sample import evaluate, load_columns
from gridpulse.model import Config, Reading, gap_hours, load_csv, score_readings

UTC = timezone.utc
ZONE = ZoneInfo("UTC")
START = datetime(2026,8,10,10,tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[1]


def readings(values):
    return [Reading(START+timedelta(days=d),kwh) for d,kwh in values]


class ScoringTest(unittest.TestCase):
    def test_first_hour_has_no_self_or_future_leakage(self):
        all_readings = readings([(0,20),(1,20),(2,20),(3,40),(4,100)])
        config = Config(min_history=3)
        prefix = score_readings(all_readings[:4],ZONE,config)
        self.assertEqual(prefix,score_readings(all_readings,ZONE,config)[:4])
        self.assertEqual([s.status for s in prefix],["warmup"]*3+["high"])
        self.assertEqual(prefix[-1].expected,20)

    def test_holidays_not_inferred_and_weekend_separate(self):
        data = readings([(0,20),(1,20),(5,8),(6,8),(7,20),(12,8),(13,2)])
        result = score_readings(data,ZONE,Config(min_history=2))
        self.assertEqual(result[4].expected,20)
        self.assertEqual(result[5].expected,8)
        self.assertEqual((result[6].expected,result[6].status),(8,"low"))

    def test_stale_peers_expire_on_elapsed_weeks(self):
        data = readings([(0,20),(1,20),(2,20),(21,40)])
        result = score_readings(data,ZONE,Config(weeks=1,min_history=2))
        self.assertEqual(result[-1].history,0)
        self.assertEqual(result[-1].status,"warmup")

    def test_bounds_safe_for_zero_and_equality(self):
        zero = score_readings(readings([(0,0),(1,0),(2,2)]),ZONE,Config(min_history=2))
        self.assertEqual((zero[-1].lower, zero[-1].upper, zero[-1].status),(0,2,"normal"))

    def test_uses_site_weekday_instead_of_utc_weekday(self):
        site = ZoneInfo("Asia/Kolkata")
        friday = datetime(2026,8,14,19,30,tzinfo=UTC)
        data = [Reading(friday+timedelta(days=d),kwh) for d,kwh in [(0,8),(1,8),(2,20),(7,8)]]
        result = score_readings(data,site,Config(min_history=2))
        self.assertEqual((result[-1].expected,result[-1].history),(8,2))

    def test_invalid_configuration(self):
        for args in (dict(weeks=0),dict(weeks=1,min_history=3),dict(threshold=float("nan"))):
            with self.subTest(args=args),self.assertRaises(ValueError):
                Config(**args)


class InputTest(unittest.TestCase):
    def read(self, rows, header="timestamp,kwh"):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"input.csv"
            path.write_text(f"{header}\n{rows}\n",encoding="utf-8")
            return load_csv(path)

    def test_sort_convert_to_utc_and_count_missing_hour(self):
        result = self.read("2026-09-01T11:00:00+05:30,1\n2026-09-01T09:00+05:30,0")
        self.assertEqual((result[0].stamp.hour,result[0].stamp.minute),(3,30))
        self.assertEqual(gap_hours(result),1)
        self.assertEqual(result[0].kwh,0)

    def test_reject_non_grid_duplicate_no_offset_nonfinite_and_negative(self):
        for rows,match in [
            ("2026-09-01T09:00Z,3\n2026-09-01T09:30Z,3","one-hour grid"),
            ("2026-09-01T09:00Z,3\n2026-09-01T14:30+05:30,3","duplicate"),
            ("2026-09-01T09:00,3","explicit offset"),
            ("2026-09-01T09:00Z,nan","finite"),
            ("2026-09-01T09:00Z,-1","finite"),
            ("2026-09-01T09:00Z,1e12","finite"),
            ("2026-09-01T09:00Z,3,4","two columns"),
        ]:
            with self.subTest(rows=rows),self.assertRaisesRegex(ValueError,match):
                self.read(rows)

    def test_reject_wrong_header_and_empty_dataset(self):
        with self.assertRaisesRegex(ValueError,"header"):
            self.read("2026-09-01T09:00Z,3","date,energy")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"input.csv"
            path.write_text("timestamp,kwh\n",encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"no readings"):
                load_csv(path)


class RealWorkflowTest(unittest.TestCase):
    def run_cli(self,*args):
        return subprocess.run([sys.executable,"-m","gridpulse",*map(str,args)],cwd=ROOT,
                              capture_output=True,text=True,timeout=20,
                              env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1"})

    def test_synthetic_csv_report_and_injection_evaluation(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.run_cli("examples/campus_meter.csv","--timezone","Asia/Kolkata",
                                  "--output",temp,"--synthetic")
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn("1748 readings",result.stdout)
            self.assertIn("4 missing hours",result.stdout)
            report = Path(temp,"report.html").read_text(encoding="utf-8")
            self.assertIn("SYNTHETIC PORTFOLIO EXAMPLE",report)
            self.assertIn("Latest seven days",report)
            self.assertIn("Flagged readings",report)
            self.assertNotIn("<script",report)
            self.assertEqual(report,(ROOT/"docs/index.html").read_text(encoding="utf-8"))
            scores = load_columns(Path(temp,"scores.csv"),"timestamp_utc","status")
            labels = load_columns(ROOT/"examples/injected_labels.csv","timestamp_utc","injected_direction")
            challenge = evaluate(scores,labels,since="2026-09-28T18:30:00+00:00")
            self.assertEqual(challenge["correct"],challenge["injected"])
            self.assertGreaterEqual(challenge["precision"],0.85)
            self.assertEqual(len(scores),1748)

    def test_existing_output_not_clobbered_and_invalid_timezone_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp,"report.html")
            path.write_text("keep",encoding="utf-8")
            result = self.run_cli("examples/campus_meter.csv","--output",temp)
            self.assertEqual(result.returncode,2)
            self.assertEqual(path.read_text(encoding="utf-8"),"keep")
            self.assertFalse(Path(temp,"scores.csv").exists())
            result = self.run_cli("examples/campus_meter.csv","--timezone","Somewhere/Unknown","--output",temp)
            self.assertIn("invalid or unavailable IANA",result.stderr)
            self.assertEqual(result.returncode,2)

    def test_tiny_input_has_clean_warmup_report_without_anomalies(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp,"input.csv")
            source.write_text("timestamp,kwh\n2026-09-01T09:00Z,3\n",encoding="utf-8")
            result = self.run_cli(source,"--output",temp)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn("No reading had enough matching history",Path(temp,"report.html").read_text(encoding="utf-8"))
            with Path(temp,"scores.csv").open(newline="",encoding="utf-8") as f:
                row = next(csv.DictReader(f))
            self.assertEqual((row["status"],row["expected_kwh"]),("warmup",""))


if __name__ == "__main__":
    unittest.main()
