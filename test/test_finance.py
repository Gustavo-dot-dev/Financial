import sqlite3
import unittest
from datetime import date
from io import BytesIO

import pandas as pd
from openpyxl import load_workbook

from app.finance import (
    account_balance_on,
    add_investment_operation,
    add_transfer,
    brazil_national_holidays,
    cancel_recurrence_series,
    create_recurrence_series,
    ensure_schema,
    fifth_business_day,
    generate_recurrence_occurrences,
    investment_operations,
    last_business_day,
    recurrence_dates,
    remove_transactions,
    save_goal,
    save_portfolio_snapshot,
    transfer_net_by_account,
    update_recurrence_series,
    upsert_budget,
)
from app.reporting import csv_bytes, excel_bytes, pdf_bytes


class FinanceServiceTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript("""
        CREATE TABLE accounts(id INTEGER PRIMARY KEY, name TEXT, opening_balance REAL);
        CREATE TABLE transactions(id INTEGER PRIMARY KEY, description TEXT, amount REAL, kind TEXT, category TEXT, account_id INTEGER, tx_date TEXT);
        CREATE TABLE holdings(
            id INTEGER PRIMARY KEY AUTOINCREMENT, ticker TEXT NOT NULL UNIQUE, quantity REAL NOT NULL,
            average_cost REAL NOT NULL, company TEXT NOT NULL DEFAULT '', exchange TEXT NOT NULL DEFAULT 'B3',
            asset_type TEXT NOT NULL DEFAULT 'Ação / ETF', broker TEXT NOT NULL DEFAULT '',
            purchase_date TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
            manual_price REAL NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO accounts(id,name,opening_balance) VALUES(1,'Corrente',1000),(2,'Poupança',0);
        INSERT INTO transactions(id,description,amount,kind,category,account_id,tx_date) VALUES(1,'Salário',500,'Receita','Salário',1,'2026-01-05');
        """)
        ensure_schema(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_migration_preserves_existing_rows_and_adds_columns(self):
        row = self.conn.execute("SELECT description,amount FROM transactions WHERE id=1").fetchone()
        self.assertEqual((row["description"], row["amount"]), ("Salário", 500))
        columns = {r[1] for r in self.conn.execute("PRAGMA table_info(transactions)")}
        self.assertTrue({"is_recurring", "recurrence", "recurrence_series_id", "recurrence_occurrence_date", "recurrence_cancelled"}.issubset(columns))
        ensure_schema(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 1)

    def test_legacy_unexpected_expense_is_preserved_as_regular_expense(self):
        self.conn.execute(
            "INSERT INTO transactions(id,description,amount,kind,category,account_id,tx_date) VALUES(?,?,?,?,?,?,?)",
            (2, "Reparo urgente", 125.50, "Inesperado", "Moradia", 1, "2026-01-12"),
        )
        ensure_schema(self.conn)
        row = self.conn.execute(
            "SELECT id,description,amount,kind,category,account_id,tx_date FROM transactions WHERE id=2"
        ).fetchone()
        self.assertEqual(tuple(row), (2, "Reparo urgente", 125.50, "Despesa", "Moradia", 1, "2026-01-12"))
        self.assertEqual(
            self.conn.execute("SELECT SUM(amount) FROM transactions WHERE kind='Despesa'").fetchone()[0],
            125.50,
        )
        ensure_schema(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM transactions WHERE id=2").fetchone()[0], 1)

    def test_business_day_calendar_excludes_weekends_and_national_holidays(self):
        self.assertEqual(fifth_business_day(2026, 1), date(2026, 1, 8))
        # Sexta-feira da Paixão (03/04/2026) é excluída: o quinto dia útil cai em 08/04.
        self.assertIn(date(2026, 4, 3), brazil_national_holidays(2026))
        self.assertEqual(fifth_business_day(2026, 4), date(2026, 4, 8))
        self.assertEqual(last_business_day(2026, 2), date(2026, 2, 27))
        self.assertEqual(last_business_day(2026, 5), date(2026, 5, 29))

    def test_recurrence_dates_are_inclusive_and_clamp_short_months(self):
        self.assertEqual(
            recurrence_dates("2026-01-31", "2026-03-31", "Mensal"),
            [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)],
        )
        self.assertEqual(
            recurrence_dates("2026-01-01", "2026-03-05", "Mensal", "fifth_business_day"),
            [date(2026, 1, 8), date(2026, 2, 6)],
        )
        self.assertEqual(
            recurrence_dates("2026-01-10", "2026-02-28", "Mensal", "fifth_business_day"),
            [date(2026, 2, 6)],
        )
        self.assertEqual(
            recurrence_dates("2024-02-29", "2028-02-29", "Anual"),
            [date(2024, 2, 29), date(2025, 2, 28), date(2026, 2, 28), date(2027, 2, 28), date(2028, 2, 29)],
        )
        with self.assertRaises(ValueError):
            recurrence_dates("2026-01-02", "2026-01-01", "Mensal")
        with self.assertRaises(ValueError):
            recurrence_dates("2026-01-01", "2026-03-01", "Semanal", "last_business_day")

    def test_series_requires_an_occurrence_and_limits_long_intervals(self):
        with self.assertRaisesRegex(ValueError, "nenhuma ocorrência"):
            create_recurrence_series(
                self.conn, "Folha", 100, "Despesa", "Pessoal", 1,
                "2026-01-09", "2026-01-31", "Mensal", "fifth_business_day",
            )
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM recurrence_series").fetchone()[0], 0)
        with self.assertRaisesRegex(ValueError, "10.000 ocorrências"):
            recurrence_dates("2000-01-01", "9999-01-01", "Semanal")
        with self.assertRaisesRegex(ValueError, "10.000 ocorrências"):
            recurrence_dates("2000-01-01", "9999-01-01", "Mensal")

    def test_series_materializes_all_occurrences_once_and_future_entries_do_not_affect_current_balance(self):
        series_id = create_recurrence_series(
            self.conn, "Aluguel", 100, "Despesa", "Moradia", 1,
            "2027-01-01", "2027-03-01", "Mensal", notes="contrato",
        )
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM transactions WHERE recurrence_series_id=?", (series_id,)).fetchone()[0], 3)
        self.assertEqual(generate_recurrence_occurrences(self.conn, series_id), 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM transactions WHERE recurrence_series_id=?", (series_id,)).fetchone()[0], 3)
        self.assertEqual(account_balance_on(self.conn, 1, "2026-12-31"), 1500)
        self.assertEqual(account_balance_on(self.conn, 1, "2027-01-01"), 1400)

    def test_series_update_changes_only_future_template_and_shortens_end_inclusively(self):
        series_id = create_recurrence_series(
            self.conn, "Academia", 100, "Despesa", "Saúde", 1,
            "2026-01-05", "2026-04-05", "Mensal",
        )
        past_ids = {row["recurrence_occurrence_date"]: row["id"] for row in self.conn.execute(
            "SELECT id,recurrence_occurrence_date FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date<'2026-03-01'", (series_id,)
        )}
        added = update_recurrence_series(
            self.conn, series_id, description="Academia", amount=175, kind="Despesa", category="Saúde",
            account_id=1, notes="novo valor", frequency="Mensal", date_rule="fixed",
            end_date="2026-03-05", today=date(2026, 3, 1),
        )
        self.assertEqual(added, 0)
        past_rows = self.conn.execute("SELECT id,amount,notes FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date<'2026-03-01'", (series_id,)).fetchall()
        self.assertEqual({row["recurrence_occurrence_date"]: row["id"] for row in self.conn.execute(
            "SELECT id,recurrence_occurrence_date FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date<'2026-03-01'", (series_id,)
        )}, past_ids)
        self.assertTrue(all(row["amount"] == 100 for row in past_rows))
        march = self.conn.execute("SELECT amount,notes,recurrence_cancelled FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date='2026-03-05'", (series_id,)).fetchone()
        april = self.conn.execute("SELECT recurrence_cancelled FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date='2026-04-05'", (series_id,)).fetchone()
        self.assertEqual((march["amount"], march["notes"], march["recurrence_cancelled"]), (175, "novo valor", 0))
        self.assertEqual(april["recurrence_cancelled"], 1)

    def test_rule_change_reschedules_only_future_and_preserves_individually_edited_occurrence(self):
        series_id = create_recurrence_series(
            self.conn, "Mensalidade", 80, "Despesa", "Serviços", 1,
            "2027-01-01", "2027-03-31", "Mensal",
        )
        jan1 = self.conn.execute("SELECT id FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date='2027-01-01'", (series_id,)).fetchone()[0]
        self.conn.execute("UPDATE transactions SET amount=93,recurrence_override=1 WHERE id=?", (jan1,))
        update_recurrence_series(
            self.conn, series_id, description="Mensalidade", amount=90, kind="Despesa", category="Serviços",
            account_id=1, notes="", frequency="Mensal", date_rule="fifth_business_day",
            end_date="2027-03-31", today=date(2026, 12, 18),
        )
        preserved = self.conn.execute("SELECT amount,recurrence_series_id,recurrence_cancelled FROM transactions WHERE id=?", (jan1,)).fetchone()
        self.assertEqual(preserved["amount"], 93)
        self.assertIsNone(preserved["recurrence_series_id"])
        self.assertEqual(preserved["recurrence_cancelled"], 0)
        active_dates = [row[0] for row in self.conn.execute("SELECT recurrence_occurrence_date FROM transactions WHERE recurrence_series_id=? AND recurrence_cancelled=0 ORDER BY recurrence_occurrence_date", (series_id,))]
        self.assertEqual(active_dates, ["2027-01-08", "2027-02-05", "2027-03-05"])

    def test_cancel_occurrence_prevents_regeneration_and_series_cancel_preserves_past(self):
        series_id = create_recurrence_series(
            self.conn, "Seguro", 50, "Despesa", "Serviços", 1,
            "2027-01-01", "2027-03-01", "Mensal",
        )
        jan_id = self.conn.execute("SELECT id FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date='2027-01-01'", (series_id,)).fetchone()[0]
        result = remove_transactions(self.conn, [jan_id], today=date(2026, 12, 18))
        self.assertEqual(result, {"deleted": 0, "cancelled": 1, "protected": 0})
        self.assertEqual(generate_recurrence_occurrences(self.conn, series_id, from_date=date(2026, 12, 18)), 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date='2027-01-01'", (series_id,)).fetchone()[0], 1)

        past_series = create_recurrence_series(
            self.conn, "Plano antigo", 30, "Despesa", "Serviços", 1,
            "2026-01-05", "2026-04-05", "Mensal",
        )
        past_id = self.conn.execute("SELECT id FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date='2026-01-05'", (past_series,)).fetchone()[0]
        protected = remove_transactions(self.conn, [past_id], today=date(2026, 1, 10))
        self.assertEqual(protected["protected"], 1)
        cancelled_count = cancel_recurrence_series(self.conn, past_series, today=date(2026, 2, 28))
        self.assertEqual(cancelled_count, 2)
        history = self.conn.execute("SELECT recurrence_cancelled FROM transactions WHERE id=?", (past_id,)).fetchone()[0]
        self.assertEqual(history, 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM transactions WHERE recurrence_series_id=? AND recurrence_cancelled=0", (past_series,)).fetchone()[0], 2)

    def test_transfer_is_neutral_and_rejects_overdraft(self):
        transfer_id = add_transfer(self.conn, 1, 2, 200, "2026-01-10", "Reserva")
        self.assertGreater(transfer_id, 0)
        self.assertEqual(transfer_net_by_account(self.conn)[1], -200)
        self.assertEqual(transfer_net_by_account(self.conn)[2], 200)
        self.conn.execute("INSERT INTO transactions(description,amount,kind,category,account_id,tx_date) VALUES('Futura',300,'Despesa','Moradia',1,'2026-01-20')")
        self.assertEqual(account_balance_on(self.conn, 1, "2026-01-10"), 1300)
        with self.assertRaises(ValueError):
            add_transfer(self.conn, 1, 2, 5000, "2026-01-10")
        with self.assertRaises(ValueError):
            add_transfer(self.conn, 1, 1, 10, "2026-01-10")

    def test_budget_and_goal_validation_and_persistence(self):
        upsert_budget(self.conn, "2026-01", "Alimentação", 800)
        self.assertEqual(self.conn.execute("SELECT limit_amount FROM budgets").fetchone()[0], 800)
        goal_id = save_goal(self.conn, "Viagem", 5000, 500, "2026-12-31")
        self.assertEqual(self.conn.execute("SELECT current_amount FROM savings_goals WHERE id=?", (goal_id,)).fetchone()[0], 500)
        with self.assertRaises(ValueError):
            upsert_budget(self.conn, "2026-13", "", 100)
        with self.assertRaises(ValueError):
            save_goal(self.conn, "", 10, 0, "2026-12-31")

    def test_investment_operations_average_cost_and_sale_limit(self):
        add_investment_operation(self.conn, "ABCD3", "Compra", 10, 20, 2, "2026-01-02", "Empresa", "B3", "Ação")
        add_investment_operation(self.conn, "ABCD3", "Compra", 10, 30, 0, "2026-01-03", "", "B3", "Ação")
        holding = self.conn.execute("SELECT quantity,average_cost FROM holdings WHERE ticker='ABCD3'").fetchone()
        self.assertEqual(holding["quantity"], 20)
        self.assertAlmostEqual(holding["average_cost"], 25.1)
        add_investment_operation(self.conn, "ABCD3", "Venda", 5, 35, 0, "2026-01-04")
        self.assertEqual(self.conn.execute("SELECT quantity FROM holdings WHERE ticker='ABCD3'").fetchone()[0], 15)
        self.assertEqual(len(investment_operations(self.conn)), 3)
        with self.assertRaises(ValueError):
            add_investment_operation(self.conn, "ABCD3", "Venda", 50, 35, 0, "2026-01-04")

    def test_snapshot_updates_same_day_without_duplicate(self):
        save_portfolio_snapshot(self.conn, "ABCD3", "2026-01-10", 3, 20, "B3", "manual")
        save_portfolio_snapshot(self.conn, "ABCD3", "2026-01-10", 3, 21, "B3", "manual")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM portfolio_snapshots").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT price FROM portfolio_snapshots").fetchone()[0], 21)

    def test_report_exports(self):
        frame = pd.DataFrame({"Data": [date(2026, 1, 1).isoformat()], "Descrição": ["=HYPERLINK('https://example.invalid')"], "Valor": [12.34]})
        csv_output = csv_bytes(frame)
        self.assertIn(b"Descri", csv_output)
        self.assertIn(b"'=HYPERLINK", csv_output)
        workbook_bytes = excel_bytes(frame)
        self.assertTrue(workbook_bytes.startswith(b"PK"))
        exported = load_workbook(BytesIO(workbook_bytes), data_only=False).active["B2"]
        self.assertEqual(exported.data_type, "s")
        self.assertTrue(exported.value.startswith("'=HYPERLINK"))
        self.assertTrue(pdf_bytes(frame, "Relatório", "Janeiro").startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
