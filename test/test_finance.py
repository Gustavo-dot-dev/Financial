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
    ensure_schema,
    investment_operations,
    save_goal,
    save_portfolio_snapshot,
    transfer_net_by_account,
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
        self.assertTrue({"is_recurring", "recurrence"}.issubset(columns))
        ensure_schema(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 1)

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
