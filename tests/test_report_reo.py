# -*- coding: utf-8 -*-
"""Тесты агрегатов дашборда (scripts/report_reo.py)."""
import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)


def _load(filename, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


report_reo = _load("report_reo.py", "report_reo_under_test")

OBJ_CORP_2 = "ЖК Сосновый, корпус 2 (дог 101)"


class ReportAggregatesTest(unittest.TestCase):
    def _snapshot(self):
        return [
            {"object_name": OBJ_CORP_2, "period": "2024",
             "advance_money": 100.0, "advance_cession": 20.0, "works_paid": 30.0,
             "closed_advance": 50.0, "realization": 200.0},
            {"object_name": OBJ_CORP_2, "period": "2025H1",
             "advance_money": 40.0, "advance_cession": 0.0, "works_paid": 10.0,
             "closed_advance": 15.0, "realization": 80.0},
            {"object_name": "-", "period": "contract", "contract_no": "дог.№101",
             "bg_retention": 7.0},
        ]

    def test_object_metrics(self):
        snap = self._snapshot()
        bg = report_reo.bg_by_contract_of(snap)
        self.assertEqual(bg[report_reo.norm("дог.№101")], 7.0)

        m = report_reo.object_metrics(snap, OBJ_CORP_2, "дог.№101", bg)
        self.assertEqual(m["advance_money"], 140.0)
        self.assertEqual(m["advance_cession"], 20.0)
        self.assertEqual(m["works_paid"], 40.0)
        self.assertEqual(m["closed_advance"], 65.0)
        self.assertEqual(m["realization"], 280.0)
        # удержание по БГ относится к объекту-источнику оплат (дог.№101 -> корпус 2)
        self.assertEqual(m["bg_retention"], 7.0)
        # получено = деньги + цессии + оплата работ + БГ
        self.assertEqual(m["received"], 140.0 + 20.0 + 40.0 + 7.0)
        # остаток аванса не включает БГ
        self.assertEqual(m["advance_balance"], 140.0 + 20.0 - 65.0)

    def test_unknown_contract_gets_no_bg(self):
        m = report_reo.object_metrics(self._snapshot(), OBJ_CORP_2,
                                      "дог.№999", {})
        self.assertEqual(m["bg_retention"], 0.0)

    def test_build_tree_and_portfolio(self):
        snap = self._snapshot()
        terms = {
            OBJ_CORP_2: {"object_name": OBJ_CORP_2, "contract_no": "дог.№101",
                         "contract_cost": 1000.0, "advance_limit": 0.5,
                         "completed": True},
        }
        ng_rows = [{"object_name": OBJ_CORP_2, "site": "Сосновый"}]
        tree, portfolio = report_reo.build_tree(snap, terms, ng_rows)

        self.assertEqual(len(tree), 1)
        site = tree[0]
        self.assertEqual(site["name"], "Сосновый")
        # у площадки один договор — уровень договора не рисуется
        self.assertEqual(len(site["children"]), 1)
        node = site["children"][0]
        self.assertEqual(node["name"], OBJ_CORP_2)
        self.assertEqual(node["contract_no"], "дог.№101")
        self.assertEqual(node["cost"], 1000.0)
        self.assertEqual(node["execution_pct"], 28.0)  # 280 / 1000 * 100
        self.assertTrue(node["completed"])
        self.assertEqual(portfolio["realization"], 280.0)
        self.assertEqual(portfolio["received"], 140.0 + 20.0 + 40.0 + 7.0)
        self.assertEqual(portfolio["advance_balance"], 140.0 + 20.0 - 65.0)


if __name__ == "__main__":
    unittest.main()
