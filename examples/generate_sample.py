"""Generate deterministic, fictional hourly meter data plus separate challenge labels."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
import random
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Kolkata")
START = datetime(2026, 8, 10, tzinfo=TZ)
INJECT = {(52,10): 17, (56,14): -12, (59,1): 8, (64,11): 14, (66,13): -10,
          (69,9): 13, (70,16): -8, (72,11): 15}
MISSING = {(55,2), (55,3), (63,11), (70,8)}


def generate(output):
    output.mkdir(parents=True, exist_ok=True)
    rng = random.Random(371)
    with (output/"campus_meter.csv").open("w", newline="", encoding="utf-8") as data, (output/"injected_labels.csv").open("w", newline="", encoding="utf-8") as labels:
        samples, truth = csv.writer(data), csv.writer(labels)
        samples.writerow(["timestamp","kwh"])
        truth.writerow(["timestamp_utc","injected_direction"])
        for day in range(73):
            for hour in range(24):
                stamp = START + timedelta(days=day,hours=hour)
                if (day,hour) in MISSING:
                    continue
                weekend = stamp.weekday() >= 5
                load = (10 if weekend else 20) if 8 <= hour <= 18 else 5
                shift = INJECT.get((day,hour),0)
                # Mild drift and ordinary correlated differences mimic an imperfect facility schedule.
                kwh = max(0, load + 0.015*day + 0.9*int(hour in (10,11,14)) + rng.gauss(0,0.48) + shift)
                samples.writerow([stamp.isoformat(), f"{kwh:.3f}"])
                if shift:
                    truth.writerow([stamp.astimezone(timezone.utc).isoformat(), "high" if shift > 0 else "low"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output",type=Path,default=Path("examples"),nargs="?")
    generate(cli.parse_args().output)
