# DomBot — experimento de range ampliado (backtesting isolado)

## Escopo
Este patch altera somente o motor de backtesting e a parametrização de stop/alvo usada pelas funções de estratégia quando chamadas pelo backtest. Não altera os valores padrão de produção (`STOP_ATR_MULTIPLE`, `RISK_PCT`, `MAX_ALLOCATION_PCT`), o loop do bot, a carteira PAPER em produção, `DB_PATH`, nem qualquer arquivo SQLite.

## Nova configuração experimental do backtest
- Stop: 3 × ATR.
- Alvo: 3:1 em relação ao risco, portanto 9 × ATR.
- Alocação máxima: continua em 20% do patrimônio por operação (`MAX_ALLOCATION_PCT`).
- Não há teto fixo de risco de 5% no experimento (`risk_pct_cap=None`). O risco financeiro decorre da distância do stop multiplicada pela quantidade efetivamente dimensionada, limitada pelo notional de 20% e pelos saldos disponíveis.
- O caixa da venda é a única fonte para recompra SELL; recompra parcial quando insuficiente, sem vender tokens adicionais para financiar a recompra.

## Comparar com o perfil anterior
No mesmo histórico:
- Perfil ampliado: `run_backtest(..., stop_atr_multiple=3.0, target_rr=3.0, risk_pct_cap=None)`.
- Perfil anterior: `run_backtest(..., stop_atr_multiple=2.0, target_rr=2.75, risk_pct_cap=0.05)`.

CLI (perfil ampliado):
`python -m app.backtest historico.json --initial-xhype 475.41695138 --initial-cash 0 --stop-atr 3 --target-rr 3`

O histórico deve conter candles OHLCV reais e alinhados de xHYPE e HYPE Spot. Não sintetize o histórico de xHYPE multiplicando o preço do HYPE.

## Aplicação
Copie os arquivos preservando os caminhos:
- `app/strategy.py`
- `app/backtest.py`
- `tests/test_backtest.py`
- `README-ATUALIZACAO-COMPLETA.md`

Não substitua o restante do projeto. Não altere variáveis do Render nem faça deploy para produção por causa deste experimento.

## Validação local realizada
- `python -m compileall -q app tests`
- `python -m unittest discover -s tests -v`
- Resultado: 13 testes passaram.

Não foi executado backtest com candles históricos reais nesta entrega, nem deploy no Render. O teste sintético valida parametrização e estrutura, não rentabilidade.
