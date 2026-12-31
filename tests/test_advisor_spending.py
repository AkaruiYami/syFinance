import unittest
from datetime import date
from unittest.mock import patch

from streamlit.proto.Metric_pb2 import Metric
from streamlit.testing.v1 import AppTest

from utils import config
from utils.budget import Policy, comparison_period, period_for, summarize


def render_comparison(current, previous):
    from components.budget_view import show_spending_comparison

    show_spending_comparison(current, previous, "cycle")


class AdvisorSpendingTests(unittest.TestCase):
    def test_partial_payday_cycle_spending_indicators(self):
        today = date(2026, 1, 2)
        policies = [Policy(date.min, 26, 10)]
        current = period_for(today, "Payday cycle", policies)
        previous = comparison_period(current, "Payday cycle", policies, today)
        self.assertEqual(previous.end, date(2025, 12, 4))  # Eight days, end exclusive.

        for amount, delta, color, direction in (
            (100, "-RM 100.00", Metric.GREEN, Metric.DOWN),
            (300, "RM 100.00", Metric.RED, Metric.UP),
            (200, "", Metric.GRAY, Metric.NONE),
        ):
            with self.subTest(amount=amount), patch.object(config, "CURRENCY", "RM"):
                expenses = [
                    {"date": date(2025, 12, 3), "amount": 200},
                    {"date": date(2025, 12, 4), "amount": 999},  # Outside comparison
                    {"date": date(2026, 1, 2), "amount": amount},
                    {"date": date(2026, 1, 3), "amount": 999},  # Future spending
                ]
                args = (
                    summarize([], expenses, current, today)["spending"],
                    summarize([], expenses, previous, today)["spending"],
                )
                app = AppTest.from_function(render_comparison, args=args).run()
                self.assertFalse(app.exception, list(app.exception))
                metric = app.metric[0]
                self.assertEqual(metric.value, f"RM {amount}.00")
                self.assertEqual(metric.delta, delta)
                self.assertEqual(metric.proto.color, color)
                self.assertEqual(metric.proto.direction, direction)
                if not delta:
                    self.assertEqual(app.caption[0].value, "No change (RM 0.00)")
