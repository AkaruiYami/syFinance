import json
import sqlite3
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pyarrow as pa
from streamlit.testing.v1 import AppTest

from models.base import BaseModel
from models.transaction import Transactions
from utils import config
from utils.budget import load_policies, period_for, save_settings


class TransactionChartTests(unittest.TestCase):
    def setUp(self):
        db_path = str(Path(self.enterContext(TemporaryDirectory())) / "finance.db")
        conn = sqlite3.connect(db_path, check_same_thread=False)
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        self.enterContext(patch.object(config, "DB_PATH", db_path))
        self.enterContext(patch.object(BaseModel, "_conn", conn, create=True))
        self.enterContext(patch.object(BaseModel, "_tables_created", set()))
        self.app = AppTest.from_file("main.py").run()
        for control, value in zip(
            self.app.text_input, ("chart-test", "test-password", "test-password")
        ):
            control.input(value)
        next(button for button in self.app.button if button.label == "Create Account").click().run()
        self.assertFalse(self.app.exception)
        for category, day in (("Food", date.today() - timedelta(days=79)),
                              ("Transport", date.today())):
            Transactions.new(
                category=category, date=day, amount=25, description="Fictional example",
                user=self.app.session_state.user_id,
            ).save()
        self.app.switch_page("pages/p_transaction.py").run()
        self.assertFalse(self.app.exception)

    def charts(self):
        return [element.proto for element in self.app.get("arrow_vega_lite_chart")]

    def test_category_color_stays_the_same_when_another_category_is_hidden(self):
        color = json.loads(self.charts()[1].spec)["encoding"]["color"]["scale"]
        transport = dict(zip(color["domain"], color["range"]))["Transport"]
        self.app.checkbox(key="cat_Food").uncheck().run()
        self.assertFalse(self.app.exception)
        for chart in self.charts():
            scale = json.loads(chart.spec)["encoding"]["color"]["scale"]
            self.assertEqual(scale, {"domain": ["Transport"], "range": [transport]})
        self.app.checkbox(key="txn_subcat_toggle").check().run()
        self.assertFalse(self.app.exception)

    def test_default_chart_caps_daily_periods_but_table_does_not(self):
        chart = self.charts()[1]
        data = pa.ipc.open_stream(chart.data.data).read_all()
        self.assertEqual(data.num_rows, 120)  # 60 periods x 2 categories
        self.assertEqual(len(self.app.dataframe[-1].value), 2)
        self.app.checkbox(key="txn_show_all_periods").check().run()
        self.assertFalse(self.app.exception)
        chart = self.charts()[1]
        data = pa.ipc.open_stream(chart.data.data).read_all()
        self.assertEqual(data.num_rows, 160)

    def test_payday_cycles_use_chronological_axis_and_line_path(self):
        user_id = self.app.session_state.user_id
        save_settings(user_id, 27, 20)
        days = (date(2025, 12, 27), date(2026, 1, 27), date(2026, 2, 27))
        for day in days:
            Transactions.new(
                category="Food", date=day, amount=15, description="Fictional",
                user=user_id,
            ).save()
        self.app.run()
        self.app.date_input(key="transaction_history_dates").set_value((days[0], days[-1])).run()
        next(w for w in self.app.selectbox if w.label == "View spending by:").select(
            "Payday cycle"
        ).run()
        self.assertFalse(self.app.exception, list(self.app.exception))
        policies = load_policies(user_id)
        labels = [period_for(day, "Payday cycle", policies).label for day in days]
        line, bar = (json.loads(chart.spec) for chart in self.charts())
        for spec in (line, bar):
            encoding = spec["encoding"]
            self.assertEqual(encoding["x"]["sort"], labels)
        self.assertEqual(line["encoding"]["order"]["field"], "period_index")
        self.assertEqual(line["encoding"]["order"]["sort"], "ascending")
