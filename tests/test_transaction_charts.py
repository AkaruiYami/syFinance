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
            spec = json.loads(chart.spec)
            for section in spec.get("layer", [spec]):
                self.assertEqual(section["encoding"]["color"]["value"], transport)
        self.app.checkbox(key="txn_subcat_toggle").check().run()
        self.assertFalse(self.app.exception)

    def test_default_chart_caps_daily_periods_but_table_does_not(self):
        chart = self.charts()[1]
        data = pa.ipc.open_stream(chart.datasets[0].data.data).read_all()
        self.assertEqual(data.num_rows, 120)  # 60 periods x 2 categories
        self.assertEqual(len(self.app.dataframe[-1].value), 2)
        self.app.checkbox(key="txn_show_all_periods").check().run()
        self.assertFalse(self.app.exception)
        chart = self.charts()[1]
        data = pa.ipc.open_stream(chart.datasets[0].data.data).read_all()
        self.assertEqual(data.num_rows, 160)
