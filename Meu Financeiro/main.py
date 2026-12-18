from __future__ import annotations

import base64
import hashlib
import hmac
import html
import os
import re
import secrets
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from app.finance import add_investment_operation, add_transfer, cancel_recurrence_series, create_recurrence_series, ensure_schema, generate_active_recurrences, investment_operations, remove_transactions, save_goal, save_portfolio_snapshot, transfer_net_by_account, update_recurrence_series, upsert_budget
from app.reporting import csv_bytes, excel_bytes, pdf_bytes

try:
    import yfinance as yf
except Exception:  # A aplicação financeira funciona mesmo sem o provedor de cotações.
    yf = None

def config_value(name: str, default: str = "") -> str:
    """Lê configuração do ambiente e, como alternativa, dos Secrets do Streamlit."""
    if name in os.environ:
        return os.environ[name]
    try:
        return str(st.secrets.get(name, default))
    except Exception:
        return default


# O banco legado permanece no local original. O primeiro cadastro assume sua propriedade;
# novos usuários recebem arquivos SQLite independentes.
DB_PATH = Path(config_value("MEU_FINANCEIRO_LEGACY_DB", str(APP_DIR / "financas.db"))).expanduser().resolve()
DATA_DIR = Path(config_value("MEU_FINANCEIRO_DATA_DIR", str(APP_DIR / "dados_privados"))).expanduser().resolve()
USERS_DIR = DATA_DIR / "usuarios"
BACKUP_DIR = DATA_DIR / "backups"
AUTH_DB_PATH = DATA_DIR / "autenticacao.sqlite3"
for _private_dir in (DATA_DIR, USERS_DIR, BACKUP_DIR):
    _private_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        _private_dir.chmod(0o700)
    except OSError:
        pass
CURRENCY = "R$"
ACTIVE_USER = None
ACTIVE_DB_PATH = None

