# -*- coding: utf-8 -*-
"""Тесты ядра ETL (scripts/transform_reo_v1.0.py)."""
import importlib.util
import os
import sys
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)


def _load(filename, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tr = _load("transform_reo_v1.0.py", "transform_reo_v1_0")

RULES = [
    {"contract_no": "дог.№101", "keyword": "корпус 1",
     "object_name": "ЖК Сосновый (дог 101)"},
    {"contract_no": "дог.№101", "keyword": "корпус 2",
     "object_name": "ЖК Сосновый, корпус 2 (дог 101)"},
]

NG_CORPUS_1 = "стройка сосновый дог.№101 и дс/1 корпус 1"


def rec(**kw):
    base = {
        "Дата": "2024-01-15",
        "Сумма": 100.0,
        "Договор": "дог.№101",
        "СчетДт": "51",
        "СчетКт": "62.02",
        "НоменклатурнаяГруппа": NG_CORPUS_1,
        "record_type": "payment",
        "payment_type": "advance",
        "needs_review": False,
    }
    base.update(kw)
    return base


class TransformCoreTest(unittest.TestCase):
    def test_period_key(self):
        self.assertEqual(tr.period_key("2024-05-10"), "2024")
        self.assertEqual(tr.period_key("2025-06-30"), "2025H1")
        self.assertEqual(tr.period_key("2025-07-01"), "2025H2")
        self.assertEqual(tr.period_key("2026-12-31"), "2026")

    def test_max_allowed_report_date(self):
        # 2 рабочих дня назад (Пн-Пт); выходные пропускаются
        self.assertEqual(tr.max_allowed_report_date(date(2026, 12, 14)),
                         date(2026, 12, 10))  # Пн -> Чт
        self.assertEqual(tr.max_allowed_report_date(date(2026, 12, 15)),
                         date(2026, 12, 11))  # Вт -> Пт
        self.assertEqual(tr.max_allowed_report_date(date(2026, 12, 16)),
                         date(2026, 12, 14))  # Ср -> Пн
        self.assertEqual(tr.max_allowed_report_date(date(2026, 12, 19)),
                         date(2026, 12, 17))  # Сб -> Чт

    def test_classification_and_periods(self):
        records = [
            rec(Дата="2024-02-01", payment_type="advance", Сумма=100.0),
            rec(Дата="2025-03-01", payment_type="cession", Сумма=50.0),
            rec(Дата="2025-08-01", payment_type="works", Сумма=70.0),
            rec(Дата="2024-04-01", record_type="closed_advance",
                payment_type="", Сумма=30.0),
            rec(Дата="2026-01-10", record_type="realization",
                payment_type="", Сумма=200.0),
        ]
        rows, stats, _samples = tr.aggregate(records, "2026-12-31", RULES)
        by_period = {(r["object_name"], r["period"]): r for r in rows}
        obj = "ЖК Сосновый (дог 101)"

        self.assertEqual(by_period[(obj, "2024")]["advance_money"], 100.0)
        self.assertEqual(by_period[(obj, "2024")]["closed_advance"], 30.0)
        self.assertEqual(by_period[(obj, "2025H1")]["advance_cession"], 50.0)
        self.assertEqual(by_period[(obj, "2025H2")]["works_paid"], 70.0)
        self.assertEqual(by_period[(obj, "2026")]["realization"], 200.0)
        self.assertEqual(stats["used"], 5)
        self.assertEqual(stats["unmapped"], 0)

    def test_cutoff_and_technical(self):
        records = [
            rec(Дата="2024-02-01"),
            rec(Дата="2024-03-01", СчетДт="46.02", СчетКт="90.01.1",
                record_type="other", payment_type="", Сумма=999.0),
            rec(Дата="2024-04-01"),  # позже report_date — отсекается
        ]
        rows, stats, _ = tr.aggregate(records, "2024-03-31", RULES)
        self.assertEqual(stats["used"], 1)
        self.assertEqual(stats["after_cutoff"], 1)
        self.assertEqual(stats["technical"], 1)
        self.assertEqual(stats["technical_sum"], 999.0)
        total_advance = sum(r["advance_money"] for r in rows)
        self.assertEqual(total_advance, 100.0)

    def test_debit_adjustment_reclassified_as_works_paid(self):
        records = [
            rec(Дата="2025-03-24", СчетДт="91.02", СчетКт="62.01",
                record_type="payment", payment_type="works", Сумма=250.0),
        ]
        rows, stats, _ = tr.aggregate(records, "2026-12-31", RULES)
        self.assertEqual(stats["works_reclass"], 1)
        row = rows[0]
        self.assertEqual(row["works_paid"], 250.0)
        self.assertEqual(row["advance_money"], 0.0)

    def test_bg_retention_contract_row(self):
        records = [
            rec(Договор="обеспечение исполнения обязательств по дог.№101",
                payment_type="cession", Сумма=77.0),
        ]
        rows, stats, _ = tr.aggregate(records, "2026-12-31", RULES)
        self.assertEqual(stats["bg_records"], 1)
        contract_rows = [r for r in rows if r["period"] == "contract"]
        self.assertEqual(len(contract_rows), 1)
        self.assertEqual(contract_rows[0]["contract_no"], "дог.№101")
        self.assertEqual(contract_rows[0]["bg_retention"], 77.0)

    def test_excluded_and_unmapped(self):
        records = [
            rec(Сумма=100.0),  # обычная запись — строка объекта появляется в снапшоте
            rec(record_type="other", payment_type="", needs_review=False, Сумма=10.0),
            rec(needs_review=True, Сумма=20.0),
            rec(НоменклатурнаяГруппа="неизвестная стройка", Сумма=30.0),
        ]
        rows, stats, samples = tr.aggregate(records, "2026-12-31", RULES)
        self.assertEqual(stats["used"], 1)
        self.assertEqual(stats["excluded"], 2)
        self.assertEqual(stats["excluded_sum"], 30.0)
        self.assertEqual(stats["unmapped"], 1)
        self.assertEqual(stats["unmapped_sum"], 30.0)
        self.assertEqual(len(samples), 1)
        self.assertEqual(rows[0]["advance_money"], 100.0)
        # needs_review попадает в статистику по объекту/периоду
        self.assertEqual(rows[0]["needs_review_count"], 2)
        self.assertEqual(rows[0]["needs_review_sum"], 30.0)

    def test_ambiguous_ng(self):
        rules = [
            {"contract_no": "дог.№101", "keyword": "стройка",
             "object_name": "Объект A"},
            {"contract_no": "дог.№101", "keyword": "корпус1",
             "object_name": "Объект B"},
        ]
        self.assertEqual(tr.object_of(NG_CORPUS_1, rules), "AMBIGUOUS")
        self.assertIsNone(tr.object_of("", rules))
        self.assertEqual(tr.object_of(NG_CORPUS_1, RULES),
                         "ЖК Сосновый (дог 101)")

    def test_keyword_with_space_matches_normalized_ng(self):
        rules = [{"contract_no": "дог.№101", "keyword": "КОРПУС 1",
                  "object_name": "Объект A"}]
        self.assertEqual(tr.object_of(NG_CORPUS_1, rules), "Объект A")

    def test_empty_rule_does_not_match_everything(self):
        rules = [{"contract_no": "", "keyword": "корпус1", "object_name": "A"},
                 {"contract_no": "дог.№101", "keyword": "", "object_name": "B"}]
        self.assertIsNone(tr.object_of(NG_CORPUS_1, rules))

    def test_norm(self):
        self.assertEqual(tr.norm("ДОГ.№ 101"), "дог№101")
        self.assertEqual(tr.norm(None), "")


if __name__ == "__main__":
    unittest.main()
