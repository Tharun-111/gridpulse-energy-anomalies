"""Write portable evidence CSV and a self-contained HTML dashboard."""
import csv
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

from .model import Config, HOUR, Score


def _number(value):
    return "" if value is None else f"{value:.4f}"


def write_scores(path: Path, scores: list[Score], tz: ZoneInfo):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["timestamp_utc","timestamp_local","kwh","status","expected_kwh",
                         "lower_kwh","upper_kwh","robust_score","history_count"])
        for s in scores:
            writer.writerow([s.reading.stamp.isoformat(),s.reading.stamp.astimezone(tz).isoformat(),
                             _number(s.reading.kwh),s.status,_number(s.expected),
                             _number(s.lower),_number(s.upper),_number(s.robust_score),s.history])


def _chart(scores: list[Score], tz: ZoneInfo) -> str:
    recent_cutoff = scores[-1].reading.stamp - 167 * HOUR
    visible = [s for s in scores if s.reading.stamp >= recent_cutoff]
    first = visible[0].reading.stamp
    span = max(1, (visible[-1].reading.stamp - first) / HOUR)
    top = max(1, *(max(s.reading.kwh, s.upper or 0) for s in visible))
    def x(s):
        return 58 + 810 * (s.reading.stamp-first) / HOUR / span
    def y(v):
        return 200 - 166 * v / top
    def line(fn, css):
        groups, current, prior = [], [], None
        for item in visible:
            value = fn(item)
            if value is None or (prior is not None and item.reading.stamp-prior > HOUR):
                if current:
                    groups.append(current)
                current = []
            if value is not None:
                current.append(f"{x(item):.2f},{y(value):.2f}")
            prior = item.reading.stamp
        if current:
            groups.append(current)
        return "".join(
            f'<polyline class="{css}" points="{" ".join(points)}" />'
            if len(points) > 1 else
            f'<circle class="{css} point" cx="{points[0].split(",")[0]}" cy="{points[0].split(",")[1]}" r="2" />'
            for points in groups
        )
    grid = "".join(
        f'<line x1="58" x2="868" y1="{y(v):.2f}" y2="{y(v):.2f}"/>'
        f'<text x="47" y="{y(v)+4:.2f}" text-anchor="end">{v:.1f}</text>'
        for v in (0, top/2, top)
    )
    dots = "".join(f'<circle class="flag-dot" cx="{x(s):.2f}" cy="{y(s.reading.kwh):.2f}" r="4" />'
                   for s in visible if s.status in {"high", "low"})
    label = lambda dt: dt.astimezone(tz).strftime("%b %d %H:%M")
    return (f'<svg viewBox="0 0 900 235" role="img" aria-labelledby="chart-title chart-description">'
            f'<title id="chart-title">Latest seven days of electricity readings</title>'
            f'<desc id="chart-description">Observed and expected hourly electricity usage and alert bounds. '
            f'Anomaly details are listed below.</desc><g class="grid">{grid}</g>'
            f'{line(lambda s:s.lower, "bounds")}{line(lambda s:s.upper, "bounds")}'
            f'{line(lambda s:s.expected, "expected")}{line(lambda s:s.reading.kwh, "actual")}{dots}'
            f'<text x="58" y="225">{label(first)}</text>'
            f'<text x="868" y="225" text-anchor="end">{label(visible[-1].reading.stamp)}</text></svg>')


