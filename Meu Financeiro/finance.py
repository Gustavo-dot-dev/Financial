"""Regras de negócio financeiras; todas as funções recebem o banco do usuário já autenticado."""
from __future__ import annotations

import calendar
import math
import sqlite3
from datetime import date, timedelta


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
    CREATE TABLE IF NOT EXISTS recurrence_series (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        description TEXT NOT NULL,
        amount REAL NOT NULL CHECK(amount > 0),
        kind TEXT NOT NULL CHECK(kind IN ('Receita','Despesa')),
        category TEXT NOT NULL,
        account_id INTEGER,
        notes TEXT NOT NULL DEFAULT '',
        frequency TEXT NOT NULL CHECK(frequency IN ('Semanal','Mensal','Anual')),
        date_rule TEXT NOT NULL DEFAULT 'fixed' CHECK(date_rule IN ('fixed','fifth_business_day','last_business_day')),
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(account_id) REFERENCES accounts(id) ON DELETE SET NULL
    );
    CREATE INDEX IF NOT EXISTS idx_recurrence_series_active ON recurrence_series(active, end_date);
    CREATE TABLE IF NOT EXISTS recurrence_exceptions (
        series_id INTEGER NOT NULL,
        occurrence_date TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT 'cancelled',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(series_id, occurrence_date),
        FOREIGN KEY(series_id) REFERENCES recurrence_series(id) ON DELETE RESTRICT
    );
    """)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(transactions)")}
    if "is_recurring" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN is_recurring INTEGER NOT NULL DEFAULT 0")
    if "recurrence" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN recurrence TEXT NOT NULL DEFAULT ''")
    if "notes" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN notes TEXT NOT NULL DEFAULT ''")
    if "recurrence_series_id" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN recurrence_series_id INTEGER")
    if "recurrence_occurrence_date" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN recurrence_occurrence_date TEXT")
    if "recurrence_override" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN recurrence_override INTEGER NOT NULL DEFAULT 0")
    if "recurrence_cancelled" not in cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN recurrence_cancelled INTEGER NOT NULL DEFAULT 0")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_transactions_recurrence_series ON transactions(recurrence_series_id, recurrence_occurrence_date)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_transactions_series_occurrence ON transactions(recurrence_series_id, recurrence_occurrence_date) WHERE recurrence_series_id IS NOT NULL AND recurrence_cancelled=0")
    # Registros antigos permanecem íntegros, mas passam a ser despesas comuns.
    conn.execute("UPDATE transactions SET kind='Despesa' WHERE kind='Inesperado'")


def _valid_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(str(value))
        return True
    except (TypeError, ValueError):
        return False


def easter_sunday(year: int) -> date:
    """Calcula a Páscoa gregoriana; a Paixão de Cristo é feriado nacional no Brasil."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def brazil_national_holidays(year: int) -> set[date]:
    """Feriados nacionais fixos e Paixão de Cristo; não inclui pontos facultativos ou feriados locais."""
    fixed = ((1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25))
    return {date(year, month, day) for month, day in fixed} | {easter_sunday(year) - timedelta(days=2)}


def fifth_business_day(year: int, month: int) -> date:
    """Quinto dia de segunda a sexta, excluindo feriados nacionais brasileiros."""
    cursor = date(year, month, 1)
    count = 0
    holidays = brazil_national_holidays(year)
    while cursor.month == month:
        if cursor.weekday() < 5 and cursor not in holidays:
            count += 1
            if count == 5:
                return cursor
        cursor += timedelta(days=1)
    raise ValueError("Não foi possível calcular o quinto dia útil do mês.")


def last_business_day(year: int, month: int) -> date:
    """Último dia de segunda a sexta do mês, excluindo feriados nacionais brasileiros."""
    cursor = date(year, month, calendar.monthrange(year, month)[1])
    holidays = brazil_national_holidays(year)
    while cursor.weekday() >= 5 or cursor in holidays:
        cursor -= timedelta(days=1)
    return cursor


