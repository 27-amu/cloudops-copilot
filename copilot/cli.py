"""Command-line entry points.

    python -m copilot.cli scan                 # detect incidents + cost spikes, explain them, alert via SNS
    python -m copilot.cli evaluate --runs 20   # detector precision/recall on labelled synthetic data
"""
from __future__ import annotations

import argparse
import json

import pandas as pd

from copilot.anomaly import detect_incidents, evaluate
from copilot.config import get_settings
from copilot.cost import cost_anomalies
from copilot.data import SYNTHETIC_SERVICE_TYPES, load_data, synthetic_metrics


def scan(explain_with_llm: bool = True, hours: int = 24) -> dict:
    """Look for incidents that started in the last `hours`. Designed to run hourly (EventBridge -> ECS)."""
    s = get_settings()
    data = load_data(s)
    incidents, _ = detect_incidents(data.metrics, s.z_threshold, data.service_types)
    latest = data.metrics["timestamp"].max()
    recent = [i for i in incidents if i.end >= latest - pd.Timedelta(hours=hours)]
    spikes = [a for a in cost_anomalies(data.costs, s.cost_z_threshold, s.cost_min_delta)
              if a.date >= data.costs["date"].max() - pd.Timedelta(days=1)]

    report = {"incidents": [], "cost_spikes": [a.describe() for a in spikes]}
    if recent and explain_with_llm:
        from copilot.llm import get_provider
        from copilot.rag import RunbookIndex, explain

        provider = get_provider(s)
        index = RunbookIndex(provider, s.runbooks_dir, s.cache_dir)
    for inc in recent:
        entry = {"id": inc.id, "severity": inc.severity, "summary": inc.describe()}
        if explain_with_llm:
            entry["analysis"], hits = explain(inc.describe(), index, provider, s.top_k, inc.search_query())
            entry["runbooks"] = sorted({h.chunk.source for h in hits})
        report["incidents"].append(entry)

    if s.sns_topic_arn and (report["incidents"] or report["cost_spikes"]):
        publish_alert(s.sns_topic_arn, s.aws_region, report)
    return report


def publish_alert(topic_arn: str, region: str, report: dict) -> None:
    import boto3

    lines = []
    for inc in report["incidents"]:
        lines += [inc["summary"], inc.get("analysis", ""), ""]
    lines += report["cost_spikes"]
    worst = report["incidents"][0]["severity"].upper() if report["incidents"] else "COST"
    boto3.client("sns", region_name=region).publish(
        TopicArn=topic_arn,
        Subject=f"[CloudOps Copilot] {worst}: {len(report['incidents'])} incident(s), "
                f"{len(report['cost_spikes'])} cost spike(s)"[:100],
        Message="\n".join(lines)[:250_000],
    )


def evaluate_detector(runs: int = 20, z: float = 5.0) -> dict:
    """Compare single-metric z-scores against the z-score + IsolationForest ensemble."""
    totals = {}
    for name, use_forest in [("z_score_only", False), ("ensemble", True)]:
        det = tp = found = labelled = 0
        for seed in range(1, runs + 1):
            metrics, labels = synthetic_metrics(30, seed=seed)
            incidents, _ = detect_incidents(metrics, z, SYNTHETIC_SERVICE_TYPES, use_isolation_forest=use_forest)
            r = evaluate(incidents, labels)
            det += r["detected"]
            tp += r["true_positives"]
            found += round(r["recall"] * r["labelled"])
            labelled += r["labelled"]
        p, rc = tp / det if det else 0, found / labelled
        totals[name] = {"precision": round(p, 3), "recall": round(rc, 3),
                        "f1": round(2 * p * rc / (p + rc), 3) if p + rc else 0,
                        "labelled_incidents": labelled, "detections": det}
    return {"runs": runs, "z_threshold": z, **totals}


def main() -> None:
    ap = argparse.ArgumentParser(prog="copilot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan")
    sc.add_argument("--no-llm", action="store_true")
    sc.add_argument("--hours", type=int, default=24)
    ev = sub.add_parser("evaluate")
    ev.add_argument("--runs", type=int, default=20)
    ev.add_argument("--z", type=float, default=5.0)
    args = ap.parse_args()

    if args.cmd == "scan":
        print(json.dumps(scan(not args.no_llm, args.hours), indent=2))
    else:
        print(json.dumps(evaluate_detector(args.runs, args.z), indent=2))


if __name__ == "__main__":
    main()
