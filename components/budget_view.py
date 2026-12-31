"""Shared reporting controls and budget metrics for Streamlit pages."""

from datetime import date, timedelta

import streamlit as st

from utils import config
from utils.budget import (
    Period,
    as_date,
    available_periods,
    load_policies,
    period_for,
    records_in,
    summarize,
)


def select_payday_range(user_id, records, key, policies):
    current = period_for(date.today(), "Payday cycle", policies)
    record_years = [
        period_for(as_date(record["date"]), "Payday cycle", policies).start.year
        for record in records
    ]
    years = list(
        range(
            min([current.start.year] + record_years),
            max([current.start.year] + record_years) + 1,
        )
    )

    # Include every cycle starting in the available years, even if no income
    # was recorded in it. A December cycle can extend into January.
    cycle = period_for(date(years[0], 1, 1), "Payday cycle", policies)
    periods = []
    while cycle.start.year <= years[-1]:
        if cycle.start.year >= years[0]:
            periods.append(cycle)
        cycle = period_for(cycle.end, "Payday cycle", policies)

    scope = st.selectbox(
        "Cycle filter",
        ["Cycle year", "Custom cycle range"],
        key=f"{key}_cycle_filter_{user_id}",
    )
    if scope == "Cycle year":
        year = st.selectbox(
            "Cycle year",
            years,
            index=years.index(current.start.year),
            key=f"{key}_cycle_year_{user_id}",
        )
        selected = [p for p in periods if p.start.year == year]
        st.caption("Cycles are grouped by the year in which they start.")
    else:
        year_start = next(p for p in periods if p.start.year == current.start.year)
        start = st.selectbox(
            "Start cycle",
            periods,
            index=periods.index(year_start),
            format_func=lambda p: p.label,
            key=f"{key}_start_cycle_{user_id}",
        )
        ends = periods[periods.index(start) :]
        year_ends = [p for p in ends if p.start.year == start.start.year]
        end = st.selectbox(
            "End cycle",
            ends,
            index=ends.index(year_ends[-1]),
            format_func=lambda p: p.label,
            key=f"{key}_end_cycle_{user_id}_{start.start.isoformat()}",
        )
        selected = periods[periods.index(start) : periods.index(end) + 1]
    span = Period(selected[0].start, selected[-1].end)
    st.caption(span.label)
    return span, selected


def select_period(user_id, records, key, include_all=False, range_for_payday=False):
    policies = load_policies(user_id)
    if not policies:
        st.info("Set your payday and savings target in Budget Settings to use cycles.")
    modes = ["Payday cycle", "Calendar month"] if policies else ["Calendar month"]
    if include_all:
        modes = ["All dates"] + modes
    mode = st.selectbox("Reporting view", modes, key=f"{key}_view_{user_id}")
    if mode == "All dates":
        return mode, None, policies, []
    if range_for_payday and mode == "Payday cycle":
        span, selected = select_payday_range(user_id, records, key, policies)
        return mode, span, policies, selected
    periods = available_periods(records, mode, policies)
    period = st.selectbox(
        "Period",
        list(reversed(periods)),
        format_func=lambda p: p.label,
        key=f"{key}_period_{mode}_{user_id}",
    )
    st.caption(period.label)
    return mode, period, policies, periods


def show_spending_comparison(spending, previous_spending, unit):
    """Keep the sign before the currency so Streamlit can infer the direction."""
    change = round(spending - previous_spending, 2)
    delta = config.fmt(abs(change))
    if change < 0:
        delta = f"-{delta}"
    st.metric(
        f"Spending versus previous {unit}",
        config.fmt(spending),
        delta=delta if change else None,
        delta_color="inverse",
    )
    if not change:
        st.caption(f"No change ({delta})")


def show_metrics(incomes, expenses, period):
    values = summarize(incomes, expenses, period)
    completed = values["completed"]
    cols = st.columns(3)
    cols[0].metric("Recorded income", config.fmt(values["income"]))
    cols[1].metric("Spending", config.fmt(values["spending"]))
    cols[2].metric(
        "Net surplus / deficit" if completed else "Remaining balance",
        config.fmt(values["balance"]),
    )
    if not completed:
        st.caption(f"Day {values['elapsed']} of {period.days}; actuals through today.")
    if period.savings_percent is not None:
        st.caption(
            f"Savings target: {period.savings_percent:g}% of recorded income. "
            "This is a planned reserve, not a savings transfer. Budgets do not carry over."
        )
        if values["income"] <= 0:
            st.info(
                "Awaiting income. Spending is recorded; budget guidance needs income."
            )
        else:
            cols = st.columns(3)
            cols[0].metric("Savings target", config.fmt(values["target"]))
            cols[1].metric("Spendable remaining", config.fmt(values["spendable"]))
            if completed:
                met = values["balance"] >= values["target"]
                cols[2].metric("Savings target result", "Met" if met else "Not met")
            elif values["spendable"] < 0:
                cols[2].metric("Over budget", config.fmt(-values["spendable"]))
            else:
                cols[2].metric("Daily allowance", config.fmt(values["daily_allowance"]))
    return values


def history_filter(records, user_id, key):
    return history_filter_with_cycles(records, user_id, key)[0]


def history_filter_with_cycles(records, user_id, key, range_for_payday=False):
    mode, period, _, periods = select_period(
        user_id, records, key, include_all=True, range_for_payday=range_for_payday
    )
    filtered = records
    if period:
        # History includes scheduled records; dashboard actuals exclude future dates.
        filtered = records_in(records, period)
    query = st.text_input("Search descriptions", key=f"{key}_search").strip().lower()
    if query:
        filtered = [
            r for r in filtered if query in (r.get("description") or "").lower()
        ]
    if mode == "All dates":
        dates = [date.fromisoformat(str(r["date"])[:10]) for r in records]
        if dates:
            chosen = st.date_input(
                "Date range", value=(min(dates), max(dates)), key=f"{key}_dates"
            )
            if isinstance(chosen, tuple) and len(chosen) == 2:
                filtered = records_in(
                    filtered, Period(chosen[0], chosen[1] + timedelta(days=1))
                )
    cycles = periods if range_for_payday and mode == "Payday cycle" else []
    return filtered, cycles
