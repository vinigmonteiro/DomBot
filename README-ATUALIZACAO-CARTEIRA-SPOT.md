# DomBot — Carteira paper spot xHYPE (venda e recompra)

## O que muda
- O saldo atual de xHYPE da carteira pública é lido somente para leitura e usado como saldo inicial da carteira paper na primeira inicialização.
- A carteira paper passa a manter separadamente xHYPE livre e caixa simulado em USD.
- Sinal BUY usa os gatilhos compradores existentes (breakout/pullback). Sinal SELL usa tendência de baixa (SMA20 abaixo da SMA50) com perda da mínima de 20 candles e volume >= 1,15x, ou rejeição bearish da SMA20.
- Cada operação tem tamanho limitado ao menor entre: 20% do patrimônio, orçamento de risco configurado (5% do patrimônio dividido pela distância do stop) e saldo disponível (xHYPE para SELL; caixa USD para BUY).
- Stop usa 2 ATR e alvo usa R:R de 2,75:1 (dentro da faixa 2,5–3,0).
- Sem short, empréstimo, alavancagem ou ordens reais. A venda reduz apenas o inventário paper existente; a recompra usa somente o caixa simulado.
- Máximo de 5 operações abertas; 5 entradas/dia e 25/semana; análise a cada 15 minutos.
- Contexto Hyperliquid HYPE, correlação/beta/defasagem e histórico de 24h permanecem informativos e não liberam operações sozinhos.

## Persistência e migração
- O código cria somente as tabelas novas `paper_portfolio`, `paper_trades` e `hourly_reports` no SQLite existente.
- Não apaga, recria ou reseta `signals`, `daily_reports` nem `market_context_history`.
- A carteira inicial usa `INSERT OR IGNORE`: reiniciar o worker não redefine o saldo inicial nem apaga o histórico paper.
- As posições/sinais antigos ficam preservados no banco, mas não são importados para a nova carteira spot, evitando misturar o modelo antigo de compra com a nova contabilidade de inventário/caixa.

## Arquivos
Copie os arquivos da pasta `app/` para a pasta `app/` do repositório, mantendo os demais módulos existentes (`telegram.py`). O `market.py` e `analytics_history.py` incluídos são as versões de referência com Birdeye/Hyperliquid e histórico de contexto.

## Variáveis Render
- Mantenha `MODE=paper`, `DB_PATH=data/trading.db`, `POLL_MINUTES=15`, as chaves e os endereços já configurados.
- `MAX_ALLOCATION_PCT=0.20` (teto dinâmico por operação: 20% do patrimônio).
- `RISK_PCT=0.05` (orçamento de risco: 5% do patrimônio por operação).
- `DAILY_LOSS_LIMIT_PCT=0.05` (pausa novas entradas ao atingir perdas realizadas de 5% do patrimônio no dia).
- `WEEKLY_LOSS_LIMIT_PCT=0.10` (pausa novas entradas ao atingir perdas realizadas de 10% do patrimônio na semana).
- `STOP_ATR_MULTIPLE=2.0`, `MIN_RR=2.5`, `MAX_RR=3.0`, `MAX_POSITIONS=5`, `DAILY_TRADE_LIMIT=5`, `WEEKLY_TRADE_LIMIT=25`.
- `MIN_RR` é uma razão (2.5:1), não um percentual. Limites de perda consideram somente perdas realizadas em operações PAPER encerradas; não incluem perdas não realizadas de posições abertas. Valor `0` desativa o respectivo limite.
- Não altere o disco persistente nem o caminho do banco.

## Atenção
O saldo on-chain só é consultado para inicializar a simulação e nunca é sincronizado novamente com a carteira paper. Mudanças posteriores na carteira real não alteram o saldo simulado. Faça backup do SQLite antes do deploy, sem apagar o arquivo original.
