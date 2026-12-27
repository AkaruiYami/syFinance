import sqlite3
import unittest
from datetime import date
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pyarrow as pa
from streamlit.testing.v1 import AppTest

from components import budget_view
from models.base import BaseModel
from models.income import Income
from models.wishlist import Wishlist
from utils import config
from utils.budget import available_periods, period_for, save_settings, summarize


class StreamlitWorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        db_path = str(Path(folder) / "finance.db")
        conn = sqlite3.connect(db_path, check_same_thread=False)
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        self.enterContext(patch.object(config, "DB_PATH", db_path))
        self.enterContext(patch.object(BaseModel, "_conn", conn, create=True))
        self.enterContext(patch.object(BaseModel, "_tables_created", set()))
        self.app = AppTest.from_file("main.py").run()
        self.assertFalse(self.app.exception)
        for control, value in zip(
            self.app.text_input, ["review-admin", "fictional-test", "fictional-test"]
        ):
            control.input(value)
        self.click("Create Account")

    def click(self, label):
        next(button for button in self.app.button if button.label == label).click().run()
        self.assertFalse(self.app.exception, list(self.app.exception))

    def test_income_chart_includes_a_future_month(self):
        today = date.today()
        future = date(today.year + 1, 1, 1)
        self.app.switch_page("pages/p_income.py").run()
        self.app.date_input[0].set_value(future)
        self.app.number_input[0].set_value(123)
        self.app.text_area[0].input("Fictional income")
        self.click("Add Income")
        self.assertIn(
            {"period": future.strftime("%Y-%m"), "amount": 123.0}, self.chart_rows()
        )

    def chart_rows(self):
        chart = self.app.get("arrow_vega_lite_chart")[0].proto
        return pa.ipc.open_stream(chart.datasets[0].data.data).read_all().to_pylist()

    def test_income_chart_uses_selected_payday_cycle_across_years(self):
        today = date(2026, 12, 29)
        user_id = self.app.session_state.user_id
        save_settings(user_id, 26, 10, today=today)
        for day, amount in (
            (date(2026, 12, 25), 40),
            (date(2026, 12, 27), 10),
            (date(2026, 12, 28), 20),
            (date(2027, 1, 2), 30),
        ):
            Income.new(date=day, amount=amount, description="Fictional", user=user_id).save()
        self.enterContext(
            patch.object(
                budget_view, "available_periods", partial(available_periods, today=today)
            )
        )
        self.app.switch_page("pages/p_income.py").run()
        self.app.selectbox[0].select("Payday cycle").run()
        expected = {
            "Daily": [10, 20, 30],
            "Weekly": [10, 50],
            "Monthly": [30, 30],
            "Yearly": [30, 30],
        }
        for grouping, amounts in expected.items():
            with self.subTest(grouping=grouping):
                next(
                    w for w in self.app.selectbox if w.label == "View income by"
                ).select(grouping).run()
                self.assertFalse(self.app.exception, list(self.app.exception))
                self.assertEqual([r["amount"] for r in self.chart_rows()], amounts)
                self.assertEqual(self.app.metric[0].value, config.fmt(60))

        records = [
            row.to_dict() for row in Income.objects().filter(user_id=user_id).all()
        ]
        period = period_for(today, "Payday cycle", budget_view.load_policies(user_id))
        self.assertEqual(summarize(records, [], period, today)["income"], 30)

        self.app.selectbox[0].select("All dates").run()
        next(w for w in self.app.date_input if w.label == "Date range").set_value(
            (date(2026, 12, 28), date(2027, 1, 2))
        ).run()
        self.assertEqual([r["amount"] for r in self.chart_rows()], [20, 30])

        next(w for w in self.app.text_input if w.label == "Search descriptions").input(
            "No matching income"
        ).run()
        self.assertFalse(self.app.exception, list(self.app.exception))
        self.assertFalse(self.app.get("arrow_vega_lite_chart"))
        self.assertEqual(self.app.metric[0].value, config.fmt(0))

    def test_wishlist_edits_the_selected_duplicate_title(self):
        self.app.switch_page("pages/p_target.py").run()
        for amount in (10, 20):
            self.app.text_input[0].input("Fictional goal")
            self.app.number_input[0].set_value(amount)
            self.app.text_area[0].input("Example")
            self.click("Add Item")
        first, second = Wishlist.objects().all()
        self.app.selectbox[0].select(second.id)
        self.app.selectbox[1].select(Wishlist.Status.COMPLETED)
        self.click("Update Status")
        self.assertEqual(Wishlist.objects().filter(id=first.id).first().status, Wishlist.Status.NOT_COMPLETE)
        self.assertEqual(Wishlist.objects().filter(id=second.id).first().status, Wishlist.Status.COMPLETED)

    def test_wishlist_returns_to_valid_page_after_the_last_row_is_removed(self):
        self.app.switch_page("pages/p_target.py").run()
        owned = self.app.session_state.user_id
        for i in range(6):
            Wishlist.new(name=f"Goal {i}", amount=10, user=owned).save()
        self.app.run()
        self.assertFalse(self.app.exception, list(self.app.exception))
        self.click("Next")
        self.assertEqual(self.app.session_state.wishlist_page, 2)
        item = Wishlist.objects().filter(user_id=owned).first()
        item.delete()
        item.save()
        self.app.run()
        self.assertFalse(self.app.exception, list(self.app.exception))
        self.assertEqual(self.app.session_state.wishlist_page, 1)

    def test_wishlist_priority_is_saved_per_item_with_duplicate_names(self):
        self.app.switch_page("pages/p_target.py").run()
        self.assertEqual(self.app.radio[0].value, "Medium")
        self.app.text_input[0].input("Desk")
        self.app.number_input[0].set_value(20)
        self.app.text_area[0].input("Example")
        self.app.radio[0].set_value("High")
        self.click("Add Item")
        first = Wishlist.objects().first()
        self.assertEqual(first.priority, "High")
        self.assertEqual(
            self.app.radio(key=f"wishlist_priority_{first.id}").value, "High"
        )

        second = Wishlist.new(
            name="Desk",
            amount=10,
            user=self.app.session_state.user_id,
            status=Wishlist.Status.ON_HOLD,
        )
        second.save()
        self.app.run()
        priority = self.app.radio(key=f"wishlist_priority_{second.id}")
        self.assertEqual(priority.value, "Medium")
        priority.set_value("Low").run()
        self.assertFalse(self.app.exception, list(self.app.exception))
        self.assertEqual(
            self.app.radio(key=f"wishlist_priority_{second.id}").value, "Low"
        )
        updated = Wishlist.objects().filter(id=second.id).first()
        self.assertEqual(updated.priority, "Low")
        self.assertEqual(updated.status, Wishlist.Status.ON_HOLD)
        self.assertEqual(Wishlist.objects().filter(id=first.id).first().priority, "High")

    def test_advisor_shows_wishlist_priority_alongside_the_estimate(self):
        from datetime import timedelta

        user_id = self.app.session_state.user_id
        last_month = date.today().replace(day=1) - timedelta(days=1)
        Income.new(date=last_month, amount=100, user=user_id).save()
        Wishlist.new(name="Desk", amount=150, priority="High", user=user_id).save()
        self.app.switch_page("pages/p_advisor.py").run()
        self.assertFalse(self.app.exception, list(self.app.exception))
        goals = self.app.dataframe[-1].value
        self.assertEqual(goals["Priority"].tolist(), ["High"])
        self.assertEqual(goals["Estimated months"].tolist(), ["2"])
