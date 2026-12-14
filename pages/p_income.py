from datetime import date, datetime

import pandas as pd
import streamlit as st

from components.budget_view import history_filter
from models.income import Income
from utils import config
from utils.auth import require_login
from utils.data_io import export_model_csv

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
    # Convert to DataFrame
    df = pd.DataFrame([inc.to_dict() for inc in incomes])
    df["date"] = pd.to_datetime(df["date"])

    # --- Monthly Summary ---
    df["month"] = df["date"].dt.to_period("M")

    monthly_income = df.groupby("month")["amount"].sum().to_frame()

    # Include the present and all recorded months, even future entries.
    current_month = pd.Period(pd.Timestamp.today(), freq="M")

    all_months = pd.period_range(
        start=monthly_income.index.min(), end=max(current_month, monthly_income.index.max()), freq="M"
    )

    monthly_income = (
        monthly_income.reindex(all_months, fill_value=0)
        .reset_index()
        .rename(columns={"index": "month"})
    )

    monthly_income["month"] = monthly_income["month"].astype(str)

    df.set_index("id", inplace=True)

    # --- Chart ---
    st.subheader("Monthly Income Trend")
    st.line_chart(
        data=monthly_income,
        x="month",
        y="amount",
        width="stretch",
    )

    st.divider()
    st.subheader("All Income Records")

    filtered_records = history_filter(
        [inc.to_dict() for inc in incomes],
        int(st.session_state.user_id),
        "income_history",
    )
    df_display = pd.DataFrame(
        filtered_records, columns=["id", "date", "amount", "description"]
    )
    df_display["date"] = pd.to_datetime(df_display["date"])
    df_display.set_index("id", inplace=True)
    # Format for display
    df_display["amount"] = df_display["amount"].apply(config.fmt)
    df_display["date"] = df_display["date"].dt.date
    # paginated_table(df_display, to_display=["date", "amount", "description"])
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
