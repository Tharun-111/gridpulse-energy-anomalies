"""Compare high/low alerts to the generated challenge's known synthetic injections."""
import argparse
import csv
from pathlib import Path


def load_columns(path, key, value):
    with path.open(newline="", encoding="utf-8") as f:
        return {r[key]: r[value] for r in csv.DictReader(f)}


def evaluate(scores, labels, *, since=None):
    labels = {ts: label for ts, label in labels.items() if since is None or ts >= since}
    scope = {ts: label for ts, label in scores.items() if since is None or ts >= since}
    predictions = {ts:label for ts,label in scope.items() if label in {"high","low"}}
    correct = len(set(predictions.items()) & set(labels.items()))
    return {"scored":sum(s != "warmup" for s in scope.values()),
            "injected":len(labels), "predicted":len(predictions), "correct":correct,
            "precision":correct/len(predictions) if predictions else None,
            "recall":correct/len(labels) if labels else None}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("scores",type=Path)
    cli.add_argument("labels",type=Path)
    cli.add_argument("--since", default="2026-09-28T18:30:00+00:00",
                     help="inclusive fixed-width UTC cutoff (default beginning of synthetic day 50)")
    args = cli.parse_args()
    scores = load_columns(args.scores, "timestamp_utc", "status")
    labels = load_columns(args.labels, "timestamp_utc", "injected_direction")
    result = evaluate(scores, labels, since=args.since)
    print(f"Synthetic challenge: {result['correct']}/{result['injected']} injections detected, "
          f"{result['predicted']} alerts across {result['scored']} scored readings.")
    for metric in ("precision","recall"):
        value = result[metric]
        print(f"{metric.title()}: {'n/a' if value is None else f'{value:.1%}'}")
