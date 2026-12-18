import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class AuthenticationUiTests(unittest.TestCase):
    def _signup(self, at, name, username):
        fields = {widget.label: widget for widget in at.text_input}
        fields["Nome"].set_value(name)
        fields["Usuário (3–32 letras, números, ponto, hífen ou sublinhado)"].set_value(username)
        fields["E-mail (opcional)"].set_value("teste@meu-dominio-interno")
        fields["Senha (mínimo 12 caracteres)"].set_value("SenhaForte123!abc")
        fields["Confirme a senha"].set_value("SenhaForte123!abc")
        next(button for button in at.button if button.label == "Criar conta").click().run()
        self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])
        self.assertTrue(at.session_state.get("auth_user_id"))

    def test_register_users_get_separate_database_files(self):
        root = Path(tempfile.mkdtemp(prefix="meu-financeiro-auth-test-"))
        env = {
            "MEU_FINANCEIRO_DATA_DIR": str(root / "private-data"),
            "MEU_FINANCEIRO_LEGACY_DB": str(root / "legacy.sqlite3"),
        }
        with patch.dict(os.environ, env, clear=False):
            at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "main.py"), default_timeout=30).run()
            self._signup(at, "Usuário Um", "usuario_um")
            first_id = at.session_state["auth_user_id"]
            auth_path = root / "private-data" / "autenticacao.sqlite3"
            with sqlite3.connect(auth_path) as conn:
                first = conn.execute("SELECT db_key,password_hash FROM users WHERE id=?", (first_id,)).fetchone()
            self.assertEqual(first[0], "legacy")
            self.assertNotEqual(first[1], "SenhaForte123!abc")
            with sqlite3.connect(root / "legacy.sqlite3") as conn:
                conn.execute("INSERT INTO accounts(name,account_type,opening_balance) VALUES('Corrente','Conta corrente',1000)")
                conn.execute("INSERT INTO transactions(description,amount,kind,category,account_id,tx_date,notes) VALUES(?,?,?,?,?,?,?)", ("Despesa atual",120,"Despesa","Moradia",1,date.today().isoformat(),""))
                conn.execute("INSERT INTO transactions(description,amount,kind,category,account_id,tx_date,notes) VALUES(?,?,?,?,?,?,?)", ("Despesa anterior",80,"Despesa","Moradia",1,(date.today()-timedelta(days=35)).isoformat(),""))
            nav = next(widget for widget in at.radio if widget.label == "NAVEGAÇÃO")
            self.assertNotIn("Gastos inesperados", nav.options)
            nav.set_value("Lançamentos").run()
            self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])
            self.assertIn("Quinto dia útil", [widget.label for widget in at.checkbox])
            fifth = next(widget for widget in at.checkbox if widget.key.startswith("add_tx_fifth_business_day_"))
            fifth.set_value(True).run()
            self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])
            self.assertTrue(any(str(widget.key).startswith("add_tx_end_date_") for widget in at.date_input))
            self.assertNotIn("Último dia útil", [widget.label for widget in at.checkbox])
            fifth = next(widget for widget in at.checkbox if widget.key.startswith("add_tx_fifth_business_day_"))
            fifth.set_value(False).run()
            recurring = next(widget for widget in at.checkbox if widget.key.startswith("add_tx_recurring_"))
            recurring.set_value(True).run()
            self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])
            self.assertIn("Último dia útil", [widget.label for widget in at.checkbox])
            fifth = next(widget for widget in at.checkbox if widget.key.startswith("add_tx_fifth_business_day_"))
            fifth.set_value(True).run()
            next(widget for widget in at.text_input if widget.key == "add_tx_description_0").set_value("Série de teste UI").run()
            next(widget for widget in at.text_input if widget.key == "add_tx_category_0").set_value("Teste").run()
            next(widget for widget in at.number_input if widget.key == "add_tx_amount_0").set_value(25.0).run()
            next(widget for widget in at.selectbox if widget.key == "add_tx_account_0").set_value(1).run()
            next(button for button in at.button if button.key == "save_add_tx_0").click().run()
            self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])
            with sqlite3.connect(root / "legacy.sqlite3") as conn:
                generated = conn.execute("SELECT COUNT(*) FROM transactions WHERE description=? AND recurrence=? AND recurrence_series_id IS NOT NULL AND recurrence_cancelled=0", ("Série de teste UI", "Quinto dia útil")).fetchone()[0]
            self.assertGreater(generated, 1)
            transaction_type_widgets = [widget for widget in at.selectbox if widget.label == "Tipo"]
            self.assertTrue(transaction_type_widgets)
            for widget in transaction_type_widgets:
                self.assertEqual(set(widget.options), {"Receita", "Despesa"})
            nav = next(widget for widget in at.radio if widget.label == "NAVEGAÇÃO")
            nav.set_value("Relatórios").run()
            self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])
            nav = next(widget for widget in at.radio if widget.label == "NAVEGAÇÃO")
            nav.set_value("Planejamento financeiro").run()
            self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])
            language = next(widget for widget in at.selectbox if widget.label == "Idioma / Language")
            language.set_value("English").run()
            nav = next(widget for widget in at.radio if widget.label == "NAVIGATION")
            nav.set_value("Financial planning").run()
            self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])
            self.assertIn("Financial planning", [widget.value for widget in at.title])
            next(button for button in at.button if button.label == "Sair").click().run()
            login_fields = {widget.label: widget for widget in at.text_input}
            login_fields["Usuário"].set_value("usuario_um")
            login_fields["Senha"].set_value("SenhaForte123!abc")
            next(button for button in at.button if button.label == "Entrar").click().run()
            self.assertEqual(at.session_state.get("auth_user_id"), first_id)
            self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])
            next(button for button in at.button if button.label == "Sair").click().run()
            self._signup(at, "Usuário Dois", "usuario_dois")
            second_id = at.session_state["auth_user_id"]
            with sqlite3.connect(auth_path) as conn:
                second = conn.execute("SELECT db_key FROM users WHERE id=?", (second_id,)).fetchone()
            self.assertNotEqual(first[0], second[0])
            self.assertTrue((root / "private-data" / "usuarios" / f"{second[0]}.sqlite3").exists())
            self.assertNotEqual(first_id, second_id)
            self.assertFalse(list(at.exception), [str(e.value) for e in at.exception])


if __name__ == "__main__":
    unittest.main()
