"""Run GridPulse as a command-line pipeline."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .model import Config, gap_hours, load_csv, score_readings
from .report import write_report, write_scores


def main(argv=None) -> int:
    cli = argparse.ArgumentParser(description="Screen one hourly meter CSV using a history-only seasonal baseline.")
    cli.add_argument("input", type=Path, help="CSV with timestamp,kwh columns")
    cli.add_argument("--timezone", "-z", default="UTC", help="IANA schedule timezone, e.g. Asia/Kolkata")
    cli.add_argument("--output", "-o", type=Path, default=Path("results"), help="output directory")
    cli.add_argument("--weeks", type=int, default=8, help="how many weeks of prior readings to use (default 8)")
    cli.add_argument("--min-history", type=int, default=6, help="minimum prior matching readings (default 6)")
    cli.add_argument("--threshold", type=float, default=4., help="robust scoring threshold (default 4)")
    cli.add_argument("--synthetic", action="store_true", help="label the report as synthetic; only use with generated data")
    cli.add_argument("--force", action="store_true", help="replace existing report.html and scores.csv")
    args = cli.parse_args(argv)
    try:
        tz = ZoneInfo(args.timezone)
        config = Config(args.weeks, args.min_history, args.threshold)
        readings = load_csv(args.input)
        scores = score_readings(readings, tz, config)
        args.output.mkdir(parents=True, exist_ok=True)
        csv_path, html_path = args.output/"scores.csv", args.output/"report.html"
        for target in (csv_path, html_path):
            if target.resolve() == args.input.resolve():
                raise ValueError("refusing to overwrite the input file")
            if target.exists() and not args.force:
                raise ValueError(f"{target.name} already exists; choose another output or use --force")
        gaps = gap_hours(readings)
        write_scores(csv_path, scores, tz)
        write_report(html_path, scores, tz, config, gaps, synthetic=args.synthetic)
    except ZoneInfoNotFoundError:
        print("GridPulse: invalid or unavailable IANA time zone; install tzdata if needed", file=sys.stderr)
        return 2
    except (OSError, ValueError, csv.Error) as error:
        print(f"GridPulse: {error}", file=sys.stderr)
        return 2
    counts = Counter(s.status for s in scores)
    print(f"{len(scores)} readings · {counts['normal']+counts['high']+counts['low']} scored · "
          f"{counts['high']+counts['low']} flags · {gaps} missing hours")
    print(f"Report: {html_path}")
    print(f"Scores: {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
