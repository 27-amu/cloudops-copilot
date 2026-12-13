"""Cost analytics: spend anomalies, week-over-week drivers and a month-end forecast."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class CostAnomaly:
    date: pd.Timestamp
    service: str
    cost: float
    expected: float
    z: float

    @property
    def extra(self) -> float:
        return self.cost - self.expected

    def describe(self) -> str:
        return (f"Cost spike on {self.date:%Y-%m-%d}: {self.service} cost ${self.cost:,.2f} vs an expected "
                f"${self.expected:,.2f} (+${self.extra:,.2f}, {self.z:+.1f} sigma).")


def cost_anomalies(costs: pd.DataFrame, z_threshold: float = 4.0, min_delta: float = 5.0,
                   window: int = 14) -> list[CostAnomaly]:
    """Flag days where a service costs far more than its trailing median (robust z-score)."""
    found = []
    for service, g in costs.groupby("service"):
        s = g.set_index("date")["cost"].asfreq("D").fillna(0)
        med = s.shift(1).rolling(window, min_periods=7).median()
        mad = (s.shift(1) - med).abs().rolling(window, min_periods=7).median()
        scale = (1.4826 * mad).clip(lower=0.05 * med.abs() + 0.01)  # floor: 5% of normal spend
        z = (s - med) / scale
        hits = (z >= z_threshold) & ((s - med) >= min_delta)
        for d in s.index[hits.fillna(False)]:
            found.append(CostAnomaly(d, service, float(s[d]), float(med[d]), float(z[d])))
    return sorted(found, key=lambda a: a.date, reverse=True)


def week_over_week(costs: pd.DataFrame) -> pd.DataFrame:
    """Spend per service in the last 7 days vs the 7 days before, sorted by absolute change."""
    end = costs["date"].max()
    last = costs[costs["date"] > end - pd.Timedelta(days=7)].groupby("service")["cost"].sum()
    prev = costs[(costs["date"] <= end - pd.Timedelta(days=7)) &
                 (costs["date"] > end - pd.Timedelta(days=14))].groupby("service")["cost"].sum()
    df = pd.DataFrame({"last_7d": last, "prev_7d": prev}).fillna(0)
    df["change"] = df["last_7d"] - df["prev_7d"]
    df["change_pct"] = (100 * df["change"] / df["prev_7d"].where(df["prev_7d"] > 0)).round(1)
    return df.reindex(df["change"].abs().sort_values(ascending=False).index).round(2)


def month_forecast(costs: pd.DataFrame) -> dict:
    """Month-to-date spend and a simple run-rate forecast (average of the last 7 days)."""
    daily = costs.groupby("date")["cost"].sum().sort_index()
    last_day = daily.index.max()
    month_start = last_day.replace(day=1)
    mtd = float(daily[daily.index >= month_start].sum())
    run_rate = float(daily.tail(7).mean())
    days_in_month = (month_start + pd.offsets.MonthEnd(1)).day
    remaining = days_in_month - last_day.day
    prev_month_start = (month_start - pd.Timedelta(days=1)).replace(day=1)
    prev_total = float(daily[(daily.index >= prev_month_start) & (daily.index < month_start)].sum())
    return {
        "month_to_date": round(mtd, 2),
        "daily_run_rate": round(run_rate, 2),
        "forecast_month_end": round(mtd + run_rate * remaining, 2),
        "previous_month_total": round(prev_total, 2),
    }


def describe_costs(costs: pd.DataFrame, anomalies: list[CostAnomaly]) -> str:
    f = month_forecast(costs)
    wow = week_over_week(costs).head(3)
    lines = [
        f"Month-to-date spend ${f['month_to_date']:,.2f}; forecast month-end ${f['forecast_month_end']:,.2f} "
        f"(previous month ${f['previous_month_total']:,.2f}).",
        "Biggest week-over-week changes: " + "; ".join(
            f"{svc} {row.change:+,.2f} USD" for svc, row in wow.iterrows()) + ".",
    ]
    lines += [a.describe() for a in anomalies[:5]]
    return "\n".join(lines)