def recurrence_dates(start_date: str | date, end_date: str | date, frequency: str,
                     date_rule: str = "fixed") -> list[date]:
    """Retorna datas inclusivas e determinísticas para uma regra de recorrência."""
    start = date.fromisoformat(start_date) if isinstance(start_date, str) else start_date
    end = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
    if end < start:
        raise ValueError("A data final não pode ser anterior à data inicial.")
    if frequency not in ("Semanal", "Mensal", "Anual"):
        raise ValueError("Frequência inválida.")
    if date_rule not in ("fixed", "fifth_business_day", "last_business_day"):
        raise ValueError("Regra de data inválida.")
    if date_rule != "fixed" and frequency != "Mensal":
        raise ValueError("Quinto e último dia útil só podem ser usados com frequência mensal.")

    result: list[date] = []
    if frequency == "Semanal":
        occurrence_count = ((end - start).days // 7) + 1
        if occurrence_count > 10000:
            raise ValueError("A recorrência excede o limite seguro de 10.000 ocorrências.")
        cursor = start
        while cursor <= end:
            result.append(cursor)
            cursor += timedelta(days=7)
    elif frequency == "Mensal":
        month_count = (end.year - start.year) * 12 + end.month - start.month + 1
        if month_count > 10000:
            raise ValueError("A recorrência excede o limite seguro de 10.000 ocorrências.")
        offset = 0
        while True:
            absolute_month = start.year * 12 + start.month - 1 + offset
            year, month0 = divmod(absolute_month, 12)
            month = month0 + 1
            candidate = (fifth_business_day(year, month) if date_rule == "fifth_business_day"
                         else last_business_day(year, month) if date_rule == "last_business_day"
                         else date(year, month, min(start.day, calendar.monthrange(year, month)[1])))
            if candidate > end:
                break
            if candidate >= start:
                result.append(candidate)
            offset += 1
    else:
        year = start.year
        while year <= end.year:
            candidate = date(year, start.month, min(start.day, calendar.monthrange(year, start.month)[1]))
            if candidate > end:
                break
            if candidate >= start:
                result.append(candidate)
            year += 1
    if len(result) > 10000:
        raise ValueError("A recorrência excede o limite seguro de 10.000 ocorrências.")
    return result


def _recurrence_label(frequency: str, date_rule: str) -> str:
    if date_rule == "fifth_business_day":
        return "Quinto dia útil"
    if date_rule == "last_business_day":
        return "Último dia útil"
    return frequency


def _validate_series_values(description: str, amount: float, kind: str, category: str,
                            account_id: int | None, start_date: str, end_date: str,
                            frequency: str, date_rule: str) -> tuple[float, int, date, date]:
    value = float(amount)
    if not description.strip() or len(description.strip()) > 200 or not category.strip() or len(category.strip()) > 100:
        raise ValueError("Descrição e categoria são obrigatórias.")
    if not math.isfinite(value) or value <= 0 or kind not in ("Receita", "Despesa"):
        raise ValueError("Confira o tipo e o valor da recorrência.")
    if account_id is None:
        raise ValueError("Escolha uma conta para a recorrência.")
    if not _valid_iso_date(start_date) or not _valid_iso_date(end_date):
        raise ValueError("Informe datas válidas para a recorrência.")
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if end < start:
        raise ValueError("A data final não pode ser anterior à data inicial.")
    # Valida também a combinação entre frequência e regra antes de gravar.
    recurrence_dates(start, end, frequency, date_rule)
    return value, int(account_id), start, end


def generate_recurrence_occurrences(conn: sqlite3.Connection, series_id: int,
                                    from_date: date | None = None) -> int:
    """Materializa de forma idempotente as ocorrências de uma série ativa."""
    series = conn.execute("SELECT * FROM recurrence_series WHERE id=? AND active=1", (int(series_id),)).fetchone()
    if series is None:
        return 0
    label = _recurrence_label(series["frequency"], series["date_rule"])
    dates = recurrence_dates(series["start_date"], series["end_date"], series["frequency"], series["date_rule"])
    exceptions = {row[0] for row in conn.execute("SELECT occurrence_date FROM recurrence_exceptions WHERE series_id=?", (int(series_id),))}
    created = 0
    for occurrence in dates:
        if from_date is not None and occurrence < from_date:
            continue
        occurrence_text = occurrence.isoformat()
        if occurrence_text in exceptions:
            continue
        existing = conn.execute("SELECT id,recurrence_cancelled,recurrence_override FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date=? ORDER BY id DESC LIMIT 1", (int(series_id), occurrence_text)).fetchone()
        if existing:
            if existing["recurrence_cancelled"] and not existing["recurrence_override"]:
                conn.execute("UPDATE transactions SET description=?,amount=?,kind=?,category=?,account_id=?,tx_date=?,notes=?,is_recurring=1,recurrence=?,recurrence_cancelled=0 WHERE id=?",
                             (series["description"],series["amount"],series["kind"],series["category"],series["account_id"],occurrence_text,series["notes"],label,existing["id"]))
            continue
        conn.execute("INSERT OR IGNORE INTO transactions(description,amount,kind,category,account_id,tx_date,notes,is_recurring,recurrence,recurrence_series_id,recurrence_occurrence_date,recurrence_override,recurrence_cancelled) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0)",
                     (series["description"],series["amount"],series["kind"],series["category"],series["account_id"],occurrence_text,series["notes"],1,label,int(series_id),occurrence_text,0))
        created += max(0, conn.execute("SELECT changes()").fetchone()[0])
    return created


def generate_active_recurrences(conn: sqlite3.Connection, from_date: date | None = None) -> int:
    """Recupera ocorrências futuras ausentes ao abrir o app, sem recriar datas canceladas."""
    ids = [int(row[0]) for row in conn.execute("SELECT id FROM recurrence_series WHERE active=1 ORDER BY id")]
    return sum(generate_recurrence_occurrences(conn, series_id, from_date=from_date) for series_id in ids)


def create_recurrence_series(conn: sqlite3.Connection, description: str, amount: float,
                             kind: str, category: str, account_id: int | None,
                             start_date: str, end_date: str, frequency: str,
                             date_rule: str = "fixed", notes: str = "") -> int:
    value, account_id, start, _ = _validate_series_values(description, amount, kind, category, account_id, start_date, end_date, frequency, date_rule)
    if conn.execute("SELECT 1 FROM accounts WHERE id=?", (account_id,)).fetchone() is None:
        raise ValueError("A conta selecionada não existe.")
    end = date.fromisoformat(end_date)
    if not recurrence_dates(start, end, frequency, date_rule):
        raise ValueError("Não há nenhuma ocorrência entre a data inicial e a data final escolhidas.")
    cur = conn.execute("INSERT INTO recurrence_series(description,amount,kind,category,account_id,notes,frequency,date_rule,start_date,end_date) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (description.strip()[:200],value,kind,category.strip()[:100],account_id,notes.strip()[:1000],frequency,date_rule,start.isoformat(),end.isoformat()))
    series_id = int(cur.lastrowid)
    generate_recurrence_occurrences(conn, series_id)
    return series_id


def update_recurrence_series(conn: sqlite3.Connection, series_id: int, *, description: str,
                             amount: float, kind: str, category: str, account_id: int | None,
                             notes: str, frequency: str, date_rule: str, end_date: str,
                             today: date | None = None) -> int:
    """Atualiza o modelo e apenas ocorrências futuras; preserva o histórico e exceções editadas."""
    series = conn.execute("SELECT * FROM recurrence_series WHERE id=? AND active=1", (int(series_id),)).fetchone()
    if series is None:
        raise ValueError("A série recorrente não está ativa.")
    today = today or date.today()
    value, account_id, start, end = _validate_series_values(description, amount, kind, category, account_id, series["start_date"], end_date, frequency, date_rule)
    if conn.execute("SELECT 1 FROM accounts WHERE id=?", (account_id,)).fetchone() is None:
        raise ValueError("A conta selecionada não existe.")
    latest_past = conn.execute("SELECT MAX(recurrence_occurrence_date) FROM transactions WHERE recurrence_series_id=? AND recurrence_cancelled=0 AND tx_date<=?", (int(series_id),today.isoformat())).fetchone()[0]
    if latest_past and end.isoformat() < latest_past:
        raise ValueError("A data final não pode ser anterior a um lançamento já realizado.")

    expected = {d.isoformat() for d in recurrence_dates(start, end, frequency, date_rule) if d >= today}
    exceptions = {row[0] for row in conn.execute("SELECT occurrence_date FROM recurrence_exceptions WHERE series_id=?", (int(series_id),))}
    conn.execute("UPDATE recurrence_series SET description=?,amount=?,kind=?,category=?,account_id=?,notes=?,frequency=?,date_rule=?,end_date=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                 (description.strip()[:200],value,kind,category.strip()[:100],account_id,notes.strip()[:1000],frequency,date_rule,end.isoformat(),int(series_id)))
    rows = conn.execute("SELECT id,tx_date,recurrence_occurrence_date,recurrence_override FROM transactions WHERE recurrence_series_id=? AND recurrence_occurrence_date>=? AND recurrence_cancelled=0",
                        (int(series_id),today.isoformat())).fetchall()
    label = _recurrence_label(frequency, date_rule)
    for row in rows:
        occurrence_text = row["recurrence_occurrence_date"]
        if row["tx_date"] > end.isoformat():
            conn.execute("UPDATE transactions SET recurrence_cancelled=1 WHERE id=?", (row["id"],))
            continue
        if occurrence_text not in expected:
            if row["recurrence_override"] and occurrence_text not in exceptions and row["tx_date"] <= end.isoformat():
                # Uma ocorrência editada individualmente vira lançamento avulso se sair da nova regra.
                conn.execute("UPDATE transactions SET recurrence_series_id=NULL,recurrence_occurrence_date=NULL,is_recurring=0,recurrence='' WHERE id=?", (row["id"],))
            else:
                conn.execute("UPDATE transactions SET recurrence_cancelled=1 WHERE id=?", (row["id"],))
        elif occurrence_text in exceptions:
            conn.execute("UPDATE transactions SET recurrence_cancelled=1 WHERE id=?", (row["id"],))
        elif not row["recurrence_override"]:
            conn.execute("UPDATE transactions SET description=?,amount=?,kind=?,category=?,account_id=?,tx_date=?,notes=?,is_recurring=1,recurrence=?,recurrence_cancelled=0 WHERE id=?",
                         (description.strip()[:200],value,kind,category.strip()[:100],account_id,occurrence_text,notes.strip()[:1000],label,row["id"]))
    return generate_recurrence_occurrences(conn, int(series_id), from_date=today)


def cancel_recurrence_series(conn: sqlite3.Connection, series_id: int,
                             today: date | None = None) -> int:
    """Encerra a série e cancela apenas ocorrências futuras; lançamentos passados permanecem."""
    today = today or date.today()
    cur = conn.execute("UPDATE recurrence_series SET active=0,updated_at=CURRENT_TIMESTAMP WHERE id=? AND active=1", (int(series_id),))
    if cur.rowcount != 1:
        raise ValueError("A série recorrente não está ativa.")
    changed = conn.execute("UPDATE transactions SET recurrence_cancelled=1 WHERE recurrence_series_id=? AND recurrence_cancelled=0 AND tx_date>?", (int(series_id),today.isoformat()))
    return int(changed.rowcount)


def remove_transactions(conn: sqlite3.Connection, transaction_ids: list[int],
                        today: date | None = None) -> dict[str, int]:
    """Exclui lançamentos avulsos; futuras ocorrências viram exceções e passadas são protegidas."""
    today = today or date.today()
    result = {"deleted": 0, "cancelled": 0, "protected": 0}
    for transaction_id in map(int, transaction_ids):
        row = conn.execute("SELECT id,tx_date,recurrence_series_id,recurrence_occurrence_date FROM transactions WHERE id=? AND recurrence_cancelled=0", (transaction_id,)).fetchone()
        if row is None:
            continue
        if row["recurrence_series_id"] is None:
            conn.execute("DELETE FROM transactions WHERE id=?", (transaction_id,))
            result["deleted"] += 1
        elif row["tx_date"] <= today.isoformat():
            result["protected"] += 1
        else:
            occurrence = row["recurrence_occurrence_date"] or row["tx_date"]
            conn.execute("INSERT OR IGNORE INTO recurrence_exceptions(series_id,occurrence_date) VALUES(?,?)", (int(row["recurrence_series_id"]),occurrence))
            conn.execute("UPDATE transactions SET recurrence_cancelled=1 WHERE id=?", (transaction_id,))
            result["cancelled"] += 1
    return result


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
    tx_rows = conn.execute("SELECT kind,amount FROM transactions WHERE account_id=? AND tx_date<=? AND COALESCE(recurrence_cancelled,0)=0", (int(account_id),through_date)).fetchall()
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
