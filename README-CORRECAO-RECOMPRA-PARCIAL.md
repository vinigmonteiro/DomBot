# Correção PAPER — recompra parcial de operações SELL

## Regra corrigida
Quando uma operação `SELL` atingir STOP ou ALVO, o DomBot recompra a maior quantidade possível de xHYPE usando exclusivamente o `cash_free` disponível no instante do encerramento:

`quantidade_recomprada = min(quantidade_vendida, caixa_disponível / preço_de_saída)`

O bot **não vende xHYPE adicional** para financiar essa recompra, não toma empréstimo e não permite caixa ou inventário negativos.

## Contabilização
- `quantity_rebought`: quantidade efetivamente recomprada.
- `quantity_not_rebought`: quantidade vendida que não pôde ser recomprada; representa redução definitiva do inventário simulado.
- `cash_used_to_close`: caixa efetivamente consumido na recompra.
- `pnl`: resultado econômico da operação SELL em relação a manter o inventário, calculado sobre a quantidade originalmente vendida: `(preço_de_entrada - preço_de_saída) * quantidade_vendida`.

A operação é encerrada mesmo quando a recompra é parcial ou igual a zero. A parcela não recomprada não fica como short/posição vendida em aberto: o inventário permanece menor e essa diferença é registrada no histórico da operação.

## Migração e preservação do Render
- A migração é aditiva: apenas acrescenta colunas `quantity_rebought`, `quantity_not_rebought` e `cash_used_to_close` em `paper_trades`, caso ainda não existam.
- Não apaga tabelas, não zera saldos, não reinicializa a carteira e não substitui o arquivo SQLite.
- Mantenha o volume persistente do Render e `DB_PATH=/app/data/trading.db`.
- Faça backup do SQLite antes do deploy como precaução; não substitua o banco persistente pelo banco local.
- Mantenha `MODE=paper`. Nenhuma ordem real ou transação on-chain é enviada.

## Testes realizados
`python -m unittest discover -s tests -v`

Cobertura adicionada: STOP com caixa insuficiente recompra somente a quantidade pagável, registra a parcela não recomprada, calcula o P&L e não vende inventário adicional. O cenário de ALVO com caixa suficiente continua recomprando a quantidade integral.
