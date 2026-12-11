"""Validate a single-meter export and score it against earlier peer hours."""
from collections import defaultdict, deque
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

UTC = timezone.utc
HOUR = timedelta(hours=1)
MAX_ROWS = 100_000
MAX_BYTES = 12_000_000
MAX_KWH = 1_000_000_000


@dataclass(frozen=True, slots=True)
class Reading:
    stamp: datetime
    kwh: float


@dataclass(frozen=True, slots=True)
class Score:
    reading: Reading
    history: int
    expected: float | None = None
    lower: float | None = None
    upper: float | None = None
    robust_score: float | None = None
    status: str = "warmup"


@dataclass(frozen=True, slots=True)
class Config:
    weeks: int = 8
    min_history: int = 6
    threshold: float = 4.0
    abs_floor: float = 0.5
    rel_floor: float = 0.04

    def __post_init__(self):
        if not 1 <= self.weeks <= 52:
            raise ValueError("lookback weeks must be 1–52")
        if not 2 <= self.min_history <= 2 * self.weeks:
            raise ValueError("minimum history must be between 2 and twice the lookback weeks")
        if not isfinite(self.threshold) or not 1 <= self.threshold <= 100:
            raise ValueError("threshold must be finite and between 1 and 100")
        if not isfinite(self.abs_floor) or not 0.01 <= self.abs_floor <= MAX_KWH:
            raise ValueError("absolute scale floor must be finite and at least 0.01 kWh")
        if not isfinite(self.rel_floor) or not 0 <= self.rel_floor <= 1:
            raise ValueError("relative scale floor must be between 0 and 1")


def load_csv(path: Path) -> list[Reading]:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("input exceeds 12 MB")
    readings = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file, strict=True)
        if next(reader, None) != ["timestamp", "kwh"]:
            raise ValueError("expected the CSV header timestamp,kwh")
        for row in reader:
            line = reader.line_num
            if len(row) != 2:
                raise ValueError(f"line {line}: expected exactly two columns")
            if len(readings) >= MAX_ROWS:
                raise ValueError(f"input exceeds {MAX_ROWS:,} readings")
            try:
                raw = row[0].strip()
                stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if stamp.utcoffset() is None or not ("T" in raw or " " in raw):
                    raise ValueError
                stamp = stamp.astimezone(UTC)
                if stamp.second or stamp.microsecond or not 1900 <= stamp.year <= 9998:
                    raise ValueError
                kwh = float(row[1])
                if not isfinite(kwh) or not 0 <= kwh <= MAX_KWH:
                    raise ValueError
            except (ValueError, OverflowError) as error:
                raise ValueError(
                    f"line {line}: use a timestamp with explicit offset and minute precision, "
                    "and a finite kWh value from 0 to 1 billion"
                ) from error
            if stamp in readings:
                raise ValueError(f"line {line}: duplicate instant after UTC normalization")
            readings[stamp] = Reading(stamp, kwh)
    if not readings:
        raise ValueError("input has no readings")
    ordered = sorted(readings.values(), key=lambda x: x.stamp)
    if any((b.stamp-a.stamp) % HOUR for a,b in zip(ordered, ordered[1:])):
        raise ValueError("timestamps must share a one-hour grid; missing hours are allowed")
    return ordered


def score_readings(readings: list[Reading], tz: ZoneInfo, config: Config) -> list[Score]:
    """Fit each observation only on earlier readings in its local schedule bucket."""
    seen: dict[tuple[int, int, bool], deque[Reading]] = defaultdict(deque)
    results = []
    last = None
    for reading in readings:
        if reading.stamp.utcoffset() != timedelta(0) or (last is not None and reading.stamp <= last):
            raise ValueError("readings must be UTC and strictly increasing")
        last = reading.stamp
        local = reading.stamp.astimezone(tz)
        history = seen[(local.hour, local.minute, local.weekday() >= 5)]
        cutoff = reading.stamp - timedelta(weeks=config.weeks)
        while history and history[0].stamp < cutoff:
            history.popleft()
        if len(history) < config.min_history:
            results.append(Score(reading, len(history)))
        else:
            center = median(r.kwh for r in history)
            mad = median(abs(r.kwh - center) for r in history)
            scale = max(1.4826 * mad, config.abs_floor, center * config.rel_floor)
            z = (reading.kwh - center) / scale
            lower = max(0.0, center - config.threshold * scale)
            upper = center + config.threshold * scale
            status = "high" if reading.kwh > upper else "low" if reading.kwh < lower else "normal"
            results.append(Score(reading, len(history), center, lower, upper, z, status))
        history.append(reading)
    return results


def gap_hours(readings: list[Reading]) -> int:
    return sum(int((b.stamp - a.stamp) // HOUR) - 1 for a,b in zip(readings, readings[1:]))
