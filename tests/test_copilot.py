import pandas as pd
import pytest

from copilot.anomaly import detect_incidents, evaluate
from copilot.config import ROOT
from copilot.cost import cost_anomalies, month_forecast, week_over_week
from copilot.data import SYNTHETIC_SERVICE_TYPES, synthetic_costs, synthetic_metrics
from copilot.llm import FakeProvider
from copilot.rag import RunbookIndex, explain, split_runbooks


@pytest.fixture(scope="module")
def dataset():
    return synthetic_metrics(30, seed=3)


def test_detector_finds_every_injected_incident(dataset):
    metrics, labels = dataset
    incidents, scored = detect_incidents(metrics, 5.0, SYNTHETIC_SERVICE_TYPES)
    result = evaluate(incidents, labels)
    assert result["recall"] == 1.0
    assert result["precision"] >= 0.8
    assert {"baseline", "z", "flag"} <= set(scored.columns)


def test_isolation_forest_catches_subtle_multivariate_incident():
    """The slow-burn DB incident is only moderately elevated on each metric."""
    found_z, found_ensemble = 0, 0
    for seed in range(1, 11):
        metrics, labels = synthetic_metrics(30, seed=seed)
        subtle = [lab for lab in labels if lab.kind.startswith("slow-burn")]
        for use_forest in (False, True):
            inc, _ = detect_incidents(metrics, 5.0, use_isolation_forest=use_forest)
            hit = evaluate(inc, subtle)["recall"] == 1.0
            if use_forest:
                found_ensemble += hit
            else:
                found_z += hit
    assert found_ensemble > found_z


def test_quiet_data_has_no_incidents():
    metrics, labels = synthetic_metrics(30, seed=1)
    labelled = {(lab.service, t) for lab in labels for t in pd.date_range(lab.start, lab.end, freq="h")}
    keep = [(s, t) not in labelled for s, t in zip(metrics["service"], metrics["timestamp"], strict=True)]
    # drop the injected windows entirely -> nothing should be flagged by the single-metric test
    quiet = metrics[keep]
    incidents, _ = detect_incidents(quiet, 5.0, use_isolation_forest=False)
    assert len(incidents) <= 1


def test_cost_analytics():
    costs = synthetic_costs(90)
    spikes = cost_anomalies(costs)
    services = {a.service for a in spikes}
    assert services == {"EC2 - Other (NAT Gateway)", "Amazon S3"}
    f = month_forecast(costs)
    assert f["forecast_month_end"] >= f["month_to_date"] > 0
    assert len(week_over_week(costs)) == costs["service"].nunique()


def test_runbook_retrieval_and_explanation():
    chunks = split_runbooks(ROOT / "knowledge" / "runbooks")
    assert len(chunks) >= 30 and all(c.section for c in chunks)
    provider = FakeProvider()
    index = RunbookIndex(provider, ROOT / "knowledge" / "runbooks")
    top = index.search("AWS Lambda function: high Lambda throttles, function duration", k=1)[0]
    assert top.chunk.source == "lambda-throttling.md"
    answer, hits = explain("NAT gateway data processing cost spike", index, provider, k=3)
    assert answer and len(hits) == 3
