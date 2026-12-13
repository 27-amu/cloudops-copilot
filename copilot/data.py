"""Telemetry and cost data.

- synthetic: realistic hourly metrics and daily costs with *labelled* injected incidents,
  so the detector can be evaluated (precision / recall) without an AWS account.
- aws: CloudWatch GetMetricData + Cost Explorer GetCostAndUsage via boto3.

Both return the same long-format DataFrames:
  metrics: timestamp, service, metric, value
  costs:   date, service, cost
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import yaml

from copilot.config import Settings

# Direction in which a metric is "bad". Used by the detector.
HIGHER_IS_WORSE = {
    "cpu_pct", "latency_p95_ms", "error_rate_pct", "db_connections", "read_latency_ms",
    "throttles", "duration_ms", "5xx_count",
}


SYNTHETIC_SERVICE_TYPES = {
    "checkout-api": "EC2 Auto Scaling web service behind an Application Load Balancer",
    "orders-db": "Amazon RDS PostgreSQL database",
    "image-resizer": "AWS Lambda function",
}


@dataclass
class LabelledIncident:
    service: str
    start: pd.Timestamp
    end: pd.Timestamp
    kind: str


# ----------------------------------------------------------------- synthetic
def synthetic_metrics(days: int = 30, seed: int = 7, end: datetime | None = None):
    rng = np.random.default_rng(seed)
    end = (end or datetime.now(UTC)).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    ts = pd.date_range(end=end, periods=days * 24, freq="h")
    hour = ts.hour.to_numpy()
    daily = np.sin((hour - 8) / 24 * 2 * np.pi)  # traffic peaks mid-afternoon
    n = len(ts)

    def noise(scale):
        return rng.normal(0, scale, n)

    series = {
        ("checkout-api", "requests"): 1200 + 500 * daily + noise(40),
        ("checkout-api", "cpu_pct"): 38 + 14 * daily + noise(2.5),
        ("checkout-api", "latency_p95_ms"): 140 + 25 * daily + noise(6),
        ("checkout-api", "error_rate_pct"): np.abs(0.3 + noise(0.06)),
        ("orders-db", "cpu_pct"): 30 + 10 * daily + noise(2),
        ("orders-db", "db_connections"): 70 + 20 * daily + noise(4),
        ("orders-db", "read_latency_ms"): 4 + 0.8 * daily + noise(0.25),
        ("image-resizer", "invocations"): 400 + 150 * daily + noise(20),
        ("image-resizer", "duration_ms"): 850 + noise(35),
        ("image-resizer", "throttles"): np.clip(noise(0.4), 0, None).round(),
    }
    series = {k: v.copy() for k, v in series.items()}

    def window(day: float, hours: int):
        start = int(day * 24)
        return slice(start, start + hours)

    labels: list[LabelledIncident] = []

    def inject(service, kind, day, hours, changes):
        w = window(day, hours)
        for metric, fn in changes.items():
            series[(service, metric)][w] = fn(series[(service, metric)][w])
        labels.append(LabelledIncident(service, ts[w.start], ts[w.stop - 1], kind))

    # Subtle multivariate incident: every metric is only moderately elevated.
    inject("orders-db", "slow-burn: missing index after migration", 4.5, 6, {
        "cpu_pct": lambda x: x + 8, "db_connections": lambda x: x + 14, "read_latency_ms": lambda x: x * 1.2})
    inject("checkout-api", "bad deploy: latency + 5xx", 8.6, 3, {
        "latency_p95_ms": lambda x: x * 3.2, "error_rate_pct": lambda x: x + 4.5})
    inject("orders-db", "connection pool exhaustion", 15.4, 4, {
        "db_connections": lambda x: np.full_like(x, 198) + rng.normal(0, 1, len(x)),
        "read_latency_ms": lambda x: x * 4, "cpu_pct": lambda x: x + 45})
    inject("image-resizer", "lambda throttling", 21.7, 2, {
        "throttles": lambda x: x + rng.integers(80, 140, len(x)), "duration_ms": lambda x: x * 1.6})
    inject("checkout-api", "CPU saturation", 26.3, 5, {
        "cpu_pct": lambda x: np.clip(x + 50, 0, 99), "latency_p95_ms": lambda x: x * 1.8})

    frames = [pd.DataFrame({"timestamp": ts, "service": s, "metric": m, "value": v}) for (s, m), v in series.items()]
    return pd.concat(frames, ignore_index=True), labels


def synthetic_costs(days: int = 90, seed: int = 11, end: datetime | None = None):
    rng = np.random.default_rng(seed)
    end = (end or datetime.now(UTC)).date()
    dates = pd.date_range(end=end, periods=days, freq="D")
    weekday = dates.weekday.to_numpy()
    growth = np.linspace(1.0, 1.15, days)
    base = {
        "Amazon EC2": 52, "Amazon RDS": 31, "AWS Lambda": 6, "Amazon S3": 9,
        "EC2 - Other (NAT Gateway)": 7, "Amazon CloudWatch": 4, "Amazon Bedrock": 3,
    }
    rows = []
    for svc, b in base.items():
        weekly = np.where(weekday >= 5, 0.85, 1.0) if svc in ("Amazon EC2", "AWS Lambda") else 1.0
        cost = b * growth * weekly * (1 + rng.normal(0, 0.03, days))
        if svc == "EC2 - Other (NAT Gateway)":
            cost[days - 30:days - 26] *= 4.5  # data-processing spike (e.g. traffic routed via NAT)
        if svc == "Amazon S3":
            cost[days - 15] *= 3.0  # one-off bulk request spike
        rows.append(pd.DataFrame({"date": dates, "service": svc, "cost": cost.round(2)}))
    return pd.concat(rows, ignore_index=True)


# ----------------------------------------------------------------- AWS
def aws_metrics(settings: Settings) -> pd.DataFrame:
    """Fetch the metrics listed in metrics.yaml from CloudWatch (1-hour resolution)."""
    import boto3

    cfg = yaml.safe_load(settings.metrics_config.read_text())
    cw = boto3.client("cloudwatch", region_name=settings.aws_region)
    queries, keys = [], {}
    for i, m in enumerate(cfg["metrics"]):
        qid = f"m{i}"
        keys[qid] = (m["service"], m["name"], float(m.get("scale", 1)))
        queries.append({
            "Id": qid,
            "MetricStat": {
                "Metric": {"Namespace": m["namespace"], "MetricName": m["metric"],
                           "Dimensions": [{"Name": k, "Value": v} for k, v in m.get("dimensions", {}).items()]},
                "Period": 3600, "Stat": m.get("stat", "Average"),
            },
        })
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(days=settings.lookback_days)
    rows = []
    for i in range(0, len(queries), 500):  # API limit: 500 queries per call
        token = None
        while True:
            kw = {"MetricDataQueries": queries[i:i + 500], "StartTime": start, "EndTime": end}
            if token:
                kw["NextToken"] = token
            resp = cw.get_metric_data(**kw)
            for r in resp["MetricDataResults"]:
                svc, name, scale = keys[r["Id"]]
                rows += [(t.replace(tzinfo=None), svc, name, v * scale)
                         for t, v in zip(r["Timestamps"], r["Values"], strict=True)]
            token = resp.get("NextToken")
            if not token:
                break
    df = pd.DataFrame(rows, columns=["timestamp", "service", "metric", "value"])
    return df.sort_values("timestamp").reset_index(drop=True)


def aws_costs(settings: Settings) -> pd.DataFrame:
    """Daily unblended cost per AWS service from Cost Explorer (note: ~$0.01 per API request)."""
    import boto3

    ce = boto3.client("ce", region_name="us-east-1")  # Cost Explorer is a global endpoint
    end = datetime.now(UTC).date()
    start = end - timedelta(days=settings.cost_lookback_days)
    rows, token = [], None
    while True:
        kw = {"TimePeriod": {"Start": start.isoformat(), "End": end.isoformat()}, "Granularity": "DAILY",
              "Metrics": ["UnblendedCost"], "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}]}
        if token:
            kw["NextPageToken"] = token
        resp = ce.get_cost_and_usage(**kw)
        for day in resp["ResultsByTime"]:
            for g in day["Groups"]:
                rows.append((day["TimePeriod"]["Start"], g["Keys"][0], float(g["Metrics"]["UnblendedCost"]["Amount"])))
        token = resp.get("NextPageToken")
        if not token:
            break
    df = pd.DataFrame(rows, columns=["date", "service", "cost"])
    df["date"] = pd.to_datetime(df["date"])
    return df


@dataclass
class Dataset:
    metrics: pd.DataFrame
    costs: pd.DataFrame
    service_types: dict[str, str] = field(default_factory=dict)
    labels: list[LabelledIncident] = field(default_factory=list)  # only known for synthetic data


def load_data(settings: Settings) -> Dataset:
    if settings.data_source == "aws":
        cfg = yaml.safe_load(settings.metrics_config.read_text())
        return Dataset(aws_metrics(settings), aws_costs(settings), cfg.get("service_types", {}))
    metrics, labels = synthetic_metrics(settings.lookback_days)
    return Dataset(metrics, synthetic_costs(settings.cost_lookback_days), SYNTHETIC_SERVICE_TYPES, labels)
