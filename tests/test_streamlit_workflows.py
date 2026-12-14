import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pyarrow as pa
from streamlit.testing.v1 import AppTest

from models.base import BaseModel
from models.wishlist import Wishlist
from utils import config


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
        chart = self.app.get("arrow_vega_lite_chart")[0].proto
        dataset = pa.ipc.open_stream(chart.datasets[0].data.data).read_all().to_pylist()
        self.assertIn({"month": future.strftime("%Y-%m"), "amount": 123.0}, dataset)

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
