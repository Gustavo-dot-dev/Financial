Meu Financeiro
Aplicação de finanças pessoais construída com Python, Streamlit, SQLite, Pandas, Plotly e yfinance. A implementação mantém o banco legado e as telas existentes, acrescentando autenticação, separação de dados por usuário, planejamento, relatórios e registro de operações de investimento.
Estrutura do projeto
text
.streamlit/config.toml      Tema do Streamlit
app/main.py                 Interface, autenticação e fluxo principal
app/finance.py              Migrações e regras de negócio financeiras
app/reporting.py            Exportação CSV, Excel e PDF
docs/DEPLOY.md              Instruções de publicação e cuidados de dados
tests/test_finance.py       Testes de regras financeiras e exportações
main.py                     Atalho para execução local
requirements.txt            Dependências Python
.env.example                Exemplo de variáveis de ambiente
Os arquivos SQLite reais e os segredos ficam fora do código e não devem ser enviados ao GitHub. A migração cria tabelas novas e acrescenta colunas quando necessário; ela não apaga lançamentos existentes.
Instalar e executar
Requer Python 3.10 ou mais recente. Na pasta do projeto:
Bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app/main.py
streamlit run main.py também funciona como atalho. Para desenvolver com dados descartáveis, copie .env.example, ajuste os caminhos para uma pasta de teste e carregue as variáveis antes de iniciar. Não use um banco real para testar operações destrutivas.
Se já existe um financas.db, faça uma cópia de segurança antes de atualizar e configure MEU_FINANCEIRO_LEGACY_DB apontando para ele. Se o legado tem registros, configure MEU_FINANCEIRO_SETUP_TOKEN antes do primeiro cadastro: isso impede que alguém sem autorização reivindique os dados existentes. O primeiro usuário cadastrado torna-se proprietário do banco legado; novos usuários recebem bancos separados.
O que o sistema oferece
Cadastro e edição de receitas e despesas; busca, filtros por período/categoria/conta, ordenação, lançamentos futuros e séries recorrentes com data final inclusiva. As séries materializam pagamentos/recebimentos no próprio histórico, evitando duplicidades; alterações recalculam o futuro e preservam ocorrências realizadas. Não devem ser criados lançamentos após a data final.
Agendamento mensal no Quinto dia útil ou Último dia útil, calculado de segunda a sexta e excluindo feriados nacionais fixos e a Paixão de Cristo. O calendário federal distingue feriados de pontos facultativos; veja o calendário oficial de feriados nacionais de 2026 e a Lei nº 662/1949.
Contas editáveis com saldo inicial/atual, histórico, total disponível e transferência entre contas que não vira receita ou despesa.
Orçamento mensal geral e por categoria, alertas de limite e metas de economia com prazo e progresso.
Dashboard com previsão de receitas e despesas dos próximos 30 dias; lançamentos programados também aparecem no histórico, relatórios, gráficos e cálculos de saldo somente a partir da data agendada. Relatórios mensais, anuais ou por intervalo incluem gráficos Plotly, comparação de gastos por categoria e exportação CSV, Excel e PDF conforme os filtros escolhidos.
Lista de ativos, preços manuais, tentativa de cotação automática, compra/venda, quantidade, preço médio, alocação e rentabilidade estimada.
Interface em português e inglês, backup do banco por usuário, download e restauração confirmada.
Executar os testes
Bash
python -m unittest discover -s tests -v
python -m py_compile main.py app/main.py app/finance.py app/reporting.py
Os testes automatizados cobrem migração sem apagar registros, recorrência e idempotência, feriados/dias úteis, proteção do histórico, saldos, transferências, limites, metas, compras/vendas, snapshots e exportações. Para testar a interface, use o Streamlit AppTest com MEU_FINANCEIRO_DATA_DIR e MEU_FINANCEIRO_LEGACY_DB apontando para arquivos/pastas temporários.
Limitações conhecidas
O calendário exclui fins de semana e feriados nacionais brasileiros (incluindo a Paixão de Cristo), mas não feriados estaduais, municipais, bancários ou pontos facultativos. Registros legados que apenas tinham a marca “Recorrente” são preservados sem conversão automática, para evitar duplicidades; crie uma série nova após confirmar a programação desejada.
Recorrências são geradas no banco quando criadas; se alguma ocorrência estiver ausente, a aplicação recupera datas futuras quando o usuário abre o app. O sistema não confirma pagamento/recebimento nem se conecta ao banco: os lançamentos agendados são previsões e só afetam o saldo na data configurada.
Cotações yfinance podem falhar ou estar atrasadas. O preço manual é mostrado separadamente; valor de mercado e rentabilidade são estimativas e não constituem orientação financeira.
O histórico de evolução dos investimentos é coletado a partir do primeiro dia em que a carteira é consultada com a nova versão. Não há reconstrução de cotações históricas anteriores para todas as posições.
Ativos em BRL e USD são mostrados em grupos separados; não é feita conversão cambial automática. O cálculo de rentabilidade da posição usa o preço médio cadastrado e não calcula impostos.
Os backups automáticos diários são disparados quando o usuário acessa o app e mantêm até 14 cópias. Para garantir cópias enquanto o serviço estiver parado, configure um backup externo no provedor.
SQLite em arquivos locais é apropriado para uma instância de baixa concorrência com disco persistente. Alta disponibilidade, múltiplas instâncias ou maior concorrência exigem outra arquitetura, como PostgreSQL.
Publicação
O GitHub guarda o código, não o banco privado. Veja o guia de implantação antes de publicar. Não considere o disco local do Streamlit Community Cloud armazenamento persistente para dados financeiros. Use um host com volume persistente, acesso restrito, HTTPS e backups externos testados.
