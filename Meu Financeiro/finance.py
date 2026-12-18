"""Regras de negócio financeiras; todas as funções recebem o banco do usuário já autenticado."""
from __future__ import annotations

import math
import sqlite3
from datetime import date


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Adiciona estruturas e normaliza o tipo legado sem apagar lançamentos."""
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS transfers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        from_account_id INTEGER NOT NULL,
        to_account_id INTEGER NOT NULL,
        amount REAL NOT NULL CHECK(amount > 0),
        tx_date TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT 'Transferência entre contas',
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(from_account_id) REFERENCES accounts(id) ON DELETE RESTRICT,
        FOREIGN KEY(to_account_id) REFERENCES accounts(id) ON DELETE RESTRICT,
        CHECK(from_account_id <> to_account_id)
    );
    CREATE INDEX IF NOT EXISTS idx_transfers_date ON transfers(tx_date);
    CREATE TABLE IF NOT EXISTS budgets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        month TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT '',
        limit_amount REAL NOT NULL CHECK(limit_amount > 0),
        UNIQUE(month, category)
    );
    CREATE TABLE IF NOT EXISTS savings_goals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        target_amount REAL NOT NULL CHECK(target_amount > 0),
        current_amount REAL NOT NULL DEFAULT 0 CHECK(current_amount >= 0),
        deadline TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS investment_operations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticker TEXT NOT NULL,
        operation TEXT NOT NULL CHECK(operation IN ('Compra','Venda')),
        quantity REAL NOT NULL CHECK(quantity > 0),
        price REAL NOT NULL CHECK(price >= 0),
        fee REAL NOT NULL DEFAULT 0 CHECK(fee >= 0),
        operation_date TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_investment_ops_ticker_date ON investment_operations(ticker, operation_date, id);
    CREATE TABLE IF NOT EXISTS portfolio_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticker TEXT NOT NULL,
        snapshot_date TEXT NOT NULL,
        quantity REAL NOT NULL CHECK(quantity >= 0),
        price REAL NOT NULL CHECK(price >= 0),
        exchange TEXT NOT NULL DEFAULT 'B3',
        price_source TEXT NOT NULL DEFAULT 'manual',
        UNIQUE(ticker, snapshot_date)
    );
    CREATE INDEX IF NOT EXISTS idx_portfolio_snapshots_date ON portfolio_snapshots(snapshot_date, ticker);
    """)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(transactions)")}
    if "is_recurring" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN is_recurring INTEGER NOT NULL DEFAULT 0")
    if "recurrence" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN recurrence TEXT NOT NULL DEFAULT ''")
    # Registros antigos permanecem íntegros, mas passam a ser despesas comuns.
    conn.execute("UPDATE transactions SET kind='Despesa' WHERE kind='Inesperado'")


def _valid_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(str(value))
        return True
    except (TypeError, ValueError):
        return False


def add_transfer(conn: sqlite3.Connection, from_account_id: int, to_account_id: int,
                 amount: float, tx_date: str, description: str = "Transferência entre contas",
                 notes: str = "") -> int:
    amount = float(amount)
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("O valor da transferência deve ser positivo.")
    if int(from_account_id) == int(to_account_id):
        raise ValueError("Escolha duas contas diferentes.")
    if not _valid_iso_date(tx_date):
        raise ValueError("Data da transferência inválida.")
    count = conn.execute("SELECT COUNT(*) FROM accounts WHERE id IN (?,?)", (int(from_account_id), int(to_account_id))).fetchone()[0]
    if count != 2:
        raise ValueError("Uma das contas selecionadas não existe.")
    available = account_balance_on(conn, int(from_account_id), tx_date)
    if amount > available + 1e-9:
        raise ValueError("O valor supera o saldo projetado disponível na conta de origem para essa data.")
    cur = conn.execute("INSERT INTO transfers(from_account_id,to_account_id,amount,tx_date,description,notes) VALUES(?,?,?,?,?,?)",
                       (int(from_account_id), int(to_account_id), amount, tx_date, description.strip()[:160], notes.strip()[:500]))
    return int(cur.lastrowid)


def transfer_net_by_account(conn: sqlite3.Connection, through_date: str | None = None) -> dict[int, float]:
    """Retorna o efeito líquido das transferências: saída negativa, entrada positiva."""
    params: tuple = ()
    where = ""
    if through_date:
        where = "WHERE tx_date <= ?"
        params = (through_date,)
    rows = conn.execute(f"""SELECT account_id, SUM(delta) AS net FROM (
        SELECT from_account_id AS account_id, -amount AS delta FROM transfers {where}
        UNION ALL
        SELECT to_account_id AS account_id, amount AS delta FROM transfers {where}
    ) GROUP BY account_id""", params + params).fetchall()
    return {int(row[0]): float(row[1] or 0) for row in rows}


def account_balance_on(conn: sqlite3.Connection, account_id: int, through_date: str) -> float:
    if not _valid_iso_date(through_date):
        raise ValueError("Data de consulta inválida.")
    account = conn.execute("SELECT opening_balance FROM accounts WHERE id=?", (int(account_id),)).fetchone()
    if account is None:
        raise ValueError("Conta inexistente.")
    tx_rows = conn.execute("SELECT kind,amount FROM transactions WHERE account_id=? AND tx_date<=?", (int(account_id),through_date)).fetchall()
    total = float(account[0])
    for row in tx_rows:
        total += float(row["amount"]) * (1 if row["kind"] == "Receita" else -1)
    total += transfer_net_by_account(conn, through_date).get(int(account_id), 0.0)
    return total


