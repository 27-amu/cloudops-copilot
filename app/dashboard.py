"""CloudOps Copilot dashboard (Streamlit).

Tabs: incidents detected in CloudWatch metrics, cost analytics, and a RAG chat over runbooks.
Run:  streamlit run app/dashboard.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:  # Streamlit Community Cloud: secrets -> environment variables
    for _k, _v in st.secrets.items():
        if isinstance(_v, str):
            os.environ.setdefault(_k, _v)
except Exception:  # no secrets file when running locally
    pass


def _pick_provider() -> str:
    """Groq if a key is set, local Ollama if it is running, otherwise offline (canned) mode."""
    if os.environ.get("GROQ_API_KEY"):
        return "groq"
    try:
        import requests

        requests.get(os.environ.get("OLLAMA_URL", "http://localhost:11434"), timeout=0.5)
        return "ollama"
    except Exception:
        return "fake"


os.environ.setdefault("LLM_PROVIDER", _pick_provider())

from copilot.anomaly import describe_all, detect_incidents  # noqa: E402
from copilot.config import get_settings  # noqa: E402
from copilot.cost import cost_anomalies, describe_costs, month_forecast, week_over_week  # noqa: E402
from copilot.data import load_data  # noqa: E402
from copilot.llm import get_provider  # noqa: E402
from copilot.rag import RunbookIndex, ask, explain  # noqa: E402

st.set_page_config(page_title="CloudOps Copilot", page_icon="☁️", layout="wide")
settings = get_settings()


@st.cache_data(ttl=900, show_spinner="Loading metrics and costs...")
def get_data():
    return load_data(settings)


@st.cache_resource(show_spinner="Indexing runbooks...")
def get_rag():
    provider = get_provider(settings)
    return provider, RunbookIndex(provider, settings.runbooks_dir, settings.cache_dir)


data = get_data()
with st.sidebar:
    st.header("☁️ CloudOps Copilot")
    st.caption(f"Data source: **{settings.data_source}** · LLM: **{settings.llm_provider}**")
    if settings.llm_provider == "fake":
        st.warning("Offline mode: add `GROQ_API_KEY` in the app secrets for real AI analysis.")
    z = st.slider("Anomaly threshold (sigma)", 3.0, 10.0, settings.z_threshold, 0.5)
    use_forest = st.toggle("Multivariate detector (IsolationForest)", value=True)
    st.markdown("[Source code on GitHub](https://github.com/27-amu/cloudops-copilot)")
    if st.button("Refresh data"):
        get_data.clear()
        st.rerun()

incidents, scored = detect_incidents(data.metrics, z, data.service_types, use_isolation_forest=use_forest)
spikes = cost_anomalies(data.costs, settings.cost_z_threshold, settings.cost_min_delta)

tab_inc, tab_cost, tab_ask = st.tabs(["🚨 Incidents", "💰 Cost", "💬 Ask the copilot"])

# ---------------------------------------------------------------- incidents
with tab_inc:
    c1, c2, c3 = st.columns(3)
    c1.metric("Incidents", len(incidents))
    c2.metric("Critical", sum(i.severity == "critical" for i in incidents))
    c3.metric("Services monitored", data.metrics["service"].nunique())

    if not incidents:
        st.success("No anomalies detected in this window.")
    else:
        table = pd.DataFrame([{
            "severity": i.severity, "service": i.service, "start (UTC)": i.start, "hours": i.duration_h,
            "max sigma": i.max_z, "metrics": ", ".join(e.metric for e in i.evidence)} for i in incidents])
        st.dataframe(table, hide_index=True, width="stretch")

        pick = st.selectbox("Investigate incident", range(len(incidents)), format_func=lambda k: incidents[k].id)
        inc = incidents[pick]
        st.write(inc.describe())

        window = scored[(scored["service"] == inc.service) &
                        scored["timestamp"].between(inc.start - pd.Timedelta(days=2), inc.end + pd.Timedelta(days=1))]
        for metric in [e.metric for e in inc.evidence]:
            w = window[window["metric"] == metric]
            fig = go.Figure()
            fig.add_scatter(x=w["timestamp"], y=w["value"], name="actual", mode="lines")
            fig.add_scatter(x=w["timestamp"], y=w["baseline"], name="seasonal baseline",
                            mode="lines", line={"dash": "dot"})
            flagged = w[w["flag"]]
            fig.add_scatter(x=flagged["timestamp"], y=flagged["value"], name="anomaly", mode="markers",
                            marker={"size": 9, "color": "red"})
            fig.add_vrect(x0=inc.start, x1=inc.end + pd.Timedelta(hours=1), fillcolor="red", opacity=0.08,
                          line_width=0)
            fig.update_layout(title=f"{inc.service} · {metric}", height=280, margin={"t": 40, "b": 10})
            st.plotly_chart(fig, width="stretch")

        if st.button("🔎 Explain with runbooks (RAG)", type="primary"):
            provider, index = get_rag()
            with st.spinner("Retrieving runbooks and analysing..."):
                answer, hits = explain(inc.describe(), index, provider, settings.top_k, inc.search_query())
            st.markdown(answer)
            with st.expander("Sources"):
                for n, h in enumerate(hits, 1):
                    st.markdown(f"**[{n}] {h.chunk.title} - {h.chunk.section}** (score {h.score:.2f})")

    if data.labels:
        with st.expander("Detector accuracy on this synthetic dataset"):
            from copilot.anomaly import evaluate

            st.json(evaluate(incidents, data.labels))

# ---------------------------------------------------------------- cost
with tab_cost:
    f = month_forecast(data.costs)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Month to date", f"${f['month_to_date']:,.0f}")
    c2.metric("Forecast month-end", f"${f['forecast_month_end']:,.0f}",
              f"{f['forecast_month_end'] - f['previous_month_total']:+,.0f} vs last month", delta_color="inverse")
    c3.metric("Daily run rate", f"${f['daily_run_rate']:,.2f}")
    c4.metric("Cost anomalies", len(spikes))

    st.plotly_chart(px.area(data.costs, x="date", y="cost", color="service", title="Daily cost by service (USD)"),
                    width="stretch")
    left, right = st.columns(2)
    with left:
        st.subheader("Cost anomalies")
        if spikes:
            st.dataframe(pd.DataFrame([{"date": a.date.date(), "service": a.service, "cost": round(a.cost, 2),
                                        "expected": round(a.expected, 2), "extra": round(a.extra, 2)}
                                       for a in spikes]), hide_index=True, width="stretch")
        else:
            st.success("No cost anomalies.")
    with right:
        st.subheader("Week-over-week change")
        wow = week_over_week(data.costs).reset_index()
        st.plotly_chart(px.bar(wow, x="change", y="service", orientation="h"), width="stretch")

    if spikes and st.button("🔎 Explain the latest cost spike"):
        provider, index = get_rag()
        with st.spinner("Analysing..."):
            answer, _ = explain(spikes[0].describe(), index, provider, settings.top_k,
                                f"{spikes[0].service} cost spike")
        st.markdown(answer)

# ---------------------------------------------------------------- chat
with tab_ask:
    st.caption("Answers combine the current monitoring state (incidents + costs) with retrieved runbooks.")
    if "chat" not in st.session_state:
        st.session_state.chat = []
    for role, msg in st.session_state.chat:
        st.chat_message(role).markdown(msg)
    if q := st.chat_input("e.g. Why is our NAT Gateway bill so high and how do we fix it?"):
        st.chat_message("user").markdown(q)
        provider, index = get_rag()
        situation = "Incidents:\n" + describe_all(incidents[:8]) + "\n\nCosts:\n" + describe_costs(data.costs, spikes)
        with st.spinner("Thinking..."):
            answer, hits = ask(q, situation, index, provider, settings.top_k)
        answer += "\n\n*Sources: " + ", ".join(sorted({h.chunk.source for h in hits})) + "*"
        st.chat_message("assistant").markdown(answer)
        st.session_state.chat += [("user", q), ("assistant", answer)]

