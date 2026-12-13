# CloudOps Copilot: AI anomaly detection and RAG incident analysis for AWS

**🚀 Live demo: [amit-cloudops-copilot.streamlit.app](https://amit-cloudops-copilot.streamlit.app)** 
Free hosted demo on synthetic data with Groq for the AI analysis.

<details><summary>Run the demo yourself</summary>

Deploy `app/dashboard.py` on [Streamlit Community Cloud](https://share.streamlit.io) (Python 3.12) and add a free [Groq API key](https://console.groq.com/keys) to the app's secrets:

```toml
GROQ_API_KEY = "gsk_..."
```
Locally: `GROQ_API_KEY=gsk_... streamlit run app/dashboard.py`. Without a key the demo runs in an offline mode.
</details>

An AIOps dashboard that watches **CloudWatch metrics** and **AWS Cost Explorer** spend for you:

1. It finds incidents with a **seasonal robust z-score + IsolationForest** ensemble.
2. It finds cost spikes and forecasts month-end spend.
3. It **retrieves the right runbook sections from a FAISS index** and asks an LLM (Amazon Bedrock or local Ollama) for a cited root-cause analysis and fix plan.

It runs on **ECS Fargate**, with an hourly **EventBridge Scheduler** scan that sends alerts through **SNS**. All of it is deployed with **Terraform**.

```
 CloudWatch GetMetricData ─┐                       ┌─► Streamlit dashboard (ECS Fargate service)
                           ├─► pandas ─► detectors ┤
 Cost Explorer (daily) ────┘   (seasonal z-score,  └─► hourly scan (EventBridge -> ECS task) ─► SNS email
                                IsolationForest,              │
                                cost z-score)                 ▼
                                                incident text ─► FAISS runbook search ─► Bedrock LLM
                                                                   (7 runbooks, 35 sections)   └► cited analysis
```

## What it does

| | |
|---|---|
| **Metric anomalies** | Compares each hour with the median of the same hour over the previous 7 days, scaled by the MAD of the residuals. Daily traffic cycles don't cause false alarms, and the outliers don't distort the baseline. An IsolationForest over each service's z-scores catches *multivariate* "slow-burn" incidents where every metric is only moderately elevated. |
| **Incidents** | Anomalous hours are merged into incidents with a severity, the metrics involved, their peak value vs. normal and their sigma, plus charts with the baseline and the anomalies highlighted. |
| **Cost analytics** | Per-service daily spend anomalies (robust z-score against a trailing 14-day median), week-over-week change drivers, and month-to-date spend with a run-rate forecast. |
| **RAG incident analysis** | The incident becomes a short search query. FAISS returns the top runbook sections, and the LLM writes *cause / checks / fix / prevention* with citations. A chat tab answers questions using the live monitoring state plus the runbooks. |
| **Alerting** | `python -m copilot.cli scan` runs hourly on Fargate and publishes new incidents and cost spikes, with the AI analysis, to an SNS topic (email). |
| **Measured** | The synthetic data has labelled injected incidents, so detection quality is measurable. See below. |

## Detector benchmark

```bash
python -m copilot.cli evaluate --runs 20
```

This runs 20 synthetic 30-day datasets with 5 injected incidents each (bad deploy, DB connection exhaustion, Lambda throttling, CPU saturation, and a subtle multi-metric DB slowdown). Result on the reference run:

| Detector | Precision | Recall | F1 |
|---|---|---|---|
| Seasonal z-score only | 1.00 | 0.90 | 0.947 |
| z-score + IsolationForest (default) | 0.99 | **1.00** | **0.995** |

The single-metric test misses the subtle slowdown. The multivariate detector catches it at almost no cost in precision. These numbers are on synthetic data, so expect different numbers on real metrics, and tune `Z_THRESHOLD`.

## Run locally

```bash
pip install -r requirements-dev.txt
ollama pull llama3.1:8b && ollama pull nomic-embed-text     # free local LLM (https://ollama.com)
streamlit run app/dashboard.py                              # http://localhost:8501 (synthetic data)

LLM_PROVIDER=fake streamlit run app/dashboard.py            # no LLM at all, for a quick look
python -m copilot.cli scan --hours 720 --no-llm             # CLI scan over the whole synthetic window
```

### Use your real AWS account

Edit `metrics.yaml` with your Auto Scaling group, ALB, RDS and Lambda names, then:

```bash
DATA_SOURCE=aws LLM_PROVIDER=bedrock AWS_REGION=us-east-1 streamlit run app/dashboard.py
```

You need `cloudwatch:GetMetricData`, `ce:GetCostAndUsage` and `bedrock:InvokeModel` permissions. Cost Explorer charges about $0.01 per API request, and the dashboard caches results for 15 minutes.

## Deploy on AWS (ECS Fargate)

```bash
./deploy.sh you@example.com     # builds the image, pushes to ECR, applies Terraform; confirm the SNS email
```

Terraform creates the following:

- ECR repository
- ECS cluster with Container Insights
- Fargate dashboard service, reachable only from your IP
- Hourly EventBridge Scheduler scan task
- SNS topic and email subscription
- CloudWatch log group
- Least-privilege IAM roles: read metrics and costs, invoke Bedrock, publish to that one topic

Tear down with `terraform -chdir=infra destroy`.

## Tests

```bash
pytest -q     # detector recall/precision, multivariate vs single-metric, cost anomalies, retrieval
```

## Layout

```
copilot/
  data.py      synthetic generator with labelled incidents, CloudWatch + Cost Explorer fetchers
  anomaly.py   seasonal robust z-score, IsolationForest, incident grouping, evaluation
  cost.py      cost anomalies, week-over-week drivers, month-end forecast
  rag.py       runbook chunking, FAISS index with embedding cache, incident analysis and Q&A prompts
  llm.py       Bedrock / Ollama / fake providers
  cli.py       scan (+SNS alert) and evaluate commands
app/dashboard.py    Streamlit UI
knowledge/runbooks/ 7 AWS runbooks (ALB 5xx, EC2 CPU, RDS connections, slow queries, Lambda throttling, NAT and S3 cost)
infra/              Terraform for ECS Fargate, ECR, EventBridge Scheduler, SNS, IAM
```
