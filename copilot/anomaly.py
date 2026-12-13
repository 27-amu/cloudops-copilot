"""Metric anomaly detection and incident grouping.

Two detectors run together:
1. Seasonal robust z-score per metric. Each hour is compared with the median of the
   same hour over the previous 7 days, scaled by the MAD of the residuals.
   This handles daily traffic patterns and is not fooled by the outliers it is looking for.
2. IsolationForest per service over all of that service's z-scores. It catches
   combinations of moderate deviations that no single metric flags on its own.

Anomalous hours are merged into incidents, ranked by severity and described in
plain text for the RAG step.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd
from sklearn.ensemble import IsolationForest

from copilot.data import HIGHER_IS_WORSE, LabelledIncident

SEASON_DAYS = 7
MULTI_Z = 2.5  # per-metric level that counts as "moderately elevated" for the multivariate detector
# Noise floors for sparse or count metrics, so that e.g. 1 throttle doesn't look like 1000 sigma.
MIN_SCALE = {"throttles": 2.0, "5xx_count": 2.0, "error_rate_pct": 0.2}

METRIC_WORDS = {
    "cpu_pct": "CPU utilization",
    "latency_p95_ms": "p95 response latency",
    "error_rate_pct": "5xx error rate",
    "5xx_count": "5xx errors",
    "db_connections": "database connections",
    "read_latency_ms": "database read latency",
    "throttles": "Lambda throttles",
    "duration_ms": "function duration",
    "requests": "request count",
    "invocations": "invocations",
}


@dataclass
class MetricEvidence:
    metric: str
    peak: float
    baseline: float
    z: float


@dataclass
class Incident:
    service: str
    start: pd.Timestamp
    end: pd.Timestamp
    severity: str
    max_z: float
    evidence: list[MetricEvidence] = field(default_factory=list)
    service_type: str = ""

    @property
    def duration_h(self) -> int:
        return int((self.end - self.start) / pd.Timedelta(hours=1)) + 1

    @property
    def id(self) -> str:
        return f"{self.service}@{self.start:%Y-%m-%d %H:%M}"

    def search_query(self) -> str:
        """Short, number-free text for retrieval. Numbers add noise to embeddings."""
        metrics = ", ".join(METRIC_WORDS.get(e.metric, e.metric.replace("_", " ")) for e in self.evidence)
        return f"{self.service_type or self.service}: high {metrics}"

    def describe(self) -> str:
        parts = [
            f"{e.metric} reached {e.peak:,.1f} vs a normal {e.baseline:,.1f} ({e.z:+.1f} sigma)"
            for e in self.evidence
        ]
        kind = f" ({self.service_type})" if self.service_type else ""
        return (f"{self.severity.upper()} incident on {self.service}{kind} for {self.duration_h}h "
                f"starting {self.start:%Y-%m-%d %H:%M} UTC: " + "; ".join(parts) + ".")


def seasonal_zscores(metrics: pd.DataFrame) -> pd.DataFrame:
    """Add baseline, residual and z columns to the long-format metrics frame."""
    out = []
    for (service, metric), g in metrics.groupby(["service", "metric"], sort=False):
        s = g.set_index("timestamp")["value"].asfreq("h")
        lagged = pd.concat([s.shift(24 * d) for d in range(1, SEASON_DAYS + 1)], axis=1)
        baseline = lagged.median(axis=1, skipna=True)
        resid = s - baseline
        med = resid.median()
        mad = (resid - med).abs().median()
        scale = max(1.4826 * mad, MIN_SCALE.get(metric, 1e-6))
        z = (resid - med) / scale
        out.append(pd.DataFrame({"timestamp": s.index, "service": service, "metric": metric,
                                 "value": s.values, "baseline": baseline.values, "z": z.values}))
    return pd.concat(out, ignore_index=True)


def detect_incidents(
    metrics: pd.DataFrame,
    z_threshold: float = 5.0,
    service_types: dict[str, str] | None = None,
    use_isolation_forest: bool = True,
    max_gap_h: int = 2,
) -> tuple[list[Incident], pd.DataFrame]:
    scored = seasonal_zscores(metrics).dropna(subset=["z"])
    scored["badness"] = [
        v if m in HIGHER_IS_WORSE else abs(v) for v, m in zip(scored["z"], scored["metric"], strict=True)
    ]
    scored["flag"] = scored["badness"] >= z_threshold

    if use_isolation_forest:
        for service, g in scored.groupby("service"):
            wide = g.pivot_table(index="timestamp", columns="metric", values="z").fillna(0)
            if len(wide) < 100:
                continue
            forest = IsolationForest(n_estimators=200, contamination=0.01, random_state=0).fit(wide)
            outliers = wide[forest.predict(wide) == -1]
            # Keep forest outliers where at least two metrics are moderately elevated at the same time:
            # the multivariate pattern the single-metric test can't see. This cuts false positives.
            g_bad = g.pivot_table(index="timestamp", columns="metric", values="badness").reindex(outliers.index)
            confirmed = g_bad.index[(g_bad >= MULTI_Z).sum(axis=1) >= 2]
            mask = (scored["service"] == service) & scored["timestamp"].isin(confirmed)
            scored.loc[mask, "flag"] = True

    incidents: list[Incident] = []
    for service, g in scored[scored["flag"]].groupby("service"):
        hours = sorted(g["timestamp"].unique())
        groups, current = [], [hours[0]]
        for t in hours[1:]:
            if (t - current[-1]) <= pd.Timedelta(hours=max_gap_h):
                current.append(t)
            else:
                groups.append(current)
                current = [t]
        groups.append(current)

        for grp in groups:
            start, end = pd.Timestamp(grp[0]), pd.Timestamp(grp[-1])
            window = scored[(scored["service"] == service) & scored["timestamp"].between(start, end)]
            evidence = []
            for metric, w in window.groupby("metric"):
                peak_row = w.loc[w["badness"].idxmax()]
                if peak_row["badness"] >= MULTI_Z:
                    evidence.append(MetricEvidence(metric, float(peak_row["value"]),
                                                   float(peak_row["baseline"]), float(peak_row["z"])))
            if not evidence:
                continue
            evidence.sort(key=lambda e: -abs(e.z))
            max_z = abs(evidence[0].z)
            duration = len(pd.date_range(start, end, freq="h"))
            severity = "critical" if max_z >= 15 or (duration >= 3 and len(evidence) >= 2) else (
                "high" if max_z >= 8 or duration >= 2 else "medium")
            incidents.append(Incident(service, start, end, severity, round(max_z, 1), evidence,
                                      (service_types or {}).get(service, "")))

    order = {"critical": 0, "high": 1, "medium": 2}
    incidents.sort(key=lambda i: (order[i.severity], -i.max_z))
    return incidents, scored


def evaluate(incidents: list[Incident], labels: list[LabelledIncident], tolerance_h: int = 1) -> dict:
    """Event-level precision / recall: a detection counts if it overlaps a labelled incident."""
    tol = pd.Timedelta(hours=tolerance_h)

    def overlaps(i: Incident, lab: LabelledIncident) -> bool:
        return i.service == lab.service and i.start <= lab.end + tol and i.end >= lab.start - tol

    tp_det = sum(any(overlaps(i, lab) for lab in labels) for i in incidents)
    found = sum(any(overlaps(i, lab) for i in incidents) for lab in labels)
    precision = tp_det / len(incidents) if incidents else 0.0
    recall = found / len(labels) if labels else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"detected": len(incidents), "labelled": len(labels), "true_positives": tp_det,
            "precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3)}


def describe_all(incidents: list[Incident]) -> str:
    return "\n".join(f"- {i.describe()}" for i in incidents) or "No active incidents."

