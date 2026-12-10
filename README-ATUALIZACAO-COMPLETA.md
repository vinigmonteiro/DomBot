# DomBot — atualização completa PAPER xHYPE + HYPE Spot

## Objetivo e limites invioláveis
- O serviço exige `MODE=paper`; qualquer outro modo encerra a inicialização.
- Único ativo operacional: xHYPE no inventário simulado. HYPE Spot/USDC da Hyperliquid é somente referência direcional.
- Não há assinatura, chave privada, empréstimo, margem ou envio de transação.
- O saldo on-chain de xHYPE é consultado em leitura somente na inicialização da carteira PAPER; `INSERT OR IGNORE` impede redefinição do saldo a cada reinício.

## Melhorias incluídas
1. **HYPE Spot + xHYPE:** indicadores separados, tendências, correlação/beta móveis com timestamps alinhados, janelas 15m/1h/4h e análise de defasagem. Beta é sensibilidade histórica observada; não é fixado em 3x. O dimensionamento usa ATR do próprio xHYPE para não contar a volatilidade duas vezes.
2. **Score explicável 0–100:** tendência HYPE (20), tendência xHYPE (20), RSI/momentum (15), volume (15), gatilho técnico (15), correlação/beta (10), volatilidade (5). Score mínimo configurável em `MIN_SIGNAL_SCORE`; score não substitui os gatilhos originais.
3. **Filtro direcional:** HYPE em baixa ou indisponível bloqueia novas compras. HYPE em alta e xHYPE alinhado permite avaliar o gatilho normal. HYPE lateral ou divergência exige RSI xHYPE > 50 e volume >= 1,5x. Venda/redução de inventário segue os sinais do próprio xHYPE.
4. **Risco adaptativo:** até 100% do orçamento normal com ATR abaixo de 1,5%; 70% a partir de 1,5%; 40% a partir de 3%; bloqueia novas operações a partir de 5%. O orçamento segue limitado por `RISK_PCT` e o notional por `MAX_ALLOCATION_PCT`.
5. **Trailing stop:** depois de o preço fechar favoravelmente pelo menos 1R, o stop pode subir/descer em favor da operação, nunca afrouxa o stop existente. Stop/target atingidos na mesma vela: stop tem prioridade.
6. **Detector de anomalias:** timestamps fora de ordem/duplicados, lacunas longas, candle desatualizado, OHLC inválido, saltos excessivos e volume zero. Dados xHYPE inválidos suspendem o ciclo; HYPE inválido/indisponível bloqueia compras; volume zero bloqueia novas compras.
7. **Desempenho:** P&L realizado, P&L potencial das operações abertas, win rate, profit factor, drawdown atual/máximo observado, perdas realizadas diária/semanal, caixa, tokens e patrimônio.
8. **Backtest offline:** `app/backtest.py` expõe `run_backtest(...)` e CLI JSON, com custos e slippage parametrizados. Não roda no loop de produção e não envia ordens. Para resultado útil, forneça centenas/milhares de candles alinhados; 120 candles são insuficientes para conclusão estatística.
9. **Relatório horário:** saldo USD, saldo xHYPE, patrimônio, HYPE Spot, métricas dos dois ativos, score, risco adaptativo, limites, performance e alertas de qualidade de dados.

## Preservação do SQLite
- Não remover, renomear ou recriar o volume persistente do Render.
- `paper_portfolio` e `paper_trades` existentes permanecem; a atualização apenas cria `paper_equity_history` com `CREATE TABLE IF NOT EXISTS`.
- Não executa `DROP TABLE`, não zera saldo e não altera a carteira inicial.
- Fazer backup do arquivo SQLite antes do deploy. O backup é precaução; não substituir o banco em produção.
- Manter exatamente `DB_PATH=/app/data/trading.db` no Render.

## Como atualizar
1. Faça backup do banco persistente no Render, sem remover o original.
2. Na branch `main`, copie/mescle os arquivos deste pacote para a pasta `app/`, sobrescrevendo os arquivos homônimos e **preservando `app/telegram.py` e os demais arquivos existentes que não estão neste pacote**.
3. Não substitua `Dockerfile`, `requirements.txt` nem o volume persistente.
4. Atualize as variáveis adicionais conforme `ENV-PERCENTUAIS-EXEMPLO.txt`; preserve chaves e IDs existentes como variáveis secretas do Render.
5. Faça deploy e verifique logs: HYPE Spot resolvido, candles válidos, primeiro ciclo concluído e relatório horário.

## Variáveis novas sugeridas
- `MIN_SIGNAL_SCORE=65`
- `ATR_REDUCE_THRESHOLD_PCT=1.5`
- `ATR_HIGH_THRESHOLD_PCT=3.0`
- `ATR_BLOCK_THRESHOLD_PCT=5.0`
- `TRAILING_STOP_ENABLED=true`
- `TRAILING_STOP_ATR_MULTIPLE=2.0`
- `MAX_CANDLE_AGE_MINUTES=35`
- `MAX_XHYPE_JUMP_PCT=18`
- `MAX_HYPE_JUMP_PCT=10`
- `BACKTEST_FEE_BPS=10` e `BACKTEST_SLIPPAGE_BPS=5` (apenas backtest)

## Backtest offline
Prepare um JSON com `xhype_candles` e `hype_candles`, cada um uma lista cronológica de objetos `time`, `open`, `high`, `low`, `close`, `volume` (timestamps Unix em segundos). Execute:

```bash
python -m app.backtest historico.json --initial-xhype 484.359174 --initial-cash 0
```

O backtest é diagnóstico, não garantia de desempenho. Os resultados dependem de histórico suficiente, sincronização de candles, custos e slippage.

## Validação feita nesta entrega
- Compilação sintática de todos os módulos Python.
- Testes unitários de qualidade dos candles, tiers de risco e score.
- Smoke test SQLite: criação aditiva de tabela, inicialização, operação PAPER, trailing stop e leitura de desempenho.
- Backtest sintético de fumaça.
- Não foi realizado deploy, teste de API ao vivo, nem teste de integração no Render nesta sessão.
