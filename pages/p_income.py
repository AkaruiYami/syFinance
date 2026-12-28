from datetime import date, datetime

import altair as alt
import pandas as pd
import streamlit as st

from components.budget_view import history_filter_with_cycles
from models.income import Income
from utils import config
from utils.auth import require_login
from utils.data_io import export_model_csv
from utils.budget import records_in

require_login()

st.set_page_config(page_title=config.APP_NAME, layout="wide")

st.title("Income")
st.markdown("Record the money you receive here.")
st.divider()

# Income entry form
with st.form("add_income", clear_on_submit=True):
    income_date = st.date_input("Date", value=date.today())
    amount = st.number_input(f"Amount ({config.CURRENCY})", min_value=0.0, step=0.10)
    description = st.text_area("Description")
    submitted = st.form_submit_button("Add Income")

if submitted:
    if amount <= 0:
        st.warning("Amount must be greater than zero.")
    elif not description.strip():
        st.warning("Please add a description.")
    else:
        new_income = Income.new(
            date=income_date,
            amount=float(amount),
            description=str(description),
            user=int(st.session_state.user_id),
        )
        new_income.save()
        st.success("Income recorded successfully!")

st.divider()
st.subheader("Income History")

incomes = (
    Income.objects().filter(user_id=int(st.session_state.user_id)).all(order_by="date")
)

if incomes:
    user_id = int(st.session_state.user_id)
    filtered_records, cycles = history_filter_with_cycles(
        [inc.to_dict() for inc in incomes],
        user_id,
        "income_history",
        range_for_payday=True,
    )

    st.subheader("Income Trend")
    frequencies = {"Daily": "D", "Weekly": "W-SUN", "Monthly": "M", "Yearly": "Y"}
    grouping = st.selectbox("View income by", list(frequencies), index=2)
    st.caption("Uses the selected records below, including scheduled income.")
    if filtered_records and cycles and grouping == "Monthly":
        st.caption(
            "Monthly bars represent payday cycles, including zero-income cycles."
        )
        trend = pd.DataFrame(
            [
                {
                    "period": cycle.label,
                    "cycle_start": cycle.start.strftime("%d %b %Y"),
                    "amount": sum(
                        float(r["amount"]) for r in records_in(filtered_records, cycle)
                    ),
                }
                for cycle in cycles
            ]
        )
        chart = (
            alt.Chart(trend)
            .mark_bar()
            .encode(
                x=alt.X(
                    "cycle_start:N",
                    sort=trend["cycle_start"].tolist(),
                    title="Payday cycle start",
                    axis=alt.Axis(labelAngle=-35),
                ),
                y=alt.Y("amount:Q", title="Income"),
                tooltip=[
                    alt.Tooltip("period:N", title="Payday cycle"),
                    alt.Tooltip("amount:Q", format=".2f", title="Income"),
                ],
            )
        )
        st.altair_chart(chart, width="stretch")
    elif filtered_records:
        chart_data = pd.DataFrame(filtered_records, columns=["date", "amount"])
        chart_data["period"] = (
            pd.to_datetime(chart_data.pop("date"))
            .dt.to_period(frequencies[grouping])
            .astype(str)
        )
        trend = chart_data.groupby("period", as_index=False)["amount"].sum()
        st.bar_chart(trend, x="period", y="amount", width="stretch")
    else:
        st.info("No income matches the selected filters.")

    st.divider()
    st.subheader("Selected Income Records")
    df_display = pd.DataFrame(
        filtered_records, columns=["id", "date", "amount", "description"]
    )
    df_display["date"] = pd.to_datetime(df_display["date"])
    df_display.set_index("id", inplace=True)
    # Format for display
    df_display["amount"] = df_display["amount"].apply(config.fmt)
    df_display["date"] = df_display["date"].dt.date
    st.dataframe(df_display[["date", "amount", "description"]])

    st.divider()
    st.subheader("Export Data")
    csv_data = export_model_csv(Income, int(st.session_state.user_id))
    st.download_button(
        label="Download Income CSV",
        data=csv_data,
        file_name=f"income_{datetime.now().strftime('%Y%m%d')}.csv",
        mime="text/csv",
    )

    st.divider()
    st.subheader("Selected Records Summary")
    total_income = sum(float(record["amount"]) for record in filtered_records)
    st.metric("Income in selected records", config.fmt(total_income))

else:
    st.info("No income recorded yet.")