st.set_page_config(page_title="Meu Financeiro", page_icon="◈", layout="wide", initial_sidebar_state="expanded")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@400;500;600;700;800&display=swap');
:root { color-scheme:light; --ink:#17211d; --muted:#46544d; --green:#066344; --paper:#f4f6f3; --line:#cbd5ce; }
html, body, [class*="css"] { font-family:'DM Sans',sans-serif; color:var(--ink); }
.stApp, [data-testid="stAppViewContainer"] { background:var(--paper); color:var(--ink); }
.stApp p, .stApp li, .stApp label, .stApp legend,
.stApp [data-testid="stMarkdownContainer"] p,
.stApp [data-testid="stWidgetLabel"] p,
[data-testid="stSidebar"] p, [data-testid="stSidebar"] label,
[data-testid="stSidebar"] [role="radio"] { color:#17211d !important; }
.stApp [data-testid="stCaptionContainer"],
.stApp [data-testid="stCaptionContainer"] p,
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p,
.small-note, .eyebrow { color:#46544d !important; }
[data-testid="stCaptionContainer"] { opacity:1 !important; filter:none !important; }
.stApp [data-testid="stCaptionContainer"] p { color:#34443b !important; font-size:.95rem !important; opacity:1 !important; }
[data-testid="stMetricLabel"] { color:#34443b !important; font-weight:700 !important; }
[data-testid="stMetricValue"] { color:#14231c !important; }
[data-testid="stMetricDelta"] { font-weight:700 !important; }
[data-testid="stAlert"] { background:#e8f0fa !important; border:1px solid #7b9ac2 !important; border-left:5px solid #1f4e8c !important; }
[data-testid="stAlert"] p, [data-testid="stAlert"] [data-testid="stMarkdownContainer"],
[data-testid="stAlert"] [data-testid="stMarkdownContainer"] p { color:#17283d !important; font-weight:500; }
[data-testid="stAlert"] svg { fill:#1f4e8c !important; }
[data-testid="stDialog"] { background:rgba(15,23,42,.72) !important; backdrop-filter:blur(2px); }
[data-testid="stDialog"] > div { width:min(1040px,calc(100vw - 40px)) !important; max-height:calc(100vh - 40px) !important; overflow:hidden !important; background:#fff !important; border:2px solid #1e293b !important; border-radius:18px !important; box-shadow:0 20px 64px rgba(0,0,0,.48) !important; }
[role="dialog"] { width:100% !important; max-width:100% !important; max-height:calc(100vh - 44px) !important; box-sizing:border-box !important; overflow-y:auto !important; padding:28px 36px 36px !important; color:#111827 !important; background:#fff !important; border:0 !important; border-radius:16px !important; }
[role="dialog"] > div { width:100% !important; max-width:880px !important; margin-left:auto !important; margin-right:auto !important; background:transparent !important; border:0 !important; border-radius:0 !important; box-shadow:none !important; padding:0 !important; }
[role="dialog"] [data-testid="stMarkdownContainer"] { max-width:880px; margin-left:auto !important; margin-right:auto !important; }
[role="dialog"] h2 { color:#111827 !important; font-size:1.9rem !important; line-height:1.25 !important; margin:0 0 1.1rem !important; }
[role="dialog"] h3 { color:#073b2b !important; font-size:1.35rem !important; line-height:1.35 !important; margin:1.4rem 0 .55rem !important; border-left:5px solid #087f5b; padding-left:.7rem; }
[role="dialog"] p, [role="dialog"] li { color:#111827 !important; font-size:1.18rem !important; line-height:1.7 !important; font-weight:500 !important; }
[role="dialog"] strong { color:#0b1f16 !important; font-weight:800 !important; }
[role="dialog"] button { color:#111827 !important; }
[data-baseweb="select"] > div { background:#fff !important; border-color:#66756c !important; }
[data-baseweb="select"] *, input, textarea { color:#17211d !important; }
input, textarea { background-color:#fff !important; border-color:#66756c !important; }
input::placeholder, textarea::placeholder { color:#58645d !important; opacity:1 !important; }
[data-baseweb="popover"] *, [role="listbox"] *, [role="option"] { color:#17211d !important; }
div.stButton > button { color:#17211d !important; background:#fff; border-color:#66756c; font-weight:600; }
div.stButton > button:hover { color:#064b35 !important; border-color:#064b35; background:#edf5f0; }
div.stButton > button:disabled:not([kind="primary"]) { color:#3d4942 !important; background:#e5e9e6 !important; border-color:#9aa79e !important; opacity:1 !important; }
div.stButton > button[kind="primary"]:disabled { color:#fff !important; background:#49665b !important; border-color:#49665b !important; opacity:1 !important; }
div.stButton > button[kind="primary"], div.stFormSubmitButton > button[kind="primary"] { background:#066344 !important; border-color:#066344 !important; color:#fff !important; }
div.stButton > button[kind="primary"] *, div.stFormSubmitButton > button[kind="primary"] * { color:#fff !important; }
a, a:visited { color:#075e46 !important; }
.block-container { padding-top:2.0rem; padding-bottom:3rem; max-width:1440px; }
h1,h2,h3,h4,h5,h6 { font-family:'Manrope',sans-serif !important; letter-spacing:-.025em; color:#14231c !important; }
h1 { font-weight:800 !important; font-size:2.05rem !important; }
[data-testid="stSidebar"] { background:#fff; border-right:1px solid #b8c4bb; }
[data-testid="stSidebar"] [data-testid="stWidgetLabel"] p { color:#17211d !important; font-weight:700 !important; }
[data-testid="stMetric"] { background:#fff; border:1px solid #b8c4bb; border-radius:15px; padding:17px 18px; box-shadow:0 4px 14px rgba(25,47,35,.06); }
[data-testid="stMetricValue"] { font-family:'Manrope',sans-serif; font-weight:800; font-size:1.7rem; }
.card { background:#fff; border:1px solid #b8c4bb; border-radius:17px; padding:20px 22px; color:#17211d; }
.eyebrow { color:#34443b !important; text-transform:uppercase; letter-spacing:.09em; font-size:.76rem; font-weight:800; }
.small-note { color:#46544d !important; font-size:.92rem; }
[data-testid="stDataFrame"] { background:#fff; border:1px solid #b8c4bb; border-radius:12px; color:#17211d; }
[data-testid="stDataFrame"] *, [data-testid="stTable"] * { color:#17211d; }
[data-testid="stExpander"] { border-color:#aab8ae !important; }
[data-testid="stExpander"] summary { color:#17211d !important; font-weight:700 !important; }
[data-testid="InputInstructions"] > span:first-child { display:none !important; }
hr { border-color:#b8c4bb; }
</style>
""", unsafe_allow_html=True)


def auth_db() -> sqlite3.Connection:
    if not AUTH_DB_PATH.exists():
        try:
            fd = os.open(AUTH_DB_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
    conn = sqlite3.connect(AUTH_DB_PATH, timeout=20, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=20000")
    return conn


def db() -> sqlite3.Connection:
    """Abre exclusivamente o arquivo financeiro associado à sessão autenticada."""
    if ACTIVE_DB_PATH is None:
        raise RuntimeError("Acesso ao banco financeiro requer autenticação.")
    if not ACTIVE_DB_PATH.exists():
        try:
            fd = os.open(ACTIVE_DB_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
    conn = sqlite3.connect(ACTIVE_DB_PATH, timeout=20, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=20000")
    return conn


def init_auth_db() -> None:
    with auth_db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL,
            email TEXT NOT NULL DEFAULT '',
            password_salt TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            recovery_salt TEXT,
            recovery_hash TEXT,
            db_key TEXT NOT NULL UNIQUE,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("CREATE TABLE IF NOT EXISTS auth_meta (meta_key TEXT PRIMARY KEY, meta_value TEXT NOT NULL)")
    try:
        AUTH_DB_PATH.chmod(0o600)
    except OSError:
        pass


def _derive_secret(secret: str, salt_hex: str) -> str:
    return hashlib.scrypt(secret.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1, dklen=32).hex()


def _new_password_hash(password: str) -> tuple[str, str]:
    salt = secrets.token_bytes(16).hex()
    return salt, _derive_secret(password, salt)


def _password_ok(password: str) -> bool:
    return 12 <= len(password) <= 128 and not any(ord(ch) < 32 for ch in password)


def _valid_email(email: str) -> bool:
    if not email:
        return True
    if len(email) > 254 or email.count("@") != 1 or any(ch.isspace() for ch in email):
        return False
    local_part, domain = email.rsplit("@", 1)
    # Não restringimos TLD, provedor ou domínio público: aceitamos domínios
    # personalizados e nomes internos, mas rejeitamos partes vazias e pontos duplicados.
    return bool(
        local_part and domain
        and not local_part.startswith(".") and not local_part.endswith(".")
        and ".." not in local_part and not domain.startswith(".")
        and not domain.endswith(".") and ".." not in domain
    )


def _legacy_has_financial_data() -> bool:
    """Detecta dados existentes sem modificá-los; falha fechada se o arquivo for ilegível."""
    if not DB_PATH.exists() or DB_PATH.stat().st_size == 0:
        return False
    try:
        with sqlite3.connect(DB_PATH, timeout=5) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ("accounts", "transactions", "holdings", "watchlist"):
                if table in tables and conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    return True
        return False
    except sqlite3.Error:
        return True


def _db_path_for(user) -> Path:
    if user["db_key"] == "legacy":
        return DB_PATH
    return USERS_DIR / f"{user['db_key']}.sqlite3"


def _auto_backup(user_id: str, db_path: Path, force: bool = False) -> Path | None:
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None
    user_dir = BACKUP_DIR / user_id
    user_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        user_dir.chmod(0o700)
    except OSError:
        pass
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    destination = user_dir / f"backup-{stamp}.sqlite3"
    if destination.exists() and not force:
        return destination
    if destination.exists() and force:
        destination = user_dir / f"backup-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.sqlite3"
    temp_path = destination.with_suffix(".tmp")
    try:
        with sqlite3.connect(db_path, timeout=20) as src, sqlite3.connect(temp_path) as dst:
            src.backup(dst)
        temp_path.replace(destination)
        destination.chmod(0o600)
        old = sorted(user_dir.glob("backup-*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in old[14:]:
            stale.unlink(missing_ok=True)
        return destination
    except (sqlite3.Error, OSError):
        temp_path.unlink(missing_ok=True)
        return None


def _snapshot_bytes(db_path: Path) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "snapshot.sqlite3"
        with sqlite3.connect(db_path, timeout=20) as src, sqlite3.connect(snapshot) as dst:
            src.backup(dst)
        return snapshot.read_bytes()


def _show_auth_screen() -> None:
    st.title("◈ Meu Financeiro")
    st.caption("Entre na sua conta ou crie um cadastro. Seus dados financeiros ficam isolados por usuário.")
    login_tab, signup_tab, recovery_tab = st.tabs(["Entrar", "Criar conta", "Recuperar acesso"])
    with login_tab:
        with st.form("login_form"):
            username = st.text_input("Usuário", max_chars=32).strip().lower()
            password = st.text_input("Senha", type="password", max_chars=128)
            submit = st.form_submit_button("Entrar", type="primary")
        if submit:
            now = datetime.now(timezone.utc)
            login_success = False
            with auth_db() as conn:
                user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
                if user is None:
                    # Trabalho criptográfico também para nomes inexistentes reduz diferenças de tempo.
                    _derive_secret(password or "invalid", "00" * 16)
                    st.error("Usuário ou senha inválidos, ou acesso temporariamente bloqueado.")
                else:
                    locked = user["locked_until"] and datetime.fromisoformat(user["locked_until"]) > now
                    candidate = _derive_secret(password, user["password_salt"])
                    if locked:
                        st.error("Usuário ou senha inválidos, ou acesso temporariamente bloqueado.")
                    elif not hmac.compare_digest(candidate, user["password_hash"]):
                        attempts = int(user["failed_attempts"]) + 1
                        until = (now + timedelta(minutes=15)).isoformat() if attempts >= 5 else None
                        conn.execute("UPDATE users SET failed_attempts=?,locked_until=? WHERE id=?", (0 if until else attempts, until, user["id"]))
                        st.error("Usuário ou senha inválidos, ou acesso temporariamente bloqueado.")
                    else:
                        conn.execute("UPDATE users SET failed_attempts=0,locked_until=NULL WHERE id=?", (user["id"],))
                        st.session_state["auth_user_id"] = user["id"]
                        login_success = True
            if login_success:
                st.rerun()
    with signup_tab:
        with st.container(key="signup_form_container"):
            with st.form("signup_form"):
                display_name = st.text_input("Nome", max_chars=80).strip()
                new_username = st.text_input("Usuário (3–32 letras, números, ponto, hífen ou sublinhado)", max_chars=32).strip().lower()
                email = st.text_input("E-mail (opcional)", max_chars=254).strip()
                new_password = st.text_input("Senha (mínimo 12 caracteres)", type="password", max_chars=128)
                confirm_password = st.text_input("Confirme a senha", type="password", max_chars=128)
                setup_token = st.text_input("Token de configuração (se solicitado pelo administrador)", type="password", max_chars=256)
                create = st.form_submit_button("Criar conta", type="primary")
        if create:
            if not display_name or len(display_name) > 80:
                st.error("Informe um nome válido (até 80 caracteres).")
            elif not re.fullmatch(r"[a-z0-9_.-]{3,32}", new_username):
                st.error("O usuário deve ter 3–32 caracteres: letras minúsculas, números, ponto, hífen ou sublinhado.")
            elif not _valid_email(email):
                st.error("E-mail inválido.")
            elif not _password_ok(new_password):
                st.error("A senha deve ter entre 12 e 128 caracteres e não pode conter caracteres de controle.")
            elif new_password != confirm_password:
                st.error("As senhas não correspondem.")
            else:
                with auth_db() as conn:
                    is_first_account = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
                configured_setup_token = config_value("MEU_FINANCEIRO_SETUP_TOKEN", "")
                if is_first_account and _legacy_has_financial_data() and not configured_setup_token:
                    st.error("O banco contém dados anteriores. O administrador deve definir MEU_FINANCEIRO_SETUP_TOKEN antes do primeiro cadastro, para impedir que outra pessoa reivindique esses dados.")
                elif is_first_account and configured_setup_token and not hmac.compare_digest(setup_token, configured_setup_token):
                    st.error("Token de configuração inválido.")
                else:
                    uid = secrets.token_hex(16)
                    db_key = secrets.token_hex(24)
                    recovery_code = base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")
                    recovery_salt, recovery_hash = _new_password_hash(recovery_code)
                    password_salt, password_hash = _new_password_hash(new_password)
                    try:
                        with auth_db() as conn:
                            conn.execute("BEGIN IMMEDIATE")
                            owner = conn.execute("SELECT meta_value FROM auth_meta WHERE meta_key='legacy_owner_id'").fetchone()
                            if owner is None:
                                db_key = "legacy"
                                conn.execute("INSERT INTO auth_meta(meta_key,meta_value) VALUES('legacy_owner_id',?)", (uid,))
                            conn.execute("INSERT INTO users(id,username,display_name,email,password_salt,password_hash,recovery_salt,recovery_hash,db_key) VALUES(?,?,?,?,?,?,?,?,?)", (uid,new_username,display_name,email,password_salt,password_hash,recovery_salt,recovery_hash,db_key))
                        st.session_state["auth_user_id"] = uid
                        st.session_state["new_recovery_code"] = recovery_code
                        st.success("Conta criada. Guarde o código de recuperação exibido na área Configurações; ele não será mostrado novamente.")
                        st.rerun()
                    except sqlite3.IntegrityError:
                        st.error("Não foi possível criar a conta. Esse nome de usuário talvez já esteja em uso.")
    with recovery_tab:
        st.warning("A recuperação usa o código único fornecido no cadastro. Sem esse código, o acesso não pode ser redefinido automaticamente.")
        with st.form("recovery_form"):
            recover_username = st.text_input("Usuário da conta", max_chars=32).strip().lower()
            recover_code = st.text_input("Código de recuperação", type="password", max_chars=80).strip().upper()
            reset_password = st.text_input("Nova senha (mínimo 12 caracteres)", type="password", max_chars=128)
            reset_confirm = st.text_input("Confirme a nova senha", type="password", max_chars=128)
            reset_submit = st.form_submit_button("Redefinir senha", type="primary")
        if reset_submit:
            if not _password_ok(reset_password) or reset_password != reset_confirm:
                st.error("A nova senha precisa ter de 12 a 128 caracteres e corresponder à confirmação.")
            else:
                with auth_db() as conn:
                    user = conn.execute("SELECT * FROM users WHERE username=?", (recover_username,)).fetchone()
                    valid = False
                    if user is not None and user["recovery_salt"] and user["recovery_hash"]:
                        candidate = _derive_secret(recover_code, user["recovery_salt"])
                        valid = hmac.compare_digest(candidate, user["recovery_hash"])
                    if not valid:
                        st.error("Não foi possível validar usuário e código de recuperação.")
                    else:
                        salt, digest = _new_password_hash(reset_password)
                        conn.execute("UPDATE users SET password_salt=?,password_hash=?,recovery_salt=NULL,recovery_hash=NULL,failed_attempts=0,locked_until=NULL WHERE id=?", (salt,digest,user["id"]))
                        st.success("Senha redefinida. Entre com sua nova senha. O código usado não pode ser reutilizado.")


def _render_profile_and_backup(user) -> None:
    st.subheader("Perfil")
    with st.form("profile_form"):
        profile_name = st.text_input("Nome", value=user["display_name"], max_chars=80)
        profile_email = st.text_input("E-mail", value=user["email"], max_chars=254)
        save_profile = st.form_submit_button("Salvar perfil")
    if save_profile:
        if not profile_name.strip() or not _valid_email(profile_email.strip()):
            st.error("Informe um nome e um e-mail válido.")
        else:
            with auth_db() as conn:
                conn.execute("UPDATE users SET display_name=?,email=? WHERE id=?", (profile_name.strip(),profile_email.strip(),user["id"]))
            st.success("Perfil atualizado.")
            st.rerun()
    with st.expander("Alterar senha"):
        with st.form("password_change_form"):
            current_password = st.text_input("Senha atual", type="password", max_chars=128)
            next_password = st.text_input("Nova senha (mínimo 12 caracteres)", type="password", max_chars=128)
            next_password_confirm = st.text_input("Confirme a nova senha", type="password", max_chars=128)
            change_password = st.form_submit_button("Alterar senha")
        if change_password:
            candidate = _derive_secret(current_password, user["password_salt"])
            if not hmac.compare_digest(candidate, user["password_hash"]):
                st.error("Senha atual incorreta.")
            elif not _password_ok(next_password) or next_password != next_password_confirm:
                st.error("A nova senha deve ter 12–128 caracteres e corresponder à confirmação.")
            else:
                salt, digest = _new_password_hash(next_password)
                with auth_db() as conn:
                    conn.execute("UPDATE users SET password_salt=?,password_hash=? WHERE id=?", (salt,digest,user["id"]))
                st.success("Senha alterada.")
                st.rerun()
    with st.expander("Código de recuperação"):
        if st.session_state.get("new_recovery_code"):
            st.warning("Guarde este código em local seguro. Ele é exibido somente nesta sessão e não pode ser recuperado depois.")
            st.code(st.session_state["new_recovery_code"])
            st.session_state.pop("new_recovery_code", None)
        st.caption("Se você ainda tem o código atual, preserve-o. A substituição invalida o anterior.")
        with st.form("recovery_rotate_form"):
            rotate_password = st.text_input("Confirme sua senha para gerar outro código", type="password", max_chars=128)
            rotate = st.form_submit_button("Gerar novo código de recuperação")
        if rotate:
            candidate = _derive_secret(rotate_password, user["password_salt"])
            if not hmac.compare_digest(candidate, user["password_hash"]):
                st.error("Senha incorreta.")
            else:
                recovery_code = base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")
                salt, digest = _new_password_hash(recovery_code)
                with auth_db() as conn:
                    conn.execute("UPDATE users SET recovery_salt=?,recovery_hash=? WHERE id=?", (salt,digest,user["id"]))
                st.session_state["new_recovery_code"] = recovery_code
                st.success("Novo código criado; o anterior foi invalidado.")
                st.rerun()
    st.subheader("Backup e restauração")
    st.caption("O app cria um backup diário quando sua conta é acessada, mantém até 14 cópias e também permite baixar uma cópia atual. Para backups enquanto o app estiver inativo, configure uma rotina externa no ambiente de hospedagem.")
    try:
        current_bytes = _snapshot_bytes(ACTIVE_DB_PATH)
        st.download_button("Baixar backup do meu banco", data=current_bytes, file_name=f"meu-financeiro-backup-{date.today().isoformat()}.sqlite3", mime="application/vnd.sqlite3")
    except (sqlite3.Error, OSError):
        st.error("Não foi possível gerar o backup para download.")
    st.markdown("**Restaurar backup** — isso substitui os dados financeiros deste usuário pelo conteúdo do arquivo escolhido.")
    upload = st.file_uploader("Arquivo SQLite de backup", type=["sqlite3", "db"], key="restore_upload")
    confirm_restore = st.text_input("Para confirmar, digite RESTAURAR", max_chars=20, key="restore_confirmation")
    if st.button("Restaurar backup", disabled=not upload or confirm_restore != "RESTAURAR", type="secondary"):
        if upload is not None and upload.size <= 50 * 1024 * 1024:
            with tempfile.TemporaryDirectory() as tmp:
                source_path = Path(tmp) / "uploaded.sqlite3"
                source_path.write_bytes(upload.getvalue())
                try:
                    with sqlite3.connect(f"file:{source_path}?mode=ro", uri=True) as src:
                        integrity = src.execute("PRAGMA integrity_check").fetchone()[0]
                        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                        unsafe_objects = src.execute("SELECT COUNT(*) FROM sqlite_master WHERE type IN ('trigger','view')").fetchone()[0]
                        required = {"accounts", "transactions", "holdings", "watchlist", "settings"}
                        if integrity != "ok" or not required.issubset(tables) or unsafe_objects:
                            raise ValueError("Arquivo inválido ou não compatível.")
                        _auto_backup(user["id"], ACTIVE_DB_PATH, force=True)
                        with db() as target:
                            src.backup(target)
                    st.session_state["restore_confirmation"] = ""
                    st.success("Backup restaurado. Uma cópia do estado anterior foi preservada antes da operação.")
                    st.rerun()
                except (sqlite3.Error, OSError, ValueError):
                    st.error("Não foi possível restaurar este arquivo. Use um backup íntegro exportado pelo Meu Financeiro.")
        else:
            st.error("O arquivo de backup excede o limite de 50 MB ou não foi selecionado.")


def init_db() -> None:
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            account_type TEXT NOT NULL DEFAULT 'Conta corrente',
            opening_balance REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            description TEXT NOT NULL,
            amount REAL NOT NULL CHECK(amount >= 0),
            kind TEXT NOT NULL CHECK(kind IN ('Receita','Despesa')),
            category TEXT NOT NULL,
            account_id INTEGER,
            tx_date TEXT NOT NULL,
            notes TEXT DEFAULT '',
            FOREIGN KEY(account_id) REFERENCES accounts(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS holdings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticker TEXT NOT NULL UNIQUE,
            quantity REAL NOT NULL CHECK(quantity >= 0),
            average_cost REAL NOT NULL CHECK(average_cost >= 0),
            company TEXT NOT NULL DEFAULT '',
            exchange TEXT NOT NULL DEFAULT 'B3',
            asset_type TEXT NOT NULL DEFAULT 'Ação / ETF',
            broker TEXT NOT NULL DEFAULT '',
            purchase_date TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            manual_price REAL NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS watchlist (
            ticker TEXT PRIMARY KEY,
            company TEXT NOT NULL DEFAULT '',
            exchange TEXT NOT NULL DEFAULT 'B3',
            asset_type TEXT NOT NULL DEFAULT 'Ação / ETF',
            added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL
        );
        """)
        holdings_columns = {row[1] for row in conn.execute("PRAGMA table_info(holdings)")}
        for column, definition in {
            "company": "TEXT NOT NULL DEFAULT ''", "exchange": "TEXT NOT NULL DEFAULT 'B3'",
            "asset_type": "TEXT NOT NULL DEFAULT 'Ação / ETF'", "broker": "TEXT NOT NULL DEFAULT ''",
            "purchase_date": "TEXT NOT NULL DEFAULT ''", "notes": "TEXT NOT NULL DEFAULT ''",
            "manual_price": "REAL NOT NULL DEFAULT 0",
        }.items():
            if column not in holdings_columns:
                conn.execute(f"ALTER TABLE holdings ADD COLUMN {column} {definition}")
        ensure_schema(conn)
        generate_active_recurrences(conn, from_date=date.today())




TRANSLATIONS = {
    "Organização financeira pessoal":"Personal finance organizer", "NAVEGAÇÃO":"NAVIGATION",
    "Visão geral":"Overview", "Lançamentos":"Transactions", "Contas":"Accounts",
"Ações e investimentos":"Stocks & investments",
    "Dados salvos no arquivo local":"Data is stored in the local file",
    "Limpar dados de demonstração":"Clear demo data", "Apaga todos os lançamentos e posições de exemplo; mantém suas contas.":"Deletes sample transactions and holdings; keeps your accounts.",
    "Exemplos removidos.":"Sample data removed.", "PAINEL FINANCEIRO":"FINANCIAL DASHBOARD",
    "Seu dinheiro, em perspectiva":"Your money at a glance", "Resumo do mês e movimentações recentes.":"Monthly summary and recent activity.",
    "Saldo nas contas":"Account balance", "Receitas no mês":"Income this month", "Gastos no mês":"Expenses this month",
"Fluxo dos últimos 30 dias":"Cash flow — last 30 days",
    "Adicione lançamentos para ver seu fluxo financeiro.":"Add transactions to see your cash flow.",
    "Ainda não há movimentações nos últimos 30 dias.":"There is no activity in the last 30 days yet.",
    "Saldo por conta":"Balance by account", "Cadastre uma conta para acompanhar o saldo.":"Add an account to track its balance.",
    "Conta":"Account", "Saldo":"Balance", "Movimentações recentes":"Recent activity", "Nenhum lançamento cadastrado ainda.":"No transactions have been added yet.",
    "Data":"Date", "Descrição":"Description", "Categoria":"Category", "Tipo":"Type", "Carteira acompanhada":"Tracked portfolio",
    "Ativo":"Asset", "Quantidade":"Quantity", "Preço médio":"Average cost", "Último preço":"Last price", "Indisponível":"Unavailable", "Valor estimado":"Estimated value",
    "MOVIMENTAÇÕES":"TRANSACTIONS", "Lançamentos":"Transactions", "Registre receitas e despesas.":"Record income and expenses.",
    "＋ Novo lançamento":"＋ New transaction", "Ex.: supermercado":"e.g. groceries", "Ex.: Conta salário":"e.g. salary account", "Ex.: alimentação":"e.g. food", "Ex.: conta corrente":"e.g. checking account", "Ex.: PETR4":"e.g. PETR4", "Ex.: Petrobras":"e.g. Petrobras", "Ação / ETF":"Stock / ETF", "Renda fixa":"Fixed income", "Criptoativo":"Crypto asset", "Outro":"Other", "Despesa":"Expense", "Receita":"Income", 
    "Valor (R$)":"Amount (BRL)", "Alimentação":"Food", "Moradia":"Housing", "Transporte":"Transportation", "Saúde":"Health", "Educação":"Education", "Lazer":"Leisure", "Salário":"Salary", "Investimentos":"Investments", "Contas":"Accounts", "Outros":"Other",
    "Informe uma categoria.":"Enter a category.", "Informe o tipo da conta.":"Enter the account type.",
    "Data":"Date", "Observações (opcional)":"Notes (optional)", "Salvar lançamento":"Save transaction", "Informe uma descrição.":"Enter a description.",
    "Cadastre uma conta antes de adicionar lançamentos.":"Add an account before creating transactions.", "Lançamento salvo.":"Transaction saved.",
    "Histórico":"History", "Seus lançamentos aparecerão aqui.":"Your transactions will appear here.", "Filtrar por tipo":"Filter by type", "Mês":"Month", "Todos":"All",
    "Valor (R$)":"Amount (BRL)", "Excluir":"Delete", "ID":"ID", "Marque as linhas que deseja apagar.":"Select the rows you want to delete.",
    "Excluir selecionados":"Delete selected", "Conta adicionada.":"Account added.", "Informe um nome para a conta.":"Enter an account name.",
    "CONTAS":"ACCOUNTS", "Contas e saldos":"Accounts and balances", "Cadastre contas bancárias e acompanhe os saldos calculados pelos lançamentos.":"Add accounts and track balances calculated from your transactions.",
    "＋ Adicionar conta":"＋ Add account", "Nome da conta":"Account name", "Conta corrente":"Checking account", "Poupança":"Savings", "Carteira":"Cash wallet", "Corretora":"Brokerage", "Outro":"Other",
    "Saldo inicial (R$)":"Opening balance (BRL)", "Adicionar conta":"Add account", "Nenhuma conta cadastrada.":"No accounts have been added.",
    "Saldo inicial":"Opening balance", "Saldo atual":"Current balance", "Saldo atual = saldo inicial + receitas − despesas. Excluir contas remove a conta, não os lançamentos já registrados.":"Current balance = opening balance + income − expenses. Deleting an account removes the account, not its existing transactions.",
    "Remover uma conta":"Remove an account", "Remover conta selecionada":"Remove selected account", "Conta removida. Lançamentos associados permanecem no histórico sem vínculo de conta.":"Account removed. Related transactions remain in the history without an account link.",
    "Por categoria":"By category", "MERCADO":"MARKET", "Acompanhe ativos populares da B3 e sua carteira pessoal.":"Track popular B3 assets and your personal portfolio.",
    "Cotações são obtidas de uma fonte pública externa (Yahoo Finance), podem atrasar ou falhar e não representam recomendação de investimento.":"Quotes come from a public external source (Yahoo Finance), may be delayed or unavailable, and are not investment advice.",
    "Ações populares":"Popular stocks", "Minha carteira":"My portfolio", "Acompanhar ativos da B3":"Track B3 assets", "Lista de ativos":"Asset list",
    "Atualizar cotações":"Refresh quotes", "Selecione ao menos um ativo.":"Select at least one asset.", "Cotação indisponível":"Quote unavailable", "no último pregão":"on the last trading day",
    "Empresa / ativo":"Company / asset", "Variação diária":"Daily change", "Resumo":"Summary", "último mês":"last month", "Preço (R$)":"Price (BRL)", "Preço (US$)":"Price (USD)",
    "Posições que você acompanha":"Positions you track", "＋ Adicionar / atualizar posição":"＋ Add / update position", "Ticker":"Ticker", "Ex.: PETR4":"e.g. PETR4",
    "Quantidade de ações/cotas":"Shares / units", "Preço médio (R$)":"Average price (BRL)", "Se o ticker já existir, a posição será substituída pelos valores informados.":"If the ticker already exists, its position will be replaced with these values.",
    "Salvar posição":"Save position", "Informe o ticker.":"Enter a ticker.", "Posição salva.":"Position saved.", "Adicione uma posição para acompanhar o valor estimado da carteira.":"Add a position to track your estimated portfolio value.",
    "Preço de mercado":"Market price", "Custo informado":"Recorded cost", "Resultado estimado":"Estimated return", "Valor estimado com cotações disponíveis":"Estimated value using available quotes",
    "Nome do ativo/empresa":"Asset / company name", "Bolsa / mercado":"Exchange / market", "Tipo de ativo":"Asset type", "Corretora (opcional)":"Broker (optional)", "Data da compra (opcional)":"Purchase date (optional)", "Observações (opcional)":"Notes (optional)", "Preço atual manual":"Manual current price", "Deixe em zero para usar a cotação automática.":"Leave at zero to use the automatic quote.", "Adicionar à lista":"Add to watchlist", "＋ Adicionar ativo para acompanhar":"＋ Add asset to watchlist", "Ativo adicionado à lista.":"Asset added to watchlist.", "Seus ativos acompanhados":"Your watchlist", "Remover ativo":"Remove asset", "Ativo removido.":"Asset removed.", "Nenhum ativo acompanhado. Adicione um ticker ou escolha uma sugestão.":"No tracked assets yet. Add a ticker or choose a suggestion.", "Sugestões populares da B3":"Popular B3 suggestions", "Selecione ativos acima ou adicione um ticker à sua lista.":"Select assets above or add a ticker to your watchlist.", "Bolsa":"Exchange", "EUA":"US", "B3 / Brasil":"B3 / Brazil", "Valores B3 em reais; mercado dos EUA em dólares.":"B3 values are in BRL; US market values are in USD.", "Ticker já cadastrado.":"Ticker already exists.", "Informe um ticker.":"Enter a ticker.", "Data inválida; use o formato indicado.":"Invalid date; use the indicated format.", "Informe o tipo da conta.":"Enter the account type.", "Informe uma categoria.":"Enter a category.",
    "Remover posição":"Remove a position", "Remover ticker":"Remove ticker", "Ferramenta de organização pessoal. Não é serviço bancário nem recomendação de investimento. Confira os lançamentos e cotações antes de tomar decisões.":"Personal finance organizer. Not a banking service or investment advice. Check transactions and quotes before making decisions.",
    "PETR4":"Petrobras PN", "Petrobras PN":"Petrobras preferred", "Vale ON":"Vale common", "Itaú Unibanco PN":"Itaú Unibanco preferred", "Banco do Brasil ON":"Banco do Brasil common", "Bradesco PN":"Bradesco preferred", "WEG ON":"WEG common", "Ambev ON":"Ambev common", "B3 ON":"B3 common", "Localiza ON":"Localiza common", "Magazine Luiza ON":"Magazine Luiza common", "iShares S&P 500":"iShares S&P 500", "Ibovespa ETF":"Ibovespa ETF",
    "Exemplo demonstrativo":"Demo entry", "Conta principal":"Main account", "Reserva":"Savings reserve", "Mercado":"Groceries", "Conta de luz":"Electricity bill", "Conserto emergencial":"Emergency repair", "Transporte":"Transportation", "R$":"BRL", "Ajuda passo a passo":"Step-by-step help"
}

TRANSLATIONS.update({
    "Planejamento financeiro":"Financial planning", "Relatórios":"Reports", "Transferências":"Transfers",
    "Editar lançamento":"Edit transaction", "Pesquisar descrição":"Search description", "Filtrar por categoria":"Filter by category",
    "Filtrar por conta":"Filter by account", "Ordenar por":"Sort by", "Data (mais recente)":"Date (newest)",
    "Data (mais antiga)":"Date (oldest)", "Valor (maior)":"Amount (highest)", "Valor (menor)":"Amount (lowest)",
    "Recorrente":"Recurring", "Frequência":"Frequency", "Mensal":"Monthly", "Semanal":"Weekly", "Anual":"Yearly",
    "Quinto dia útil":"Fifth business day", "Último dia útil":"Last business day", "Data do mês":"Day of month",
    "Regra mensal":"Monthly rule", "Gerenciar recorrências":"Manage recurring series", "Selecione uma recorrência":"Select a recurring series",
    "Salvar série":"Save series", "Encerrar recorrência":"End recurrence", "Data final":"End date",
    "Programados próximos 30 dias":"Scheduled in the next 30 days", "Receitas programadas":"Scheduled income",
    "Despesas programadas":"Scheduled expenses", "Nenhum lançamento programado para os próximos 30 dias.":"No transactions scheduled for the next 30 days.",
    "Não devem ser criados lançamentos após a data final.":"No transactions should be created after the end date.",
    "A regra de dia útil só está disponível para recorrência mensal.":"Business-day rules are available only for monthly recurrence.",
    "Encerre as recorrências ativas desta conta antes de removê-la.":"End this account's active recurring series before removing it.",
    "A conta não poderá ser removida enquanto houver transferências ou recorrências ativas vinculadas. Lançamentos comuns permanecerão no histórico.":"An account cannot be removed while linked transfers or active recurring series exist. Regular transactions remain in the history.",
    "Agendada":"Scheduled", "Salvar alterações":"Save changes", "Lançamento atualizado.":"Transaction updated.",
    "Nenhuma movimentação encontrada com esses filtros.":"No activity found for these filters.", "Origem":"From", "Destino":"To",
    "A data final é inclusiva. Dias úteis excluem fins de semana e feriados nacionais; para datas mensais, a primeira ocorrência calculada será igual ou posterior à data inicial.":"The end date is inclusive. Business days exclude weekends and national holidays; for monthly business-day rules, the first occurrence is on or after the start date.",
    "A data final é inclusiva. Não devem ser criados lançamentos após a data final. Dias úteis excluem fins de semana e feriados nacionais; para regras de dia útil, a primeira ocorrência calculada será igual ou posterior à data inicial.":"The end date is inclusive. No transactions should be created after the end date. Business days exclude weekends and national holidays; for business-day rules, the first occurrence is on or after the start date.",
    "A data inicial de uma nova recorrência não pode estar no passado.":"The start date of a new recurring series cannot be in the past.",
    "A data final não pode ser anterior à data inicial.":"The end date cannot be before the start date.",
    "Recorrência criada e lançamentos programados até a data final.":"Recurring series created and transactions scheduled through the end date.",
    "Esta edição altera somente a ocorrência selecionada; a série e as demais datas permanecem intactas.":"This edit changes only the selected occurrence; the series and other dates remain unchanged.",
    "A data da ocorrência não pode ultrapassar a data final da série.":"The occurrence date cannot be later than the series end date.",
    "Confirmo excluir lançamentos avulsos e cancelar ocorrências futuras selecionadas; registros já realizados serão preservados.":"I confirm deleting standalone transactions and cancelling selected future occurrences; completed entries will be preserved.",
    "Lançamentos avulsos removidos: {deleted}; ocorrências futuras canceladas: {cancelled}.":"Standalone transactions removed: {deleted}; future occurrences cancelled: {cancelled}.",
    "Lançamentos recorrentes já realizados foram preservados.":"Completed recurring transactions were preserved.",
    "Alterações recalculam somente ocorrências futuras não editadas. Lançamentos já realizados são mantidos.":"Changes recalculate only future occurrences that were not individually edited. Completed transactions are preserved.",
    "Série atualizada; o histórico foi preservado.":"Series updated; transaction history was preserved.",
    "Confirmo encerrar esta série e cancelar apenas ocorrências futuras.":"I confirm ending this series and cancelling future occurrences only.",
    "Série encerrada; lançamentos já realizados foram mantidos.":"Series ended; completed transactions were preserved.",
    "Valor da transferência (R$)":"Transfer amount (BRL)", "Descrição da transferência":"Transfer description",
    "Registrar transferência":"Record transfer", "Transferência registrada sem contabilizar como receita ou despesa.":"Transfer recorded without counting it as income or expense.",
    "Histórico de transferências":"Transfer history", "Conta de origem":"Source account", "Conta de destino":"Destination account",
    "Editar conta":"Edit account", "Salvar conta":"Save account", "Conta atualizada.":"Account updated.",
    "Mês do orçamento":"Budget month", "Limite total mensal (R$)":"Total monthly limit (BRL)", "Salvar limite total":"Save total limit",
    "Limite por categoria (R$)":"Category limit (BRL)", "Salvar limite da categoria":"Save category limit", "Gasto realizado":"Actual spending",
    "Restante do orçamento":"Budget remaining", "Você está próximo do limite de orçamento.":"You are close to the budget limit.",
    "Orçamento ultrapassado.":"Budget exceeded.", "Metas de economia":"Savings goals", "Nova meta":"New goal", "Nome da meta":"Goal name",
    "Valor desejado (R$)":"Target amount (BRL)", "Valor já guardado (R$)":"Amount saved (BRL)", "Prazo":"Deadline",
    "Criar meta":"Create goal", "Atualizar meta":"Update goal", "Progresso":"Progress", "Período":"Period",
    "Data inicial":"Start date", "Data final":"End date", "Comparação entre meses":"Month-over-month comparison",
    "Receitas e despesas":"Income and expenses", "Gastos por categoria":"Spending by category", "Evolução do saldo":"Balance over time",
    "Maiores despesas":"Largest expenses", "Taxa de economia":"Savings rate", "Exportar CSV":"Export CSV", "Exportar Excel":"Export Excel",
    "Exportar PDF":"Export PDF", "Nenhum dado para exportar.":"No data to export.",
    "As movimentações futuras são agendadas e não entram no saldo atual.":"Future transactions are scheduled and are not included in current balances.",
    "Operações de investimento":"Investment operations", "Compra":"Buy", "Venda":"Sell", "Taxa/corretagem (R$)":"Fee/commission (BRL)",
    "Registrar operação":"Record operation", "Histórico de operações":"Operation history", "Distribuição por tipo de ativo":"Allocation by asset type",
    "Distribuição por empresa":"Allocation by company", "Rentabilidade (%)":"Return (%)", "Valor investido":"Invested value",
    "Valor atual da carteira":"Current portfolio value", "Preço manual":"Manual price",
    "Preços manuais são indicados separadamente; cotações podem estar atrasadas.":"Manual prices are identified separately; market quotes may be delayed.",
    "Compra ou venda atualiza quantidade e preço médio.":"A buy or sell updates quantity and average cost.",
    "Excedeu a quantidade disponível.":"Sale exceeds the available quantity.", "Operação salva.":"Operation saved.",
    "A categoria":"Category", "Orçamento geral":"Overall budget", "Planejado":"Budgeted", "Realizado":"Spent",
    "Saldo estimado":"Estimated balance", "Patrimônio estimado":"Estimated net worth", "Caixa":"Cash",
    "Operações registradas":"Recorded operations", "Variação do mês":"Monthly change", "Sem dados suficientes para comparar.":"Not enough data to compare.",
    "A data inicial deve ser anterior à data final.":"The start date must be before the end date.", "Alocação e rentabilidade estimada":"Estimated allocation and return",
    "Ano":"Year", "Cadastre pelo menos duas contas para transferir dinheiro entre elas.":"Add at least two accounts to transfer money between them.",
    "Crie uma meta para acompanhar seu progresso de economia.":"Create a goal to track your savings progress.",
    "Evolução do patrimônio investido":"Invested portfolio history", "Ex.: Ação / ETF":"e.g. Stock / ETF", "Exportar relatório":"Export report",
    "Gastos":"Expenses", "Histórico de evolução da carteira":"Portfolio history", "Histórico de movimentações da conta":"Account activity history",
    "Limite por categoria":"Category limit", "Meta atualizada.":"Goal updated.", "Meta criada.":"Goal created.", "Meu Financeiro":"My Finance",
    "Não":"No", "O histórico de carteira começa no primeiro dia em que a carteira é consultada após ativar esta funcionalidade; não recria cotações antigas.":"Portfolio history starts on the first day the portfolio is viewed after this feature is enabled; historical quotes are not reconstructed.",
    "Orçamento salvo.":"Budget saved.", "Personalizado":"Custom", "Preço por unidade":"Unit price",
    "Preços manuais são identificados separadamente; cotações podem estar atrasadas.":"Manual prices are identified separately; market quotes may be delayed.",
    "Receitas":"Income", "Relatório":"Report", "Saldo atual inclui movimentações realizadas até hoje e transferências confirmadas. Lançamentos futuros são agendados e não alteram o saldo atual.":"Current balance includes transactions through today and confirmed transfers. Future entries are scheduled and do not change the current balance.",
    "Selecione uma movimentação para editar":"Select a transaction to edit", "Sim":"Yes", "Total disponível em todas as contas":"Total available across accounts",
    "Transferência":"Transfer", "banco privado da conta":"private account database", "do orçamento total":"of the total budget",
    "Categorias com maior crescimento de gastos":"Categories with the largest spending increase", "Período anterior":"Previous period", "Gasto atual":"Current spending", "Fluxo líquido acumulado":"Cumulative net cash flow",
    "Variação":"Change", "Variação percentual":"Percentage change", "Novo":"New", "Evolução do patrimônio":"Net worth history", "Histórico de carteira ainda indisponível.":"Portfolio history is not available yet.",
    "Cotação automática":"Automatic quote", "Preço manual":"Manual price", "Automática":"Automatic", "Estimada":"Estimated",
    "Compra ou venda atualiza quantidade e preço médio.":"A buy or sell updates quantity and average cost.", "Ticker ou data do snapshot inválidos.":"Invalid ticker or snapshot date.",
    "Venda excede a quantidade disponível na carteira.":"Sale exceeds the quantity available in the portfolio.", "Ticker inválido. Use até 20 letras maiúsculas, números ou . ^ = -.":"Invalid ticker. Use up to 20 uppercase letters, numbers, or . ^ = -.",
    "Informe um nome e o tipo da conta.":"Enter an account name and type.", "A conta não poderá ser removida enquanto houver transferências vinculadas. Lançamentos comuns permanecerão no histórico.":"An account cannot be removed while it has linked transfers. Regular transactions will remain in the history.",
    "Não é possível excluir uma conta com transferências registradas. Preserve o histórico ou arquive a conta.":"An account with transfers cannot be deleted. Preserve the history or archive the account.",
    "Confirmo remover esta conta.":"I confirm removing this account.", "Confirmo remover esta posição da carteira.":"I confirm removing this portfolio position.",
    "Confirmo remover este ativo da lista.":"I confirm removing this asset from the watchlist.", "Ticker inválido. Use até 20 letras maiúsculas, números ou . ^ = -.":"Invalid ticker. Use up to 20 uppercase letters, numbers, or . ^ = -.",
    "Categoria com gastos em alta":"Categories with rising spending", "Crescimento em relação ao período anterior":"Change compared with the previous period",
    "Descrição, categoria e conta são obrigatórias.":"Description, category, and account are required.", "Defina limites mensais e acompanhe metas de economia.":"Set monthly limits and track savings goals.",
    "Analise períodos e exporte os dados usando os filtros selecionados.":"Analyze periods and export data using the selected filters.",
    "A conta não poderá ser removida enquanto houver transferências vinculadas. Lançamentos comuns permanecerão no histórico.":"The account cannot be removed while linked transfers exist. Regular transactions will remain in the history.",
    "O valor da transferência deve ser positivo.":"The transfer amount must be positive.", "Escolha duas contas diferentes.":"Choose two different accounts.",
    "Data da transferência inválida.":"Invalid transfer date.", "Uma das contas selecionadas não existe.":"One of the selected accounts does not exist.",
    "O valor supera o saldo projetado disponível na conta de origem para essa data.":"The amount exceeds the projected available balance in the source account for that date.",
    "Informe o mês no formato AAAA-MM.":"Enter the month in YYYY-MM format.", "O limite deve ser maior que zero.":"The limit must be greater than zero.",
    "Confira o nome e os valores da meta.":"Check the goal name and amounts.", "Informe um prazo válido.":"Enter a valid deadline.",
    "A meta selecionada não está disponível.":"The selected goal is unavailable.", "Ativo ou tipo de operação inválido.":"Invalid asset or operation type.",
    "Confira quantidade, preço e taxas.":"Check the quantity, price, and fees.", "Data da operação inválida.":"Invalid operation date.",
    "A venda excede a quantidade disponível na carteira.":"The sale exceeds the quantity available in the portfolio.",
    "Quantidade e preço do snapshot devem ser valores válidos.":"Snapshot quantity and price must be valid values."
})
CURRENT_LANG = "pt"

def tr(text: str) -> str:
    return TRANSLATIONS.get(text, text) if CURRENT_LANG == "en" else text


def tr_category(text: str) -> str:
    if CURRENT_LANG == "en" and text == "Contas":
        return "Bills"
    return tr(text)


# Autenticação sempre precede a abertura de qualquer banco financeiro.
init_auth_db()
_auth_user_id = st.session_state.get("auth_user_id")
ACTIVE_USER = None
ACTIVE_DB_PATH = None
_last_activity = st.session_state.get("auth_last_activity")
if _auth_user_id and _last_activity and time.time() - _last_activity > 1800:
    st.session_state.pop("auth_user_id", None)
    st.session_state.pop("auth_last_activity", None)
    _auth_user_id = None
if _auth_user_id:
    with auth_db() as _conn:
        ACTIVE_USER = _conn.execute("SELECT * FROM users WHERE id=?", (_auth_user_id,)).fetchone()
    if ACTIVE_USER is None:
        st.session_state.pop("auth_user_id", None)
if ACTIVE_USER is None:
    _show_auth_screen()
    if not st.session_state.get("auth_user_id"):
        st.stop()
    st.rerun()
st.session_state["auth_last_activity"] = time.time()
ACTIVE_DB_PATH = _db_path_for(ACTIVE_USER)
try:
    ACTIVE_DB_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if ACTIVE_DB_PATH.exists():
        ACTIVE_DB_PATH.chmod(0o600)
    _auto_backup(ACTIVE_USER["id"], ACTIVE_DB_PATH)
    init_db()
    _auto_backup(ACTIVE_USER["id"], ACTIVE_DB_PATH)
    try:
        ACTIVE_DB_PATH.chmod(0o600)
    except OSError:
        pass
except (sqlite3.Error, OSError) as exc:
    st.error("Não foi possível inicializar seu banco de dados. Os dados não foram apagados. Verifique o armazenamento e os backups do ambiente.")
    st.stop()


HELP_GUIDES = {
    "pt": """### 1. Cadastre suas contas
Abra **Contas** no menu lateral e escolha **Adicionar conta**. Informe um nome, o tipo de conta que preferir e o saldo inicial. O tipo pode ser escrito livremente.

### 2. Registre receitas e despesas
Entre em **Lançamentos**. Preencha a descrição, escolha o tipo, informe o valor e escreva uma categoria. Selecione a conta e a data, depois salve. A categoria também é livre.

### 3. Confira seu resumo
Em **Visão geral**, acompanhe os saldos, receitas, despesas e movimentações recentes. O saldo de cada conta é calculado a partir do saldo inicial e dos lançamentos associados.

### 4. Acompanhe ativos e cotações
Em **Ações e investimentos**, na aba **Ações populares**, adicione um ativo com ticker, nome, mercado (B3 ou EUA) e tipo. Também é possível digitar um ticker próprio na lista de ativos.

### 5. Registre sua carteira
Na aba **Minha carteira**, informe ticker, mercado, tipo, quantidade e preço médio. O preço atual manual, corretora, data da compra e observações são opcionais. Se deixar o preço manual em zero, o app tenta obter a cotação automática.

### 6. Troque o idioma e preserve seus dados
Use o seletor **Idioma / Language** na barra lateral para alternar entre Português e English. Seus registros ficam no arquivo local `financas.db`; mantenha uma cópia de segurança. O app não se conecta a bancos ou corretoras e não fornece recomendação de investimento.""",
    "en": """### 1. Add your accounts
Choose **Accounts** in the sidebar, then **Add account**. Enter a name, any account type you prefer, and the opening balance. Account types are free text.

### 2. Record income and expenses
Open **Transactions**. Enter a description, choose a type, enter the amount, and write a category. Select the account and date, then save. Categories are free text too.

### 3. Review your summary
Use **Overview** to see balances, income, expenses, and recent activity. Each account balance is calculated from its opening balance and linked transactions.

### 4. Track assets and quotes
In **Stocks & investments**, open the **Popular stocks** tab and add an asset with its ticker, name, market (B3 or US), and type. You can enter your own ticker in the watchlist as well.

### 5. Record your portfolio
In **My portfolio**, enter the ticker, market, type, quantity, and average cost. Manual current price, broker, purchase date, and notes are optional. If manual price is zero, the app attempts to fetch an automatic quote.

### 6. Change language and protect your data
Use the **Idioma / Language** selector in the sidebar to switch between Português and English. Records are stored in the local `financas.db` file; keep a backup. The app does not connect to banks or brokerages and does not provide investment advice."""
}


def valid_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


def get_language() -> str:
    with db() as conn:
        row = conn.execute("SELECT setting_value FROM settings WHERE setting_key='language'").fetchone()
        return row[0] if row else "pt"


def save_language(language: str) -> None:
    with db() as conn:
        conn.execute("INSERT INTO settings(setting_key,setting_value) VALUES('language',?) ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value", (language,))


def money(value: float) -> str:
    s = f"{float(value):,.2f}"
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def market_money(value: float, exchange: str) -> str:
    if exchange == "B3":
        return money(value)
    s = f"{float(value):,.2f}"
    if CURRENT_LANG == "pt":
        s = s.replace(",", "X").replace(".", ",").replace("X", ".")
        return f"US$ {s}"
    return f"$ {s}"


def load_accounts() -> pd.DataFrame:
    with db() as conn:
        return pd.read_sql_query("SELECT * FROM accounts ORDER BY id", conn)


def load_transactions() -> pd.DataFrame:
    with db() as conn:
        return pd.read_sql_query("""
        SELECT t.id, t.description, t.amount, t.kind, t.category, t.account_id, a.name AS account, t.tx_date, t.notes,
               t.is_recurring, t.recurrence, t.recurrence_series_id, t.recurrence_occurrence_date, t.recurrence_override
        FROM transactions t LEFT JOIN accounts a ON a.id=t.account_id
        WHERE COALESCE(t.recurrence_cancelled,0)=0 ORDER BY t.tx_date DESC, t.id DESC
        """, conn)


def load_holdings() -> pd.DataFrame:
    with db() as conn:
        return pd.read_sql_query("SELECT * FROM holdings ORDER BY ticker", conn)


def load_watchlist() -> pd.DataFrame:
    with db() as conn:
        return pd.read_sql_query("SELECT * FROM watchlist ORDER BY ticker", conn)


def account_balances(accounts: pd.DataFrame, txs: pd.DataFrame) -> pd.DataFrame:
    result = accounts.copy()
    if result.empty:
        result["balance"] = []
        return result
    result["balance"] = result["opening_balance"].astype(float)
    if not txs.empty:
        for row in txs.itertuples():
            if pd.isna(row.account_id) or str(row.tx_date) > date.today().isoformat():
                continue
            sign = 1 if row.kind == "Receita" else -1
            result.loc[result.id == row.account_id, "balance"] += sign * float(row.amount)
    with db() as conn:
        transfer_net = transfer_net_by_account(conn, date.today().isoformat())
    for account_id, net in transfer_net.items():
        result.loc[result.id == account_id, "balance"] += net
    return result


def section_header(kicker: str, title: str, description: str = "") -> None:
    st.markdown(f'<div class="eyebrow">{kicker}</div>', unsafe_allow_html=True)
    st.title(title)
    if description:
        st.markdown(f'<div class="small-note" style="margin-top:-12px;margin-bottom:22px">{description}</div>', unsafe_allow_html=True)


POPULAR = {
    "PETR4": "Petrobras PN", "VALE3": "Vale ON", "ITUB4": "Itaú Unibanco PN", "BBAS3": "Banco do Brasil ON",
    "BBDC4": "Bradesco PN", "WEGE3": "WEG ON", "ABEV3": "Ambev ON", "B3SA3": "B3 ON",
    "RENT3": "Localiza ON", "MGLU3": "Magazine Luiza ON", "IVVB11": "iShares S&P 500", "BOVA11": "Ibovespa ETF",
}


@st.cache_data(ttl=900, show_spinner=False)
def quote_for(ticker: str, exchange: str = "B3") -> dict:
    if yf is None:
        return {"last": None, "change": None, "currency": "—", "error": "yfinance não instalado"}
    symbol = ticker.upper().strip()
    yf_symbol = symbol if "." in symbol or exchange != "B3" else f"{symbol}.SA"
    try:
        history = yf.Ticker(yf_symbol).history(period="5d", interval="1d", auto_adjust=False)
        if history.empty or "Close" not in history:
            return {"last": None, "change": None, "currency": "—", "error": "Cotação indisponível"}
        closes = history["Close"].dropna()
        last = float(closes.iloc[-1])
        previous = float(closes.iloc[-2]) if len(closes) > 1 else last
        change = ((last / previous) - 1) * 100 if previous else 0
        return {"last": last, "change": change, "currency": "R$" if exchange == "B3" else "US$", "error": None}
    except Exception as exc:
        return {"last": None, "change": None, "currency": "—", "error": "Falha ao consultar a fonte de cotações"}


def sparkline(ticker: str, exchange: str = "B3"):
    if yf is None:
        return None
    try:
        sym = ticker if "." in ticker or exchange != "B3" else f"{ticker}.SA"
        h = yf.Ticker(sym).history(period="1mo", interval="1d", auto_adjust=True)
        return h["Close"].dropna() if not h.empty else None
    except Exception:
        return None


CURRENT_LANG = get_language()
with st.sidebar:
    language_display = st.selectbox("Idioma / Language", ["Português", "English"], index=0 if CURRENT_LANG == "pt" else 1, key="language_setting")
    CURRENT_LANG = "en" if language_display == "English" else "pt"
    save_language(CURRENT_LANG)
    st.markdown(f"<div style='font-family:Manrope;font-weight:800;font-size:1.28rem;color:#087f5b;padding:8px 0 2px'>◈ {tr('Meu Financeiro') if CURRENT_LANG == 'pt' else 'My Finance'}</div>", unsafe_allow_html=True)
    st.caption(tr("Organização financeira pessoal"))
    st.caption(f"Conectado: {html.escape(ACTIVE_USER['display_name'])} (@{html.escape(ACTIVE_USER['username'])})")
    if st.button("Sair", use_container_width=True):
        st.session_state.clear()
        st.rerun()
    page_keys = ["Visão geral", "Lançamentos", "Contas", "Ações e investimentos", "Planejamento financeiro", "Relatórios", "Configurações"]
    page_labels = [tr(item) for item in page_keys]
    if st.session_state.get("navigation") not in page_labels:
        st.session_state["navigation"] = page_labels[0]
    page_choice = st.radio(tr("NAVEGAÇÃO"), page_labels, label_visibility="visible", key="navigation")
    page = page_keys[page_labels.index(page_choice)]
    st.divider()
    st.markdown(f"<div class='small-note'>{tr('Dados salvos no arquivo local')} <b>{tr('banco privado da conta')}</b>.</div>", unsafe_allow_html=True)
    st.divider()
    help_clicked = st.button(tr("Ajuda passo a passo"), use_container_width=True)


@st.dialog(tr("Ajuda passo a passo"), width="large")
def show_help_dialog():
    st.markdown(HELP_GUIDES[CURRENT_LANG])


if help_clicked:
    show_help_dialog()

accounts = load_accounts()
txs = load_transactions()
holdings = load_holdings()
watchlist = load_watchlist()
balances = account_balances(accounts, txs)
today = date.today()
month_start = today.replace(day=1)
month_txs = txs[txs["tx_date"].astype(str).str.startswith(today.strftime("%Y-%m")) & (txs["tx_date"].astype(str) <= today.isoformat())] if not txs.empty else txs
income_month = float(month_txs.loc[month_txs.kind == "Receita", "amount"].sum()) if not month_txs.empty else 0.0
expense_month = float(month_txs.loc[month_txs.kind == "Despesa", "amount"].sum()) if not month_txs.empty else 0.0
cash_total = float(balances["balance"].sum()) if not balances.empty else 0.0

if page == "Visão geral":
    section_header(tr("PAINEL FINANCEIRO"), tr("Seu dinheiro, em perspectiva"), tr("Resumo do mês e movimentações recentes."))
    c1, c2, c3 = st.columns(3)
    c1.metric(tr("Saldo nas contas"), money(cash_total))
    c2.metric(tr("Receitas no mês"), money(income_month))
    c3.metric(tr("Gastos no mês"), money(expense_month))
    left, right = st.columns([1.45, 1])
    with left:
        st.subheader(tr("Fluxo dos últimos 30 dias"))
        if txs.empty:
            st.info(tr("Adicione lançamentos para ver seu fluxo financeiro."))
        else:
            recent = txs[(txs.tx_date >= (today-timedelta(days=29)).isoformat()) & (txs.tx_date <= today.isoformat())].copy()
            if recent.empty:
                st.info(tr("Ainda não há movimentações nos últimos 30 dias."))
            else:
                recent["date"] = pd.to_datetime(recent.tx_date)
                recent["signed"] = recent.apply(lambda r: r.amount if r.kind == "Receita" else -r.amount, axis=1)
                recent["kind_label"] = recent.kind.map(tr)
                daily = recent.groupby(["date", "kind_label"], as_index=False)["signed"].sum()
                daily["Valor"] = daily.signed.abs()
                fig = px.bar(daily, x="date", y="Valor", color="kind_label", barmode="relative", color_discrete_map={tr("Receita"):"#138a63", tr("Despesa"):"#e6a23c"})
                fig.update_layout(margin=dict(l=0,r=0,t=8,b=0), height=280, plot_bgcolor="white", paper_bgcolor="white", legend_title_text="", xaxis_title="", yaxis_title="", font_color="#33413c")
                fig.update_xaxes(showgrid=False)
                fig.update_yaxes(gridcolor="#eef1ee")
                st.plotly_chart(fig, width="stretch")
    with right:
        st.subheader(tr("Saldo por conta"))
        if balances.empty:
            st.info(tr("Cadastre uma conta para acompanhar o saldo."))
        else:
            chart = balances[["name", "balance"]].rename(columns={"name":tr("Conta"), "balance":tr("Saldo")})
            fig = px.bar(chart, x=tr("Saldo"), y=tr("Conta"), orientation="h", text_auto=".2s", color_discrete_sequence=["#087f5b"])
            fig.update_layout(margin=dict(l=0,r=0,t=8,b=0), height=280, plot_bgcolor="white", paper_bgcolor="white", xaxis_title="", yaxis_title="", showlegend=False, font_color="#33413c")
            fig.update_traces(texttemplate="R$ %{x:,.0f}", textposition="outside")
            st.plotly_chart(fig, width="stretch")
    st.subheader(tr("Movimentações recentes"))
    if txs.empty:
        st.info(tr("Nenhum lançamento cadastrado ainda."))
    else:
        show = txs[txs.tx_date.astype(str) <= today.isoformat()].head(6).copy()
        show["Valor"] = show.apply(lambda r: ("+ " if r.kind == "Receita" else "− ") + money(r.amount), axis=1)
        show["description"] = show.description.map(tr)
        show["account"] = show.account.map(tr)
        show["category"] = show.category.map(tr_category)
        show["kind"] = show.kind.map(tr)
        st.dataframe(show[["tx_date", "description", "category", "account", "kind", "Valor"]].rename(columns={"tx_date":tr("Data"), "description":tr("Descrição"), "category":tr("Categoria"), "account":tr("Conta"), "kind":tr("Tipo"), "Valor":tr("Valor (R$)")}), hide_index=True, width="stretch")
    scheduled_30 = txs[(txs.tx_date.astype(str) > today.isoformat()) & (txs.tx_date.astype(str) <= (today + timedelta(days=30)).isoformat())].copy() if not txs.empty else txs
    st.subheader(tr("Programados próximos 30 dias"))
    if scheduled_30.empty:
        st.info(tr("Nenhum lançamento programado para os próximos 30 dias."))
    else:
        forecast_income = float(scheduled_30.loc[scheduled_30.kind == "Receita", "amount"].sum())
        forecast_expense = float(scheduled_30.loc[scheduled_30.kind == "Despesa", "amount"].sum())
        forecast_left, forecast_right = st.columns(2)
        forecast_left.metric(tr("Receitas programadas"), money(forecast_income))
        forecast_right.metric(tr("Despesas programadas"), money(forecast_expense))
        scheduled_30["kind_label"] = scheduled_30.kind.map(tr)
        scheduled_30["date_label"] = pd.to_datetime(scheduled_30.tx_date)
        forecast_daily = scheduled_30.groupby(["date_label", "kind_label"], as_index=False)["amount"].sum()
        fig = px.bar(forecast_daily, x="date_label", y="amount", color="kind_label", barmode="group",
                     color_discrete_map={tr("Receita"):"#138a63", tr("Despesa"):"#e6a23c"})
        fig.update_layout(margin=dict(l=0,r=0,t=8,b=0), height=280, plot_bgcolor="white", paper_bgcolor="white",
                          legend_title_text="", xaxis_title="", yaxis_title=tr("Valor (R$)"), font_color="#33413c")
        st.plotly_chart(fig, width="stretch")
    if holdings.shape[0] > 0:
        st.subheader(tr("Carteira acompanhada"))
        vals = []
        for row in holdings.itertuples():
            quote = quote_for(row.ticker,row.exchange)
            price = float(row.manual_price) if row.manual_price and float(row.manual_price)>0 else quote["last"]
            vals.append({tr("Ativo"): row.ticker, tr("Quantidade"): row.quantity, tr("Preço médio"): market_money(row.average_cost,row.exchange), tr("Último preço"): market_money(price,row.exchange) if price else tr("Indisponível"), tr("Valor estimado"): market_money(price * row.quantity,row.exchange) if price else "—"})
        st.dataframe(pd.DataFrame(vals), hide_index=True, width="stretch")

elif page == "Lançamentos":
    section_header(tr("MOVIMENTAÇÕES"), tr("Lançamentos"), tr("Registre receitas e despesas."))
    st.caption(tr("As movimentações futuras são agendadas e não entram no saldo atual."))
    with st.expander(tr("＋ Novo lançamento"), expanded=True):
        form_instance = int(st.session_state.get("add_tx_instance", 0))
        a,b,c = st.columns(3)
        description = a.text_input(tr("Descrição"), placeholder=tr("Ex.: supermercado"), max_chars=200, key=f"add_tx_description_{form_instance}")
        kind_choices = ["Despesa", "Receita"]
        kind_labels = {tr(value): value for value in kind_choices}
        kind = kind_labels[b.selectbox(tr("Tipo"), list(kind_labels), key=f"add_tx_kind_{form_instance}")]
        amount = c.number_input(tr("Valor (R$)"), min_value=0.01, step=10.0, format="%.2f", key=f"add_tx_amount_{form_instance}")
        d,e,f = st.columns(3)
        category = d.text_input(tr("Categoria"), placeholder=tr("Ex.: alimentação"), max_chars=100, key=f"add_tx_category_{form_instance}")
        account_options = {int(r.id): r.name for r in accounts.itertuples()} if not accounts.empty else {}
        account_id = e.selectbox(tr("Conta"), list(account_options), format_func=lambda x: tr(account_options[x]), key=f"add_tx_account_{form_instance}") if account_options else None
        tx_date = f.date_input(tr("Data"), value=today, key=f"add_tx_date_{form_instance}")
        notes = st.text_input(tr("Observações (opcional)"), max_chars=1000, key=f"add_tx_notes_{form_instance}")
        recurring_col, fifth_col = st.columns(2)
        recurring = recurring_col.checkbox(tr("Recorrente"), key=f"add_tx_recurring_{form_instance}")
        fifth_business_day = fifth_col.checkbox(tr("Quinto dia útil"), key=f"add_tx_fifth_business_day_{form_instance}")
        frequency_labels = {tr("Mensal"):"Mensal", tr("Semanal"):"Semanal", tr("Anual"):"Anual"}
        frequency = "Mensal" if fifth_business_day else (frequency_labels[st.selectbox(tr("Frequência"), list(frequency_labels), key=f"add_tx_frequency_{form_instance}")] if recurring and not fifth_business_day else "")
        last_business_day = False
        if recurring and not fifth_business_day and frequency == "Mensal":
            last_business_day = st.checkbox(tr("Último dia útil"), key=f"add_tx_last_business_day_{form_instance}")
        recurring_enabled = recurring or fifth_business_day
        date_rule = "fifth_business_day" if fifth_business_day else ("last_business_day" if last_business_day else "fixed")
        end_date = st.date_input(tr("Data final"), value=tx_date + timedelta(days=365), key=f"add_tx_end_date_{form_instance}") if recurring_enabled else None
        if recurring_enabled:
            st.caption(tr("A data final é inclusiva. Não devem ser criados lançamentos após a data final. Dias úteis excluem fins de semana e feriados nacionais; para regras de dia útil, a primeira ocorrência calculada será igual ou posterior à data inicial."))
        submitted = st.button(tr("Salvar lançamento"), type="primary", key=f"save_add_tx_{form_instance}")
        if submitted:
            if not description.strip():
                st.error(tr("Informe uma descrição."))
            elif not category.strip():
                st.error(tr("Informe uma categoria."))
            elif account_id is None:
                st.error(tr("Cadastre uma conta antes de adicionar lançamentos."))
            elif recurring_enabled and tx_date < today:
                st.error(tr("A data inicial de uma nova recorrência não pode estar no passado."))
            elif recurring_enabled and end_date < tx_date:
                st.error(tr("A data final não pode ser anterior à data inicial."))
            else:
                try:
                    with db() as conn:
                        if recurring_enabled:
                            create_recurrence_series(conn, description, amount, kind, category, account_id,
                                                     tx_date.isoformat(), end_date.isoformat(), frequency,
                                                     date_rule=date_rule, notes=notes)
                        else:
                            conn.execute("INSERT INTO transactions(description,amount,kind,category,account_id,tx_date,notes,is_recurring,recurrence) VALUES(?,?,?,?,?,?,?,?,?)",
                                         (description.strip(), amount, kind, category.strip(), account_id, tx_date.isoformat(), notes.strip(), 0, ""))
                    st.session_state["add_tx_instance"] = form_instance + 1
                    st.rerun()
                except ValueError as exc:
                    st.error(tr(str(exc)))
    st.subheader(tr("Histórico"))
    if txs.empty:
        st.info(tr("Seus lançamentos aparecerão aqui."))
    else:
        all_dates = pd.to_datetime(txs.tx_date, errors="coerce").dropna()
        min_date = min(all_dates.min().date(), today) if not all_dates.empty else today
        max_date = max(all_dates.max().date(), today) if not all_dates.empty else today
        filt1, filt2, filt3 = st.columns(3)
        search = filt1.text_input(tr("Pesquisar descrição"), max_chars=200).strip().casefold()
        start_date = filt2.date_input(tr("Data inicial"), value=min_date, key="tx_filter_start")
        end_date = filt3.date_input(tr("Data final"), value=max_date, key="tx_filter_end")
        filt4, filt5, filt6 = st.columns(3)
        kind_labels = {tr(value): value for value in ["Receita", "Despesa"]}
        kind_display = filt4.multiselect(tr("Filtrar por tipo"), list(kind_labels), default=list(kind_labels))
        categories = sorted(txs.category.dropna().astype(str).unique().tolist())
        selected_categories = filt5.multiselect(tr("Filtrar por categoria"), categories, default=categories, format_func=tr_category)
        account_ids = {int(r.id): r.name for r in accounts.itertuples()} if not accounts.empty else {}
        account_filter = filt6.multiselect(tr("Filtrar por conta"), list(account_ids), default=list(account_ids), format_func=lambda x: tr(account_ids[x]))
        sort_labels = {tr("Data (mais recente)"): ("tx_date", False), tr("Data (mais antiga)"): ("tx_date", True), tr("Valor (maior)"): ("amount", False), tr("Valor (menor)"): ("amount", True)}
        sort_choice = st.selectbox(tr("Ordenar por"), list(sort_labels))
        filtered = txs.copy()
        if start_date <= end_date:
            filtered = filtered[(filtered.tx_date.astype(str) >= start_date.isoformat()) & (filtered.tx_date.astype(str) <= end_date.isoformat())]
        if search:
            filtered = filtered[filtered.description.astype(str).str.casefold().str.contains(search, regex=False)]
        filtered = filtered[filtered.kind.isin([kind_labels[v] for v in kind_display])]
        filtered = filtered[filtered.category.isin(selected_categories)]
        filtered = filtered[filtered.account_id.isin(account_filter)]
        sort_column, ascending = sort_labels[sort_choice]
        filtered = filtered.sort_values(sort_column, ascending=ascending, kind="stable")
        if filtered.empty:
            st.info(tr("Nenhuma movimentação encontrada com esses filtros."))
        else:
            display = filtered.copy()
            display[tr("Valor (R$)")] = display.amount.map(money)
            display[tr("Recorrente")] = display.apply(lambda r: f"{tr('Sim')} · {tr(r.recurrence)}" if bool(r.is_recurring) else tr("Não"), axis=1)
            display[tr("Agendada")] = display.tx_date.astype(str).map(lambda value: tr("Sim") if value > today.isoformat() else tr("Não"))
            display[tr("Excluir")] = False
            display["kind"] = display.kind.map(tr)
            display["category"] = display.category.map(tr_category)
            display["account"] = display.account.map(tr)
            display["tx_date"] = pd.to_datetime(display.tx_date).dt.strftime("%m/%d/%Y" if CURRENT_LANG == "en" else "%d/%m/%Y")
            rename_map = {"id":tr("ID"), "tx_date":tr("Data"), "description":tr("Descrição"), "kind":tr("Tipo"), "category":tr("Categoria"), "account":tr("Conta")}
            delete_label = tr("Excluir")
            edited = st.data_editor(display[["id", "tx_date", "description", "kind", "category", "account", tr("Recorrente"), tr("Agendada"), tr("Valor (R$)"), delete_label]].rename(columns=rename_map), hide_index=True, width="stretch", disabled=[tr("ID"),tr("Data"),tr("Descrição"),tr("Tipo"),tr("Categoria"),tr("Conta"),tr("Recorrente"),tr("Agendada"),tr("Valor (R$)")], column_config={delete_label:st.column_config.CheckboxColumn(delete_label, help=tr("Marque as linhas que deseja apagar."))})
            confirm_delete_transactions = st.checkbox(tr("Confirmo excluir lançamentos avulsos e cancelar ocorrências futuras selecionadas; registros já realizados serão preservados."), key="confirm_delete_transactions")
            if st.button(tr("Excluir selecionados"), disabled=not edited[delete_label].any() or not confirm_delete_transactions):
                ids = edited.loc[edited[delete_label], tr("ID")].astype(int).tolist()
                with db() as conn:
                    removal = remove_transactions(conn, ids, today=today)
                if removal["deleted"] or removal["cancelled"]:
                    st.success(tr("Lançamentos avulsos removidos: {deleted}; ocorrências futuras canceladas: {cancelled}.").format(**removal))
                if removal["protected"]:
                    st.warning(tr("Lançamentos recorrentes já realizados foram preservados."))
                st.rerun()
            st.markdown("#### " + tr("Editar lançamento"))
            chosen_id = st.selectbox(tr("Selecione uma movimentação para editar"), filtered.id.astype(int).tolist(), format_func=lambda i: f"#{i} · {filtered.loc[filtered.id == i, 'description'].iloc[0]}", key="edit_tx_id")
            selected_tx = txs.loc[txs.id == chosen_id].iloc[0]
            linked_series = pd.notna(selected_tx.recurrence_series_id)
            with st.form("edit_tx_form"):
                ea,eb,ec = st.columns(3)
                new_description = ea.text_input(tr("Descrição"), value=str(selected_tx.description), max_chars=200)
                edit_kind_map = {tr(value):value for value in ["Receita","Despesa"]}
                edit_kind = edit_kind_map[eb.selectbox(tr("Tipo"), list(edit_kind_map), index=list(edit_kind_map.values()).index(selected_tx.kind))]
                new_amount = ec.number_input(tr("Valor (R$)"), min_value=0.01, value=float(selected_tx.amount), step=10.0, format="%.2f")
                ed,ee,ef = st.columns(3)
                new_category = ed.text_input(tr("Categoria"), value=str(selected_tx.category), max_chars=100)
                acct_ids = list(account_ids)
                current_acct = int(selected_tx.account_id) if pd.notna(selected_tx.account_id) and int(selected_tx.account_id) in account_ids else (acct_ids[0] if acct_ids else None)
                new_account = ee.selectbox(tr("Conta"), acct_ids, index=acct_ids.index(current_acct) if current_acct in acct_ids else 0, format_func=lambda x: tr(account_ids[x])) if acct_ids else None
                new_date = ef.date_input(tr("Data"), value=date.fromisoformat(str(selected_tx.tx_date)))
                new_notes = st.text_input(tr("Observações (opcional)"), value=str(selected_tx.notes or ""), max_chars=1000)
                freq_options = {tr("Mensal"):"Mensal",tr("Semanal"):"Semanal",tr("Anual"):"Anual"}
                old_freq = str(selected_tx.recurrence or "Mensal")
                freq_default = next((i for i,v in enumerate(freq_options.values()) if v == old_freq), 0)
                if linked_series:
                    st.caption(tr("Esta edição altera somente a ocorrência selecionada; a série e as demais datas permanecem intactas."))
                    st.text_input(tr("Recorrente"), value=f"{tr('Sim')} · {tr(old_freq)}", disabled=True)
                    new_recurring, new_frequency = True, old_freq
                else:
                    new_recurring = st.checkbox(tr("Recorrente"), value=bool(selected_tx.is_recurring))
                    new_frequency = st.selectbox(tr("Frequência"), list(freq_options), index=freq_default) if new_recurring else ""
                save_edit = st.form_submit_button(tr("Salvar alterações"), type="primary")
            if save_edit:
                if not new_description.strip() or not new_category.strip() or new_account is None:
                    st.error(tr("Descrição, categoria e conta são obrigatórias."))
                else:
                    try:
                        with db() as conn:
                            series_end = None
                            if linked_series:
                                row = conn.execute("SELECT end_date FROM recurrence_series WHERE id=?", (int(selected_tx.recurrence_series_id),)).fetchone()
                                series_end = date.fromisoformat(row[0]) if row else None
                            if linked_series and series_end and new_date > series_end:
                                raise ValueError("A data da ocorrência não pode ultrapassar a data final da série.")
                            conn.execute("UPDATE transactions SET description=?,amount=?,kind=?,category=?,account_id=?,tx_date=?,notes=?,is_recurring=?,recurrence=?,recurrence_override=? WHERE id=?",
                                         (new_description.strip(),new_amount,edit_kind,new_category.strip(),new_account,new_date.isoformat(),new_notes.strip(),int(new_recurring),(old_freq if linked_series else freq_options.get(new_frequency,"")),int(linked_series),int(chosen_id)))
                        st.success(tr("Lançamento atualizado."))
                        st.rerun()
                    except ValueError as exc:
                        st.error(tr(str(exc)))

    with db() as conn:
        active_series = conn.execute("SELECT * FROM recurrence_series WHERE active=1 ORDER BY description,id").fetchall()
    if active_series:
        with st.expander(tr("Gerenciar recorrências"), expanded=False):
            series_ids = [int(row["id"]) for row in active_series]
            series_id = st.selectbox(
                tr("Selecione uma recorrência"), series_ids,
                format_func=lambda sid: next(
                    f"{row['description']} · {tr(row['frequency'] if row['date_rule'] == 'fixed' else ('Quinto dia útil' if row['date_rule'] == 'fifth_business_day' else 'Último dia útil'))} · {tr('Data final')}: {row['end_date']}"
                    for row in active_series if int(row["id"]) == sid
                ), key="manage_recurrence_series_id",
            )
            series = next(row for row in active_series if int(row["id"]) == int(series_id))
            series_account_ids = {int(r.id): r.name for r in accounts.itertuples()} if not accounts.empty else {}
            current_series_account = int(series["account_id"]) if series["account_id"] is not None and int(series["account_id"]) in series_account_ids else (next(iter(series_account_ids), None))
            frequency_choices = {tr("Mensal"): "Mensal", tr("Semanal"): "Semanal", tr("Anual"): "Anual"}
            date_rule_choices = {tr("Data do mês"): "fixed", tr("Quinto dia útil"): "fifth_business_day", tr("Último dia útil"): "last_business_day"}
            frequency_index = list(frequency_choices.values()).index(series["frequency"])
            st.caption(tr("Alterações recalculam somente ocorrências futuras não editadas. Lançamentos já realizados são mantidos."))
            ma, mb, mc = st.columns(3)
            series_description = ma.text_input(tr("Descrição"), value=series["description"], max_chars=200, key=f"series_description_{series_id}")
            series_kind_map = {tr(value): value for value in ["Receita", "Despesa"]}
            series_kind = series_kind_map[mb.selectbox(tr("Tipo"), list(series_kind_map), index=list(series_kind_map.values()).index(series["kind"]), key=f"series_kind_{series_id}")]
            series_amount = mc.number_input(tr("Valor (R$)"), min_value=0.01, value=float(series["amount"]), step=10.0, format="%.2f", key=f"series_amount_{series_id}")
            md, me, mf = st.columns(3)
            series_category = md.text_input(tr("Categoria"), value=series["category"], max_chars=100, key=f"series_category_{series_id}")
            series_account = me.selectbox(tr("Conta"), list(series_account_ids), index=list(series_account_ids).index(current_series_account) if current_series_account in series_account_ids else 0, format_func=lambda x: tr(series_account_ids[x]), key=f"series_account_{series_id}") if series_account_ids else None
            series_end_date = mf.date_input(tr("Data final"), value=date.fromisoformat(series["end_date"]), key=f"series_end_date_{series_id}")
            mg, mh = st.columns(2)
            series_frequency = frequency_choices[mg.selectbox(tr("Frequência"), list(frequency_choices), index=frequency_index, key=f"series_frequency_{series_id}")]
            if series_frequency == "Mensal":
                rule_index = list(date_rule_choices.values()).index(series["date_rule"])
                series_rule = date_rule_choices[mh.selectbox(tr("Regra mensal"), list(date_rule_choices), index=rule_index, key=f"series_rule_{series_id}")]
            else:
                series_rule = "fixed"
            series_notes = st.text_input(tr("Observações (opcional)"), value=series["notes"], max_chars=1000, key=f"series_notes_{series_id}")
            st.caption(tr("Não devem ser criados lançamentos após a data final."))
            save_series = st.button(tr("Salvar série"), type="primary", disabled=not series_account_ids, key=f"save_series_{series_id}")
            if save_series:
                try:
                    with db() as conn:
                        update_recurrence_series(conn, int(series_id), description=series_description,
                            amount=series_amount, kind=series_kind, category=series_category,
                            account_id=series_account, notes=series_notes, frequency=series_frequency,
                            date_rule=series_rule, end_date=series_end_date.isoformat(), today=today)
                    st.success(tr("Série atualizada; o histórico foi preservado."))
                    st.rerun()
                except ValueError as exc:
                    st.error(tr(str(exc)))
            confirm_cancel_series = st.checkbox(tr("Confirmo encerrar esta série e cancelar apenas ocorrências futuras."), key=f"confirm_cancel_series_{series_id}")
            if st.button(tr("Encerrar recorrência"), key=f"cancel_series_{series_id}", disabled=not confirm_cancel_series):
                with db() as conn:
                    cancel_recurrence_series(conn, int(series_id), today=today)
                st.success(tr("Série encerrada; lançamentos já realizados foram mantidos."))
                st.rerun()

elif page == "Contas":
    section_header(tr("CONTAS"), tr("Contas e saldos"), tr("Cadastre contas bancárias e acompanhe os saldos calculados pelos lançamentos."))
    with st.expander(tr("＋ Adicionar conta"), expanded=False):
        with st.form("add_account", clear_on_submit=True):
            a,b,c = st.columns(3)
            name = a.text_input(tr("Nome da conta"), placeholder=tr("Ex.: Conta salário"), max_chars=100)
            account_type = b.text_input(tr("Tipo"), placeholder=tr("Ex.: conta corrente"), max_chars=60)
            opening = c.number_input(tr("Saldo inicial (R$)"), step=100.0, format="%.2f")
            if st.form_submit_button(tr("Adicionar conta"), type="primary"):
                if not name.strip() or not account_type.strip():
                    st.error(tr("Informe um nome e o tipo da conta."))
                else:
                    with db() as conn:
                        conn.execute("INSERT INTO accounts(name,account_type,opening_balance) VALUES(?,?,?)", (name.strip(), account_type.strip(), opening))
                    st.success(tr("Conta adicionada."))
                    st.rerun()
    if balances.empty:
        st.info(tr("Nenhuma conta cadastrada."))
    else:
        st.metric(tr("Total disponível em todas as contas"), money(float(balances.balance.sum())))
        view = balances.copy()
        view[tr("Saldo inicial")] = view.opening_balance.map(money)
        view[tr("Saldo atual")] = view.balance.map(money)
        st.dataframe(view[["name", "account_type", tr("Saldo inicial"), tr("Saldo atual")]].rename(columns={"name":tr("Conta"), "account_type":tr("Tipo")}), hide_index=True, width="stretch")
        st.caption(tr("Saldo atual inclui movimentações realizadas até hoje e transferências confirmadas. Lançamentos futuros são agendados e não alteram o saldo atual."))
        account_ids = {int(r.id): r.name for r in accounts.itertuples()}
        with st.expander(tr("Editar conta")):
            edit_account_id = st.selectbox(tr("Conta"), list(account_ids), format_func=lambda x: tr(account_ids[x]), key="edit_account_id")
            old_account = accounts.loc[accounts.id == edit_account_id].iloc[0]
            with st.form("edit_account_form"):
                edit_name = st.text_input(tr("Nome da conta"), value=str(old_account.name), max_chars=100)
                edit_type = st.text_input(tr("Tipo"), value=str(old_account.account_type), max_chars=60)
                edit_opening = st.number_input(tr("Saldo inicial (R$)"), value=float(old_account.opening_balance), step=100.0, format="%.2f")
                save_account = st.form_submit_button(tr("Salvar conta"))
            if save_account:
                if not edit_name.strip() or not edit_type.strip():
                    st.error(tr("Informe um nome e o tipo da conta."))
                else:
                    with db() as conn:
                        conn.execute("UPDATE accounts SET name=?,account_type=?,opening_balance=? WHERE id=?", (edit_name.strip(),edit_type.strip(),edit_opening,int(edit_account_id)))
                    st.success(tr("Conta atualizada."))
                    st.rerun()
        st.subheader(tr("Histórico de movimentações da conta"))
        history_account_id = st.selectbox(tr("Conta"), list(account_ids), format_func=lambda x: tr(account_ids[x]), key="account_history_id")
        movements = []
        for tx in txs[txs.account_id == history_account_id].itertuples():
            signed = float(tx.amount) if tx.kind == "Receita" else -float(tx.amount)
            movements.append({tr("Data"):tx.tx_date,tr("Descrição"):tx.description,tr("Tipo"):tr(tx.kind),tr("Valor (R$)"):money(signed)})
        with db() as conn:
            transfer_rows = conn.execute("""SELECT t.tx_date,t.amount,t.description,t.from_account_id,t.to_account_id,
                a.name AS from_name,b.name AS to_name FROM transfers t
                JOIN accounts a ON a.id=t.from_account_id JOIN accounts b ON b.id=t.to_account_id
                WHERE t.from_account_id=? OR t.to_account_id=? ORDER BY t.tx_date DESC,t.id DESC""", (int(history_account_id),int(history_account_id))).fetchall()
        for transfer in transfer_rows:
            outgoing = int(transfer["from_account_id"]) == int(history_account_id)
            other = transfer["to_name"] if outgoing else transfer["from_name"]
            value = -float(transfer["amount"]) if outgoing else float(transfer["amount"])
            movements.append({tr("Data"):transfer["tx_date"],tr("Descrição"):f"{tr('Transferência')} · {other}",tr("Tipo"):tr("Transferência"),tr("Valor (R$)"):money(value)})
        if movements:
            st.dataframe(pd.DataFrame(movements).sort_values(tr("Data"), ascending=False), hide_index=True, width="stretch")
        else:
            st.info(tr("Nenhuma movimentação encontrada com esses filtros."))
        st.subheader(tr("Transferências"))
        if len(account_ids) < 2:
            st.info(tr("Cadastre pelo menos duas contas para transferir dinheiro entre elas."))
        else:
            with st.form("transfer_form", clear_on_submit=True):
                ta,tb,tc = st.columns(3)
                from_id = ta.selectbox(tr("Conta de origem"), list(account_ids), format_func=lambda x: tr(account_ids[x]))
                possible_destinations = [i for i in account_ids if i != from_id]
                to_id = tb.selectbox(tr("Conta de destino"), possible_destinations, format_func=lambda x: tr(account_ids[x]))
                transfer_amount = tc.number_input(tr("Valor da transferência (R$)"), min_value=0.01, step=10.0, format="%.2f")
                td,te,tf = st.columns(3)
                transfer_date = td.date_input(tr("Data"), value=today)
                transfer_description = te.text_input(tr("Descrição da transferência"), max_chars=160)
                transfer_notes = tf.text_input(tr("Observações (opcional)"), max_chars=500)
                submit_transfer = st.form_submit_button(tr("Registrar transferência"), type="primary")
            if submit_transfer:
                try:
                    with db() as conn:
                        add_transfer(conn, from_id, to_id, transfer_amount, transfer_date.isoformat(), transfer_description or "Transferência entre contas", transfer_notes)
                    st.success(tr("Transferência registrada sem contabilizar como receita ou despesa."))
                    st.rerun()
                except ValueError as exc:
                    st.error(tr(str(exc)))
        with db() as conn:
            all_transfers = conn.execute("""SELECT t.tx_date,t.description,t.amount,a.name AS source,b.name AS destination
                FROM transfers t JOIN accounts a ON a.id=t.from_account_id JOIN accounts b ON b.id=t.to_account_id
                ORDER BY t.tx_date DESC,t.id DESC""").fetchall()
        if all_transfers:
            transfer_view = pd.DataFrame([{"Data":r["tx_date"],"Descrição":r["description"],"Origem":r["source"],"Destino":r["destination"],"Valor (R$)":money(r["amount"])} for r in all_transfers])
            st.dataframe(transfer_view, hide_index=True, width="stretch")
        with st.expander(tr("Remover uma conta")):
            del_id = st.selectbox(tr("Conta"), list(account_ids), format_func=lambda x: tr(account_ids[x]), key="del_account")
            st.warning(tr("A conta não poderá ser removida enquanto houver transferências ou recorrências ativas vinculadas. Lançamentos comuns permanecerão no histórico."))
            confirm_account_delete = st.checkbox(tr("Confirmo remover esta conta."), key="confirm_account_delete")
            if st.button(tr("Remover conta selecionada"), disabled=not confirm_account_delete):
                with db() as conn:
                    linked = conn.execute("SELECT COUNT(*) FROM transfers WHERE from_account_id=? OR to_account_id=?", (int(del_id),int(del_id))).fetchone()[0]
                    active_recurring = conn.execute("SELECT COUNT(*) FROM recurrence_series WHERE account_id=? AND active=1", (int(del_id),)).fetchone()[0]
                    if active_recurring:
                        st.error(tr("Encerre as recorrências ativas desta conta antes de removê-la."))
                    elif linked:
                        st.error(tr("Não é possível excluir uma conta com transferências registradas. Preserve o histórico ou arquive a conta."))
                    else:
                        conn.execute("DELETE FROM accounts WHERE id=?", (del_id,))
                        st.warning(tr("Conta removida. Lançamentos associados permanecem no histórico sem vínculo de conta."))
                        st.rerun()

elif page == "Planejamento financeiro":
    section_header("PLANEJAMENTO", tr("Planejamento financeiro"), tr("Defina limites mensais e acompanhe metas de economia."))
    budget_month_date = st.date_input(tr("Mês do orçamento"), value=today.replace(day=1), key="budget_month")
    budget_month = budget_month_date.strftime("%Y-%m")
    period_end = min(today, (budget_month_date.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
    month_actual = txs[(txs.tx_date.astype(str).str.startswith(budget_month)) & (txs.tx_date.astype(str) <= period_end.isoformat()) & (txs.kind == "Despesa")] if not txs.empty else txs
    total_actual = float(month_actual.amount.sum()) if not month_actual.empty else 0.0
    with db() as conn:
        budget_rows = conn.execute("SELECT category,limit_amount FROM budgets WHERE month=? ORDER BY category", (budget_month,)).fetchall()
    budget_map = {str(r["category"]):float(r["limit_amount"]) for r in budget_rows}
    overall_limit = budget_map.get("", 0.0)
    b1,b2 = st.columns(2)
    b1.metric(tr("Gasto realizado"), money(total_actual))
    b2.metric(tr("Restante do orçamento"), money(max(0.0,overall_limit-total_actual)) if overall_limit else "—")
    if overall_limit:
        ratio = total_actual / overall_limit
        st.progress(min(ratio,1.0), text=f"{ratio:.0%} {tr('do orçamento total')}")
        if ratio >= 1:
            st.error(tr("Orçamento ultrapassado."))
        elif ratio >= .8:
            st.warning(tr("Você está próximo do limite de orçamento."))
    with st.expander(tr("Orçamento geral"), expanded=not bool(overall_limit)):
        with st.form("total_budget_form"):
            total_limit_input = st.number_input(tr("Limite total mensal (R$)"), min_value=0.01, value=max(overall_limit,100.0), step=100.0, format="%.2f")
            save_total_budget = st.form_submit_button(tr("Salvar limite total"), type="primary")
        if save_total_budget:
            try:
                with db() as conn:
                    upsert_budget(conn,budget_month,"",total_limit_input)
                st.success(tr("Orçamento salvo."))
                st.rerun()
            except ValueError as exc:
                st.error(tr(str(exc)))
    with st.expander(tr("Limite por categoria")):
        with st.form("category_budget_form", clear_on_submit=True):
            category_budget = st.text_input(tr("Categoria"), max_chars=100)
            category_limit = st.number_input(tr("Limite por categoria (R$)"), min_value=0.01, step=50.0, format="%.2f")
            save_category_budget = st.form_submit_button(tr("Salvar limite da categoria"))
        if save_category_budget:
            if not category_budget.strip():
                st.error(tr("Informe uma categoria."))
            else:
                with db() as conn:
                    upsert_budget(conn,budget_month,category_budget.strip(),category_limit)
                st.success(tr("Orçamento salvo."))
                st.rerun()
    if budget_map:
        category_budget_rows=[]
        for category_name, limit_amount in budget_map.items():
            if not category_name:
                continue
            actual=float(month_actual.loc[month_actual.category==category_name,"amount"].sum()) if not month_actual.empty else 0.0
            category_budget_rows.append({tr("Categoria"):tr_category(category_name),tr("Planejado"):money(limit_amount),tr("Realizado"):money(actual),tr("Restante do orçamento"):money(max(0.0,limit_amount-actual))})
            ratio=actual/limit_amount if limit_amount else 0
            if ratio >= 1:
                st.error(f"{tr_category(category_name)}: {tr('Orçamento ultrapassado.')}")
            elif ratio >= .8:
                st.warning(f"{tr_category(category_name)}: {tr('Você está próximo do limite de orçamento.')}")
        if category_budget_rows:
            st.dataframe(pd.DataFrame(category_budget_rows),hide_index=True,width="stretch")
    st.subheader(tr("Metas de economia"))
    with st.expander(tr("Nova meta"), expanded=False):
        with st.form("new_goal_form", clear_on_submit=True):
            ga,gb,gc=st.columns(3)
            goal_name=ga.text_input(tr("Nome da meta"),max_chars=100)
            goal_target=gb.number_input(tr("Valor desejado (R$)"),min_value=0.01,step=100.0,format="%.2f")
            goal_deadline=gc.date_input(tr("Prazo"),value=today+timedelta(days=365))
            if st.form_submit_button(tr("Criar meta"),type="primary"):
                try:
                    with db() as conn:
                        save_goal(conn,goal_name,goal_target,0.0,goal_deadline.isoformat())
                    st.success(tr("Meta criada."))
                    st.rerun()
                except ValueError as exc:
                    st.error(tr(str(exc)))
    with db() as conn:
        goals=conn.execute("SELECT * FROM savings_goals WHERE is_active=1 ORDER BY deadline,id").fetchall()
    if goals:
        for goal in goals:
            amount_saved=float(goal["current_amount"])
            target=float(goal["target_amount"])
            fraction=min(amount_saved/target,1.0) if target else 0.0
            st.markdown(f"**{html.escape(goal['name'])}** · {money(amount_saved)} / {money(target)} · {tr('Prazo')}: {goal['deadline']}")
            st.progress(fraction,text=f"{fraction:.0%}")
        with st.expander(tr("Atualizar meta")):
            goal_options={int(g["id"]):g for g in goals}
            goal_id=st.selectbox(tr("Nome da meta"),list(goal_options),format_func=lambda i:goal_options[i]["name"],key="goal_update_id")
            selected_goal=goal_options[goal_id]
            with st.form("goal_update_form"):
                saved_amount=st.number_input(tr("Valor já guardado (R$)"),min_value=0.0,value=float(selected_goal["current_amount"]),step=50.0,format="%.2f")
                updated_target=st.number_input(tr("Valor desejado (R$)"),min_value=0.01,value=float(selected_goal["target_amount"]),step=100.0,format="%.2f")
                updated_deadline=st.date_input(tr("Prazo"),value=date.fromisoformat(selected_goal["deadline"]))
                save_goal_button=st.form_submit_button(tr("Atualizar meta"))
            if save_goal_button:
                try:
                    with db() as conn:
                        save_goal(conn,selected_goal["name"],updated_target,saved_amount,updated_deadline.isoformat(),goal_id)
                    st.success(tr("Meta atualizada."))
                    st.rerun()
                except ValueError as exc:
                    st.error(tr(str(exc)))
    else:
        st.info(tr("Crie uma meta para acompanhar seu progresso de economia."))

elif page == "Relatórios":
    section_header("ANÁLISES", tr("Relatórios"), tr("Analise períodos e exporte os dados usando os filtros selecionados."))
    report_mode=st.radio(tr("Período"),[tr("Mensal"),tr("Anual"),tr("Personalizado")],horizontal=True)
    if report_mode==tr("Mensal"):
        chosen_report_month=st.date_input(tr("Mês"),value=today.replace(day=1),key="report_month")
        period_start=chosen_report_month.replace(day=1)
        period_end=(period_start.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1)
    elif report_mode==tr("Anual"):
        years=sorted(set(pd.to_datetime(txs.tx_date,errors="coerce").dropna().dt.year.tolist()+[today.year]),reverse=True) if not txs.empty else [today.year]
        selected_year=st.selectbox(tr("Ano"),years)
        period_start=date(int(selected_year),1,1)
        period_end=date(int(selected_year),12,31)
    else:
        ra,rb=st.columns(2)
        period_start=ra.date_input(tr("Data inicial"),value=today.replace(day=1),key="report_start")
        period_end=rb.date_input(tr("Data final"),value=today,key="report_end")
    if period_start>period_end:
        st.error(tr("A data inicial deve ser anterior à data final."))
    else:
        type_choices={tr(v):v for v in ["Receita","Despesa"]}
        fc1,fc2,fc3=st.columns(3)
        report_types=[type_choices[v] for v in fc1.multiselect(tr("Filtrar por tipo"),list(type_choices),default=list(type_choices))]
        report_categories=sorted(txs.category.dropna().astype(str).unique().tolist()) if not txs.empty else []
        picked_categories=fc2.multiselect(tr("Filtrar por categoria"),report_categories,default=report_categories,format_func=tr_category)
        report_accounts={int(r.id):r.name for r in accounts.itertuples()} if not accounts.empty else {}
        picked_accounts=fc3.multiselect(tr("Filtrar por conta"),list(report_accounts),default=list(report_accounts),format_func=lambda x:tr(report_accounts[x]))
        report_data=txs.copy()
        if not report_data.empty:
            report_data=report_data[(report_data.tx_date.astype(str)>=period_start.isoformat())&(report_data.tx_date.astype(str)<=period_end.isoformat())]
            report_data=report_data[report_data.kind.isin(report_types)&report_data.category.isin(picked_categories)]
            if picked_accounts:
                report_data=report_data[report_data.account_id.isin(picked_accounts)]
            else:
                report_data=report_data.iloc[0:0]
        actual_data=report_data[report_data.tx_date.astype(str)<=today.isoformat()] if not report_data.empty else report_data
        income=float(actual_data.loc[actual_data.kind=="Receita","amount"].sum()) if not actual_data.empty else 0.0
        expenses=float(actual_data.loc[actual_data.kind == "Despesa","amount"].sum()) if not actual_data.empty else 0.0
        savings_rate=(income-expenses)/income if income else 0.0
        mc1,mc2,mc3=st.columns(3)
        mc1.metric(tr("Receitas"),money(income))
        mc2.metric(tr("Gastos"),money(expenses))
        mc3.metric(tr("Taxa de economia"),f"{savings_rate:.1%}")
        if not report_data.empty and (report_data.tx_date.astype(str)>today.isoformat()).any():
            st.info(tr("As movimentações futuras são agendadas e não entram no saldo atual."))
        if not actual_data.empty:
            monthly=actual_data.copy()
            monthly["month"]=monthly.tx_date.astype(str).str[:7]
            monthly["expense"]=monthly.apply(lambda r:float(r.amount) if r.kind == "Despesa" else 0.0,axis=1)
            monthly["income"]=monthly.apply(lambda r:float(r.amount) if r.kind=="Receita" else 0.0,axis=1)
            trend=monthly.groupby("month",as_index=False)[["income","expense"]].sum()
            fig=px.bar(trend,x="month",y=["income","expense"],barmode="group",title=tr("Comparação entre meses"),labels={"month":tr("Mês"),"value":tr("Valor (R$)"),"variable":tr("Tipo")},color_discrete_map={"income":"#087f5b","expense":"#db6868"})
            fig.update_layout(paper_bgcolor="white",plot_bgcolor="white",margin=dict(l=0,r=0,t=45,b=0),legend_title_text="")
            st.plotly_chart(fig,width="stretch")
            expense_categories=actual_data[actual_data.kind == "Despesa"].groupby("category",as_index=False).amount.sum().sort_values("amount",ascending=False)
            if not expense_categories.empty:
                c1,c2=st.columns(2)
                with c1:
                    fig=px.pie(expense_categories,values="amount",names="category",hole=.55,title=tr("Gastos por categoria"),color_discrete_sequence=["#087f5b","#e6a23c","#db6868","#7da7a0","#6e8fc7"])
                    st.plotly_chart(fig,width="stretch")
                with c2:
                    st.markdown("#### "+tr("Maiores despesas"))
                    largest=actual_data[actual_data.kind == "Despesa"].sort_values("amount",ascending=False).head(10).copy()
                    largest[tr("Valor (R$)")]=largest.amount.map(money)
                    st.dataframe(largest[["tx_date","description","category",tr("Valor (R$)")]].rename(columns={"tx_date":tr("Data"),"description":tr("Descrição"),"category":tr("Categoria")}),hide_index=True,width="stretch")
                period_days=(period_end-period_start).days+1
                previous_start=period_start-timedelta(days=period_days)
                previous_end=period_start-timedelta(days=1)
                previous_data=txs.copy()
                previous_data=previous_data[(previous_data.tx_date.astype(str)>=previous_start.isoformat())&(previous_data.tx_date.astype(str)<=previous_end.isoformat())]
                previous_data=previous_data[previous_data.kind.isin(report_types)&previous_data.category.isin(picked_categories)&previous_data.account_id.isin(picked_accounts)] if not previous_data.empty else previous_data
                if not previous_data.empty:
                    previous_data=previous_data[previous_data.kind == "Despesa"]
                previous_totals=previous_data.groupby("category").amount.sum().to_dict() if not previous_data.empty else {}
                current_totals=expense_categories.set_index("category").amount.to_dict()
                growth_rows=[]
                for category_name,current_amount in current_totals.items():
                    previous_amount=float(previous_totals.get(category_name,0.0))
                    change=float(current_amount)-previous_amount
                    growth_rows.append({tr("Categoria"):tr_category(category_name),tr("Período anterior"):money(previous_amount),tr("Gasto atual"):money(float(current_amount)),tr("Variação"):money(change),tr("Variação percentual"):f"{change/previous_amount:.1%}" if previous_amount else (tr("Novo") if current_amount else "—"),"_delta":change})
                growth_rows.sort(key=lambda item:item["_delta"],reverse=True)
                for item in growth_rows:
                    item.pop("_delta")
                st.subheader(tr("Categorias com maior crescimento de gastos"))
                st.dataframe(pd.DataFrame(growth_rows).head(10),hide_index=True,width="stretch")
            daily=actual_data.copy()
            daily["date"]=pd.to_datetime(daily.tx_date)
            daily["net"]=daily.apply(lambda r:float(r.amount) if r.kind=="Receita" else -float(r.amount),axis=1)
            daily=daily.groupby("date",as_index=False).net.sum().sort_values("date")
            daily["cumulative_net"]=daily.net.cumsum()
            fig=px.line(daily,x="date",y="cumulative_net",markers=True,title=tr("Fluxo líquido acumulado"),labels={"date":tr("Data"),"cumulative_net":tr("Fluxo líquido acumulado")})
            fig.update_traces(line_color="#087f5b")
            st.plotly_chart(fig,width="stretch")
            with db() as conn:
                report_snapshots=conn.execute("SELECT snapshot_date,exchange,SUM(quantity*price) AS market_value FROM portfolio_snapshots WHERE snapshot_date BETWEEN ? AND ? GROUP BY snapshot_date,exchange ORDER BY snapshot_date",(period_start.isoformat(),period_end.isoformat())).fetchall()
            if report_snapshots:
                wealth_series=pd.DataFrame([dict(row) for row in report_snapshots])
                wealth_series["snapshot_date"]=pd.to_datetime(wealth_series.snapshot_date)
                fig=px.line(wealth_series,x="snapshot_date",y="market_value",color="exchange",markers=True,title=tr("Evolução do patrimônio investido"),labels={"snapshot_date":tr("Data"),"market_value":tr("Valor estimado"),"exchange":tr("Bolsa / mercado")})
                st.plotly_chart(fig,width="stretch")
                st.caption(tr("O histórico de carteira começa no primeiro dia em que a carteira é consultada após ativar esta funcionalidade; não recria cotações antigas."))
        else:
            st.info(tr("Nenhum dado para exportar."))
        export_frame=report_data[["tx_date","description","kind","category","account","amount","is_recurring","recurrence"]].copy() if not report_data.empty else pd.DataFrame(columns=["tx_date","description","kind","category","account","amount","is_recurring","recurrence"])
        export_frame=export_frame.rename(columns={"tx_date":tr("Data"),"description":tr("Descrição"),"kind":tr("Tipo"),"category":tr("Categoria"),"account":tr("Conta"),"amount":tr("Valor (R$)"),"is_recurring":tr("Recorrente"),"recurrence":tr("Frequência")})
        export_frame[tr("Valor (R$)")]=pd.to_numeric(export_frame[tr("Valor (R$)")],errors="coerce").round(2)
        st.subheader(tr("Exportar relatório"))
        ex1,ex2,ex3=st.columns(3)
        range_name=f"{period_start.isoformat()}_{period_end.isoformat()}"
        ex1.download_button(tr("Exportar CSV"),data=csv_bytes(export_frame),file_name=f"relatorio-{range_name}.csv",mime="text/csv")
        ex2.download_button(tr("Exportar Excel"),data=excel_bytes(export_frame),file_name=f"relatorio-{range_name}.xlsx",mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        ex3.download_button(tr("Exportar PDF"),data=pdf_bytes(export_frame,tr("Relatório"),f"{period_start.isoformat()} a {period_end.isoformat()}",tr("Nenhum dado para exportar.")),file_name=f"relatorio-{range_name}.pdf",mime="application/pdf")

elif page == "Configurações":
    section_header("CONTA E DADOS", "Configurações", "Gerencie seu perfil, credenciais e cópias de segurança.")
    _render_profile_and_backup(ACTIVE_USER)

else:
    section_header(tr("MERCADO"), tr("Ações e investimentos"), tr("Acompanhe ativos populares da B3 e sua carteira pessoal."))
    st.info(tr("Cotações são obtidas de uma fonte pública externa (Yahoo Finance), podem atrasar ou falhar e não representam recomendação de investimento."), icon="ℹ️")
    tab_popular, tab_portfolio, tab_operations = st.tabs([tr("Ações populares"), tr("Minha carteira"), tr("Operações de investimento")])
    with tab_popular:
        st.markdown("#### " + tr("Seus ativos acompanhados"))
        with st.expander(tr("＋ Adicionar ativo para acompanhar"), expanded=False):
            with st.form("watchlist_form", clear_on_submit=True):
                a,b,c,d=st.columns(4)
                new_ticker=a.text_input(tr("Ticker"), placeholder=tr("Ex.: PETR4")).strip().upper()
                new_company=b.text_input(tr("Nome do ativo/empresa"), placeholder=tr("Ex.: Petrobras"), max_chars=120)
                exchange_labels={tr("B3 / Brasil"):"B3",tr("EUA"):"US"}
                new_exchange=exchange_labels[c.selectbox(tr("Bolsa / mercado"),list(exchange_labels))]
                new_asset_type=d.text_input(tr("Tipo de ativo"), placeholder=tr("Ex.: Ação / ETF"), max_chars=60)
                if st.form_submit_button(tr("Adicionar à lista"),type="primary"):
                    if not re.fullmatch(r"[A-Z0-9.^=-]{1,20}", new_ticker):
                        st.error(tr("Ticker inválido. Use até 20 letras maiúsculas, números ou . ^ = -."))
                    else:
                        with db() as conn:
                            conn.execute("INSERT INTO watchlist(ticker,company,exchange,asset_type) VALUES(?,?,?,?) ON CONFLICT(ticker) DO UPDATE SET company=excluded.company,exchange=excluded.exchange,asset_type=excluded.asset_type",(new_ticker,new_company.strip(),new_exchange,new_asset_type.strip()))
                        st.success(tr("Ativo adicionado à lista."))
                        st.rerun()
        watchlist_info={row.ticker:row for row in watchlist.itertuples()}
        st.caption(tr("Valores B3 em reais; mercado dos EUA em dólares."))
        market_options=list(dict.fromkeys(list(POPULAR)+list(watchlist.ticker)))
        market_label=lambda symbol: f"{symbol} · {tr(watchlist_info[symbol].company or POPULAR.get(symbol,symbol)) if symbol in watchlist_info else tr(POPULAR.get(symbol,symbol))}"
        if watchlist.empty:
            st.caption(tr("Nenhum ativo acompanhado. Adicione um ticker ou escolha uma sugestão."))
        else:
            watchlist_view=watchlist.copy()
            watchlist_view["exchange"]=watchlist_view.exchange.map(lambda value: tr("B3 / Brasil") if value=="B3" else tr("EUA"))
            st.dataframe(watchlist_view[["ticker","company","exchange","asset_type"]].rename(columns={"ticker":tr("Ticker"),"company":tr("Nome do ativo/empresa"),"exchange":tr("Bolsa / mercado"),"asset_type":tr("Tipo de ativo")}),hide_index=True,width="stretch")
            with st.expander(tr("Remover ativo")):
                ticker_to_remove=st.selectbox(tr("Ticker"),watchlist.ticker.tolist(),key="remove_watchlist_ticker")
                confirm_watchlist_delete = st.checkbox("Confirmo remover este ativo da lista.", key="confirm_watchlist_delete")
                if st.button(tr("Remover ativo"),key="remove_watchlist_button", disabled=not confirm_watchlist_delete):
                    with db() as conn:
                        conn.execute("DELETE FROM watchlist WHERE ticker=?",(ticker_to_remove,))
                    st.session_state["market_assets"]=[symbol for symbol in st.session_state.get("market_assets",[]) if symbol!=ticker_to_remove]
                    st.success(tr("Ativo removido."))
                    st.rerun()
        selected = st.multiselect(tr("Sugestões populares da B3"), market_options, default=list(watchlist.ticker), format_func=market_label, accept_new_options=True, key="market_assets")
        if st.button(tr("Atualizar cotações")):
            quote_for.clear()
        if not selected:
            st.info(tr("Selecione ativos acima ou adicione um ticker à sua lista."))
        else:
            cards = st.columns(3)
            rows=[]
            for idx, ticker in enumerate(selected):
                asset=watchlist_info.get(ticker)
                exchange=asset.exchange if asset is not None else "B3"
                company=(asset.company or POPULAR.get(ticker,ticker)) if asset is not None else POPULAR.get(ticker,ticker)
                q=quote_for(ticker,exchange)
                quote_label = (f"{q['change']:+.2f}% on the last trading day" if CURRENT_LANG == "en" else f"{q['change']:+.2f}% no último pregão") if q["change"] is not None else tr("Cotação indisponível")
                quote_color = "#087f5b" if (q["change"] or 0) >= 0 else "#a63232"
                last_price = market_money(q["last"],exchange) if q["last"] is not None else "—"
                with cards[idx%3]:
                    st.markdown(f"<div class='card'><div class='eyebrow'>{html.escape(str(ticker))}</div><div style='font-weight:700;margin:5px 0 9px'>{html.escape(str(tr(company)))}</div><div style='font:800 1.45rem Manrope'>{html.escape(str(last_price))}</div><div style='color:{quote_color};font-size:.85rem;margin-top:5px'>{html.escape(str(quote_label))}</div></div>", unsafe_allow_html=True)
                rows.append({tr("Ticker"):ticker,tr("Empresa / ativo"):tr(company),tr("Bolsa / mercado"):tr("B3 / Brasil") if exchange=="B3" else tr("EUA"),tr("Último preço"):market_money(q["last"],exchange) if q["last"] is not None else "—",tr("Variação diária"):f"{q['change']:+.2f}%" if q["change"] is not None else "—"})
            st.markdown("#### " + tr("Resumo"))
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            if len(selected)==1:
                asset=watchlist_info.get(selected[0])
                series=sparkline(selected[0],asset.exchange if asset is not None else "B3")
                if series is not None and not series.empty:
                    fig=go.Figure(go.Scatter(x=series.index,y=series.values,mode="lines",line=dict(color="#087f5b",width=2),fill="tozeroy",fillcolor="rgba(8,127,91,.08)"))
                    fig.update_layout(title=f"{selected[0]} · {tr('último mês')}",height=300,margin=dict(l=0,r=0,t=40,b=0),plot_bgcolor="white",paper_bgcolor="white",xaxis_title="",yaxis_title=tr("Preço (R$)" if exchange=="B3" else "Preço (US$)"),font_color="#33413c")
                    st.plotly_chart(fig,width="stretch")
    with tab_portfolio:
        st.markdown("#### " + tr("Posições que você acompanha"))
        with st.expander(tr("＋ Adicionar / atualizar posição"), expanded=False):
            with st.form("holding_form", clear_on_submit=True):
                a,b,c,d=st.columns(4)
                ticker=a.text_input(tr("Ticker"), placeholder=tr("Ex.: PETR4")).upper().strip()
                company=b.text_input(tr("Nome do ativo/empresa"), placeholder=tr("Ex.: Petrobras"), max_chars=120)
                exchange_labels={tr("B3 / Brasil"):"B3",tr("EUA"):"US"}
                exchange=exchange_labels[c.selectbox(tr("Bolsa / mercado"),list(exchange_labels))]
                asset_type=d.text_input(tr("Tipo de ativo"), placeholder=tr("Ex.: Ação / ETF"), max_chars=60)
                e,f,g=st.columns(3)
                quantity=e.number_input(tr("Quantidade de ações/cotas"), min_value=0.0001, step=1.0, format="%.4f")
                avg_cost=f.number_input(tr("Preço médio"), min_value=0.0, step=1.0, format="%.2f")
                manual_price=g.number_input(tr("Preço atual manual"), min_value=0.0, step=1.0, format="%.2f", help=tr("Deixe em zero para usar a cotação automática."))
                h,i=st.columns(2)
                purchase_date=h.text_input(tr("Data da compra (opcional)"),placeholder="YYYY-MM-DD" if CURRENT_LANG=="en" else "AAAA-MM-DD")
                broker=i.text_input(tr("Corretora (opcional)"), max_chars=100)
                notes=st.text_input(tr("Observações (opcional)"), max_chars=1000)
                st.caption(tr("Se o ticker já existir, a posição será substituída pelos valores informados."))
                if st.form_submit_button(tr("Salvar posição"), type="primary"):
                    if not re.fullmatch(r"[A-Z0-9.^=-]{1,20}", ticker): st.error(tr("Ticker inválido. Use até 20 letras maiúsculas, números ou . ^ = -."))
                    elif purchase_date and not valid_iso_date(purchase_date): st.error(tr("Data inválida; use o formato indicado."))
                    else:
                        with db() as conn:
                            conn.execute("INSERT INTO holdings(ticker,quantity,average_cost,company,exchange,asset_type,broker,purchase_date,notes,manual_price) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(ticker) DO UPDATE SET quantity=excluded.quantity,average_cost=excluded.average_cost,company=excluded.company,exchange=excluded.exchange,asset_type=excluded.asset_type,broker=excluded.broker,purchase_date=excluded.purchase_date,notes=excluded.notes,manual_price=excluded.manual_price,updated_at=CURRENT_TIMESTAMP", (ticker,quantity,avg_cost,company.strip(),exchange,asset_type.strip(),broker.strip(),purchase_date.strip(),notes.strip(),manual_price))
                        st.success(tr("Posição salva."))
                        st.rerun()
        if holdings.empty:
            st.info(tr("Adicione uma posição para acompanhar o valor estimado da carteira."))
        else:
            portfolio=[]
            portfolio_market_values={"B3":[],"US":[]}
            for row in holdings.itertuples():
                quote=quote_for(row.ticker,row.exchange)
                price=float(row.manual_price) if row.manual_price and float(row.manual_price)>0 else quote["last"]
                market=price*row.quantity if price is not None else None
                cost=row.average_cost*row.quantity
                if market is not None: portfolio_market_values[row.exchange if row.exchange in portfolio_market_values else "US"].append(market)
                portfolio.append({tr("Ticker"):row.ticker,tr("Nome do ativo/empresa"):tr(row.company or POPULAR.get(row.ticker,row.ticker)),tr("Bolsa / mercado"):tr("B3 / Brasil") if row.exchange=="B3" else tr("EUA"),tr("Tipo de ativo"):tr(row.asset_type),tr("Corretora (opcional)"):row.broker,tr("Data da compra (opcional)"):row.purchase_date,tr("Quantidade"):row.quantity,tr("Preço médio"):market_money(row.average_cost,row.exchange),tr("Preço atual manual"):market_money(row.manual_price,row.exchange) if row.manual_price else "—",tr("Preço de mercado"):market_money(price,row.exchange) if price is not None else "—",tr("Custo informado"):market_money(cost,row.exchange),tr("Valor estimado"):market_money(market,row.exchange) if market is not None else "—",tr("Resultado estimado"):market_money(market-cost,row.exchange) if market is not None else "—",tr("Observações (opcional)"):row.notes})
            st.dataframe(pd.DataFrame(portfolio), hide_index=True, width="stretch")
            if portfolio_market_values["B3"] or portfolio_market_values["US"]:
                metric_cols=st.columns(sum(bool(values) for values in portfolio_market_values.values()))
                metric_index=0
                for exchange_code,label in (("B3", "B3 / Brasil"),("US","EUA")):
                    values=portfolio_market_values[exchange_code]
                    if values:
                        metric_cols[metric_index].metric(f'{tr("Valor estimado com cotações disponíveis")} · {tr(label)}', market_money(sum(values),exchange_code))
                        metric_index+=1
            with st.expander(tr("Remover posição")):
                ticker_del=st.selectbox(tr("Ticker"), holdings.ticker.tolist())
                confirm_holding_delete = st.checkbox("Confirmo remover esta posição da carteira.", key="confirm_holding_delete")
                if st.button(tr("Remover ticker"), disabled=not confirm_holding_delete):
                    with db() as conn:
                        conn.execute("DELETE FROM holdings WHERE ticker=?", (ticker_del,))
                    st.rerun()

    with tab_operations:
        st.caption(tr("Compra ou venda atualiza quantidade e preço médio."))
        with st.form("investment_operation_form", clear_on_submit=True):
            op_a, op_b, op_c = st.columns(3)
            operation_ticker = op_a.text_input(tr("Ticker"), placeholder=tr("Ex.: PETR4")).strip().upper()
            operation_kind = {tr("Compra"):"Compra",tr("Venda"):"Venda"}[op_b.selectbox(tr("Tipo"),[tr("Compra"),tr("Venda")])]
            operation_date = op_c.date_input(tr("Data"),value=today)
            op_d, op_e, op_f = st.columns(3)
            operation_quantity = op_d.number_input(tr("Quantidade"),min_value=0.0001,step=1.0,format="%.4f")
            operation_price = op_e.number_input(tr("Preço por unidade"),min_value=0.0,step=1.0,format="%.4f")
            operation_fee = op_f.number_input(tr("Taxa/corretagem (R$)"),min_value=0.0,step=1.0,format="%.2f")
            op_g, op_h, op_i = st.columns(3)
            operation_company = op_g.text_input(tr("Nome do ativo/empresa"),max_chars=120)
            operation_exchange = {tr("B3 / Brasil"):"B3",tr("EUA"):"US"}[op_h.selectbox(tr("Bolsa / mercado"),[tr("B3 / Brasil"),tr("EUA")],key="operation_exchange")]
            operation_asset_type = op_i.text_input(tr("Tipo de ativo"),value="Ação / ETF",max_chars=60)
            operation_broker = st.text_input(tr("Corretora (opcional)"),max_chars=100,key="operation_broker")
            operation_notes = st.text_input(tr("Observações (opcional)"),max_chars=500,key="operation_notes")
            submit_operation = st.form_submit_button(tr("Registrar operação"),type="primary")
        if submit_operation:
            if not re.fullmatch(r"[A-Z0-9.^=-]{1,20}",operation_ticker):
                st.error(tr("Ticker inválido. Use até 20 letras maiúsculas, números ou . ^ = -."))
            else:
                try:
                    with db() as conn:
                        add_investment_operation(conn,operation_ticker,operation_kind,operation_quantity,operation_price,operation_fee,operation_date.isoformat(),operation_company,operation_exchange,operation_asset_type,operation_broker,operation_notes)
                    st.success(tr("Operação salva."))
                    st.rerun()
                except ValueError as exc:
                    st.error(tr(str(exc)))
        with db() as conn:
            operation_rows = investment_operations(conn)
        if operation_rows:
            history = pd.DataFrame([dict(row) for row in operation_rows])
            history = history.rename(columns={"operation_date":tr("Data"),"ticker":tr("Ticker"),"operation":tr("Tipo"),"quantity":tr("Quantidade"),"price":tr("Preço por unidade"),"fee":tr("Taxa/corretagem (R$)"),"notes":tr("Observações (opcional)")})
            st.subheader(tr("Histórico de operações"))
            st.dataframe(history[[tr("Data"),tr("Ticker"),tr("Tipo"),tr("Quantidade"),tr("Preço por unidade"),tr("Taxa/corretagem (R$)"),tr("Observações (opcional)")]],hide_index=True,width="stretch")
        if not holdings.empty:
            allocation=[]
            by_market={"B3":[],"US":[]}
            snapshot_values=[]
            for holding in holdings.itertuples():
                quote=quote_for(holding.ticker,holding.exchange)
                price=float(holding.manual_price) if holding.manual_price and float(holding.manual_price)>0 else quote["last"]
                if price is None:
                    continue
                source="manual" if holding.manual_price and float(holding.manual_price)>0 else "automatica"
                snapshot_values.append((holding.ticker,today.isoformat(),float(holding.quantity),float(price),holding.exchange,source))
                market_value=float(price)*float(holding.quantity)
                allocation.append({"company":holding.company or holding.ticker,"asset_type":holding.asset_type or "Outro","exchange":holding.exchange,"market_value":market_value,"cost":float(holding.average_cost)*float(holding.quantity),"manual":bool(holding.manual_price and float(holding.manual_price)>0)})
                by_market[holding.exchange if holding.exchange in by_market else "US"].append(allocation[-1])
            if snapshot_values:
                with db() as conn:
                    for snapshot in snapshot_values:
                        save_portfolio_snapshot(conn,*snapshot)
            if allocation:
                st.subheader(tr("Alocação e rentabilidade estimada"))
                for market_code,market_label in (("B3","B3 / Brasil"),("US","EUA")):
                    positions=by_market[market_code]
                    if not positions:
                        continue
                    total_value=sum(p["market_value"] for p in positions)
                    total_cost=sum(p["cost"] for p in positions)
                    delta=total_value-total_cost
                    metric_a,metric_b,metric_c=st.columns(3)
                    metric_a.metric(f'{tr("Valor atual da carteira")} · {tr(market_label)}',market_money(total_value,market_code))
                    metric_b.metric(tr("Valor investido"),market_money(total_cost,market_code))
                    metric_c.metric(tr("Rentabilidade (%)"),f"{(delta/total_cost):.2%}" if total_cost else "—",delta=market_money(delta,market_code) if total_cost else None)
                    alloc_df=pd.DataFrame(positions)
                    alloc_left,alloc_right=st.columns(2)
                    with alloc_left:
                        fig=px.pie(alloc_df,values="market_value",names="asset_type",hole=.55,title=tr("Distribuição por tipo de ativo"))
                        st.plotly_chart(fig,width="stretch")
                    with alloc_right:
                        fig=px.pie(alloc_df,values="market_value",names="company",hole=.55,title=tr("Distribuição por empresa"))
                        st.plotly_chart(fig,width="stretch")
                if any(p["manual"] for p in allocation):
                    st.info(tr("Preços manuais são identificados separadamente; cotações podem estar atrasadas."))
            with db() as conn:
                snapshot_rows=conn.execute("SELECT snapshot_date,exchange,SUM(quantity*price) AS market_value FROM portfolio_snapshots GROUP BY snapshot_date,exchange ORDER BY snapshot_date").fetchall()
            if snapshot_rows:
                snapshots=pd.DataFrame([dict(row) for row in snapshot_rows])
                snapshots["snapshot_date"]=pd.to_datetime(snapshots.snapshot_date)
                st.subheader(tr("Histórico de evolução da carteira"))
                fig=px.line(snapshots,x="snapshot_date",y="market_value",color="exchange",markers=True,labels={"snapshot_date":tr("Data"),"market_value":tr("Valor estimado"),"exchange":tr("Bolsa / mercado")},title=tr("Evolução do patrimônio investido"))
                st.plotly_chart(fig,width="stretch")
                st.caption(tr("O histórico de carteira começa no primeiro dia em que a carteira é consultada após ativar esta funcionalidade; não recria cotações antigas."))

st.divider()
st.markdown(f"<div class='small-note'>{tr('Ferramenta de organização pessoal. Não é serviço bancário nem recomendação de investimento. Confira os lançamentos e cotações antes de tomar decisões.')}</div>", unsafe_allow_html=True)
