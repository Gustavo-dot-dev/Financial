"""Atalho local/Streamlit Cloud que inicializa o pacote da aplicação."""

import runpy
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
APP_DIR = PROJECT_ROOT / "app"
APP_ENTRY = APP_DIR / "main.py"
APP_PACKAGE = APP_DIR / "__init__.py"

# Streamlit pode executar este arquivo com um sys.path diferente do terminal.
# Priorize explicitamente a raiz deste repositório para imports internos.
project_path = str(PROJECT_ROOT)
if project_path in sys.path:
    sys.path.remove(project_path)
sys.path.insert(0, project_path)

if not APP_PACKAGE.is_file() or not APP_ENTRY.is_file():
    raise ModuleNotFoundError(
        "Não encontrei app/main.py e app/__init__.py ao lado de main.py. "
        "Publique a pasta app/ junto com o entrypoint no repositório."
    )

# run_path executa novamente o código a cada rerun do Streamlit, como se
# app/main.py fosse o entrypoint, mas mantendo a raiz do repositório nos imports.
runpy.run_path(str(APP_ENTRY), run_name="__main__")