def upsert_budget(conn: sqlite3.Connection, month: str, category: str, limit_amount: float) -> None:
    if len(month) != 7 or not _valid_iso_date(month + "-01"):
        raise ValueError("Informe o mês no formato AAAA-MM.")
    amount = float(limit_amount)
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("O limite deve ser maior que zero.")
    category = category.strip()[:100]
    conn.execute("INSERT INTO budgets(month,category,limit_amount) VALUES(?,?,?) ON CONFLICT(month,category) DO UPDATE SET limit_amount=excluded.limit_amount",
                 (month, category, amount))


def save_goal(conn: sqlite3.Connection, name: str, target_amount: float, current_amount: float,
              deadline: str, goal_id: int | None = None) -> int:
    name = name.strip()[:100]
    target, current = float(target_amount), float(current_amount)
    if not name or not math.isfinite(target) or target <= 0 or not math.isfinite(current) or current < 0:
        raise ValueError("Confira o nome e os valores da meta.")
    if not _valid_iso_date(deadline):
        raise ValueError("Informe um prazo válido.")
    if goal_id is None:
        cur = conn.execute("INSERT INTO savings_goals(name,target_amount,current_amount,deadline) VALUES(?,?,?,?)", (name,target,current,deadline))
        return int(cur.lastrowid)
    cur = conn.execute("UPDATE savings_goals SET name=?,target_amount=?,current_amount=?,deadline=? WHERE id=? AND is_active=1", (name,target,current,deadline,int(goal_id)))
    if cur.rowcount != 1:
        raise ValueError("A meta selecionada não está disponível.")
    return int(goal_id)


def add_investment_operation(conn: sqlite3.Connection, ticker: str, operation: str,
                             quantity: float, price: float, fee: float,
                             operation_date: str, company: str = "", exchange: str = "B3",
                             asset_type: str = "Outro", broker: str = "", notes: str = "") -> int:
    ticker = ticker.strip().upper()
    qty, unit_price, fees = float(quantity), float(price), float(fee)
    if not ticker or len(ticker) > 20 or operation not in ("Compra", "Venda"):
        raise ValueError("Ativo ou tipo de operação inválido.")
    if not all(math.isfinite(v) for v in (qty, unit_price, fees)) or qty <= 0 or unit_price < 0 or fees < 0:
        raise ValueError("Confira quantidade, preço e taxas.")
    if not _valid_iso_date(operation_date):
        raise ValueError("Data da operação inválida.")
    row = conn.execute("SELECT * FROM holdings WHERE ticker=?", (ticker,)).fetchone()
    if operation == "Venda" and (row is None or float(row["quantity"]) + 1e-9 < qty):
        raise ValueError("A venda excede a quantidade disponível na carteira.")
    cur = conn.execute("INSERT INTO investment_operations(ticker,operation,quantity,price,fee,operation_date,notes) VALUES(?,?,?,?,?,?,?)",
                       (ticker,operation,qty,unit_price,fees,operation_date,notes.strip()[:500]))
    if operation == "Compra":
        old_qty = float(row["quantity"]) if row else 0.0
        old_cost = float(row["average_cost"]) if row else 0.0
        new_qty = old_qty + qty
        avg = ((old_qty * old_cost) + qty * unit_price + fees) / new_qty
        if row:
            conn.execute("UPDATE holdings SET quantity=?,average_cost=?,company=CASE WHEN ?='' THEN company ELSE ? END,exchange=?,asset_type=?,broker=CASE WHEN ?='' THEN broker ELSE ? END,updated_at=CURRENT_TIMESTAMP WHERE ticker=?",
                         (new_qty,avg,company.strip(),company.strip(),exchange,asset_type,broker.strip(),broker.strip(),ticker))
        else:
            conn.execute("INSERT INTO holdings(ticker,quantity,average_cost,company,exchange,asset_type,broker,purchase_date,notes) VALUES(?,?,?,?,?,?,?,?,?)",
                         (ticker,new_qty,avg,company.strip(),exchange,asset_type,broker.strip(),operation_date,notes.strip()))
    else:
        left = max(0.0, float(row["quantity"]) - qty)
        conn.execute("UPDATE holdings SET quantity=?,updated_at=CURRENT_TIMESTAMP WHERE ticker=?", (left,ticker))
    return int(cur.lastrowid)


def investment_operations(conn: sqlite3.Connection):
    return conn.execute("SELECT * FROM investment_operations ORDER BY operation_date DESC,id DESC").fetchall()


def save_portfolio_snapshot(conn: sqlite3.Connection, ticker: str, snapshot_date: str,
                            quantity: float, price: float, exchange: str,
                            price_source: str) -> None:
    if not ticker.strip() or not _valid_iso_date(snapshot_date):
        raise ValueError("Ticker ou data do snapshot inválidos.")
    qty, unit_price = float(quantity), float(price)
    if not math.isfinite(qty) or not math.isfinite(unit_price) or qty < 0 or unit_price < 0:
        raise ValueError("Quantidade e preço do snapshot devem ser valores válidos.")
    source = "manual" if price_source == "manual" else "automatica"
    conn.execute("""INSERT INTO portfolio_snapshots(ticker,snapshot_date,quantity,price,exchange,price_source)
        VALUES(?,?,?,?,?,?) ON CONFLICT(ticker,snapshot_date) DO UPDATE SET
        quantity=excluded.quantity,price=excluded.price,exchange=excluded.exchange,price_source=excluded.price_source""",
        (ticker.strip().upper(),snapshot_date,qty,unit_price,exchange,source))
