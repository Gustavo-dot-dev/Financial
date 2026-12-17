Publicação do Meu Financeiro
Antes de publicar
Faça uma cópia do banco SQLite existente e confirme que o backup abre.
Nunca envie financas.db, bancos de usuários, backups, .env ou secrets.toml ao GitHub.
Rode os testes: python -m unittest discover -s tests -v e python -m py_compile main.py app/main.py app/finance.py app/reporting.py.
Use git status --short para revisar tudo o que será versionado.
Estrutura
text
.streamlit/config.toml      Tema do Streamlit
app/main.py                 Aplicação e entrypoint do deploy
app/finance.py              Regras de negócio e migrações SQLite
app/reporting.py            Exportadores CSV, XLSX e PDF
docs/DEPLOY.md              Este guia
tests/test_finance.py       Testes automatizados
main.py                     Atalho local
requirements.txt            Bibliotecas Python
.env.example                Exemplo, sem segredos reais
Enviar ao GitHub
Na pasta do projeto:
Bash
git init
git add .
git status --short
Confirme que a lista não inclui dados financeiros ou credenciais. Depois crie um repositório vazio e conecte:
Bash
git branch -M main
git remote add origin https://github.com/SEU-USUARIO/SEU-REPOSITORIO.git
git add .
git commit -m "Organiza Meu Financeiro"
git push -u origin main
Se um banco já tiver sido enviado em outro momento, removê-lo do commit atual não apaga o histórico do GitHub. Considere os dados expostos comprometidos, revogue segredos associados e remova o histórico conforme a política da sua organização.
Streamlit Community Cloud
Importe o repositório no Streamlit Community Cloud.
Defina app/main.py como o arquivo principal; requirements.txt está na raiz.
Em Secrets, configure MEU_FINANCEIRO_SETUP_TOKEN se existir banco legado com dados.
Mantenha quaisquer outras credenciais fora do repositório.
Atenção: o app usa SQLite em arquivos locais. A plataforma pode recriar o ambiente e descartar o disco; não trate esse armazenamento como persistente para finanças reais. Prefira um servidor com volume persistente, backups externos e controles de acesso. Não inclua um banco real no repositório para contornar isso.
Servidor próprio ou host com disco persistente
Defina no ambiente do serviço (não no código):
MEU_FINANCEIRO_DATA_DIR: diretório privado persistente para autenticação, bancos dos usuários e backups.
MEU_FINANCEIRO_LEGACY_DB: localização do banco legado, se houver.
MEU_FINANCEIRO_SETUP_TOKEN: token forte para proteger o primeiro cadastro quando o banco legado tem dados.
Exemplo em Linux/macOS:
Bash
export MEU_FINANCEIRO_DATA_DIR=/var/lib/meu-financeiro
export MEU_FINANCEIRO_LEGACY_DB=/var/lib/meu-financeiro/financas.db
export MEU_FINANCEIRO_SETUP_TOKEN="$(openssl rand -hex 32)"
pip install -r requirements.txt
streamlit run app/main.py
Garanta que apenas o processo do app e administradores autorizados possam ler a pasta de dados. Use HTTPS, mantenha o sistema operacional atualizado, monitore disponibilidade/espaço em disco e teste periodicamente a restauração de uma cópia externa criptografada. O backup automático interno acontece quando há acesso ao app, portanto não substitui um job externo independente.
Persistência e arquitetura
Cada usuário possui um banco financeiro isolado, mas todos esses arquivos e o banco de autenticação permanecem no diretório local configurado. Use um volume persistente montado no mesmo caminho após reinicializações e implemente cópias fora do servidor. Para múltiplas instâncias, concorrência elevada, replicação ou alta disponibilidade, migre os dados para PostgreSQL e adapte as rotinas de backup e conexão. A aplicação ainda não fornece envio de códigos de recuperação por e-mail/SMS e não se conecta a bancos ou corretoras.
