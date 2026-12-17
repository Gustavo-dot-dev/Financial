"""Entry point do Streamlit, compatível com os dois layouts já usados no repositório."""

import runpy
import sys
import types
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
project_path = str(PROJECT_ROOT)
if project_path in sys.path:
    sys.path.remove(project_path)
sys.path.insert(0, project_path)

APP_DIR = PROJECT_ROOT / "app"
LEGACY_APP_DIR = PROJECT_ROOT / "Meu Financeiro"

if (APP_DIR / "main.py").is_file() and (APP_DIR / "__init__.py").is_file():
    # Estrutura recomendada: app/main.py, app/finance.py, app/reporting.py.
    APP_ENTRY = APP_DIR / "main.py"
elif (LEGACY_APP_DIR / "main.py").is_file() and (LEGACY_APP_DIR / "__init__.py").is_file():
    # Compatibilidade com a pasta que já está publicada no repositório atual.
    # O diretório contém espaços no nome, por isso o expomos como pacote "app".
    legacy_path = str(LEGACY_APP_DIR)
    if legacy_path not in sys.path:
        sys.path.insert(0, legacy_path)
    package = types.ModuleType("app")
    package.__path__ = [legacy_path]
    package.__package__ = "app"
    package.__file__ = str(LEGACY_APP_DIR / "__init__.py")
    sys.modules["app"] = package
    APP_ENTRY = LEGACY_APP_DIR / "main.py"
else:
    raise ModuleNotFoundError(
        "Não encontrei a aplicação. Coloque app/main.py ou "
        "Meu Financeiro/main.py junto com os arquivos finance.py e reporting.py."
    )

# Executar o script em cada rerun do Streamlit, não apenas importar um módulo cacheado.
runpy.run_path(str(APP_ENTRY), run_name="__main__")