CSS = """
:root{color-scheme:light;background:#f0f4f5;color:#142d32;font:16px/1.55 system-ui,sans-serif}
*{box-sizing:border-box}body{margin:0}a{color:#005e55;text-underline-offset:4px}
a:focus-visible,summary:focus-visible{outline:3px solid #005e55;outline-offset:3px}
main{max-width:1064px;margin:auto;padding:2rem 1rem 4rem}.hero{border-radius:22px;padding:clamp(1.35rem,5vw,3.5rem);color:white;background:#123f43}
p,h1,h2{margin-top:0}.hero p{max-width:61ch;margin-bottom:0;color:#e5eeee}.hero h1{font-size:clamp(2rem,7vw,3.8rem);line-height:1.05;margin-bottom:1rem}
.kicker{display:block;font-size:.84rem;font-weight:700;color:#a8e9d0;margin-bottom:.7rem;letter-spacing:.08em}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(141px,1fr));gap:.8rem;margin:1.2rem 0}
.metric,section,details{background:white;border:1px solid #d9e7e8;border-radius:16px;padding:1rem}
.metric strong{display:block;font-size:1.85rem}section,details{margin:1rem 0}summary{cursor:pointer;font-weight:700}
h2{font-size:1.3rem;margin-bottom:.35rem}.table-wrap{overflow:auto}
table{border-collapse:collapse;width:100%;text-align:left;white-space:nowrap}
th,td{padding:.58rem;border-bottom:1px solid #d9e7e8}tbody tr:last-child td{border-bottom:0}
caption{text-align:left;padding:.2rem .58rem;color:#36515a}svg{width:100%;display:block}
svg text{fill:#36515a;font:13px system-ui,sans-serif}.grid line{stroke:#d2e0e0}
polyline{fill:none;stroke-width:1.65}.actual{stroke:#005e55}.expected{stroke:#344e99;stroke-dasharray:5 4}
.bounds{stroke:#5e6269;stroke-dasharray:2 4}.point{fill:#005e55}.flag-dot{fill:#a83928;stroke:#fff}
.note{color:#36515a;font-size:.93rem}.tag{font-weight:700;color:#8e3022}
details p{margin:.8rem 0 0}footer{margin-top:1.3rem;color:#36515a}
"""


def write_report(path: Path, scores: list[Score], tz: ZoneInfo, config: Config, gaps: int, *, synthetic: bool):
    total = len(scores)
    scored = sum(s.expected is not None for s in scores)
    flags = [s for s in scores if s.status in {"high","low"}]
    heading = "Synthetic portfolio example" if synthetic else "Local meter analysis"
    cards = [("Readings",total),("Scored",scored),("Flagged",len(flags)),("Missing hours",gaps)]
    metrics = "".join(f'<div class="metric"><strong>{value:,}</strong>{key}</div>' for key,value in cards)
    rows = "".join(
        f'<tr><td>{s.reading.stamp.astimezone(tz):%Y-%m-%d %H:%M %z}</td>'
        f'<td class="tag">{s.status.title()}</td><td>{s.reading.kwh:,.2f}</td><td>{s.expected:,.2f}</td>'
        f'<td>{s.lower:,.2f}–{s.upper:,.2f}</td><td>{s.history}</td></tr>'
        for s in reversed(flags[-100:])
    )
    flag_explanation = "No anomalies were flagged." if scored else "No reading had enough matching history to be scored."
    table = (f'<div class="table-wrap" tabindex="0" role="region" aria-label="Flagged meter readings"><table>'
             f'<caption>Newest {min(len(flags),100):,} of {len(flags):,} flags. '
             'Selected rows are capped at 100.</caption><thead><tr>'
             '<th>Local timestamp</th><th>Flag</th><th>Observed kWh</th><th>Expected kWh</th>'
             f'<th>Alert band (kWh)</th><th>Prior readings</th></tr></thead><tbody>{rows}</tbody></table></div>'
             if flags else f'<p>{flag_explanation}</p>')
    path.write_text(f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>GridPulse · Energy Anomaly Review</title>
<style>{CSS}</style></head><body><main>
<header class="hero"><span class="kicker">GRIDPULSE / {heading.upper()}</span><h1>Energy Anomaly Review</h1>
<p>Find hours worth investigating by comparing electricity use with the building’s recent schedule.</p></header>
<div class="metrics" aria-label="Review totals">{metrics}</div>
<section><h2>Latest seven days</h2><p class="note">Time zone: <strong>{escape(tz.key)}</strong>. Green solid: observed. Blue dashed: typical. Gray dotted: alert band. Red dots: flags. Usage is in kWh per hour. Missing intervals are not interpolated.</p>
{_chart(scores,tz)}</section><section><h2>Flagged readings</h2>{table}</section>
<details><summary>How the baseline works</summary><p>For each hour, compare with the median of earlier readings at the same local time and weekday or weekend type.
Lookback: {config.weeks} weeks; minimum peers: {config.min_history}. The band uses {config.threshold:g} × a robust scale from median absolute deviation and scale floors.
{total-scored:,} readings were not scored because they lack history. The chart is limited to the latest seven days; see the CLI’s scores CSV for the full history.</p></details>
<footer>Flags identify unusual readings, not equipment diagnoses, savings, billing estimates, or model certainty. No weather, maintenance or holiday adjustments.</footer>
</main></body></html>''', encoding="utf-8")
