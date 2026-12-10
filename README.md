[README-HYPE.md](https://github.com/user-attachments/files/36165106/README-HYPE.md)
# DomBot — análise conjunta xHYPE + HYPE

Esta atualização acrescenta o HYPE da Hyperliquid como contexto informativo para a estratégia paper de xHYPE.

## Arquivos
Substitua somente estes quatro arquivos na pasta `app/` do repositório:
- `app/config.py`
- `app/main.py`
- `app/market.py`
- `app/strategy.py`

O `strategy.py` foi mantido sem alteração funcional: os gatilhos de entrada de xHYPE continuam iguais.

## O que foi acrescentado
- Consulta pública de candles de 15 minutos do perp HYPE na API `/info` da Hyperliquid.
- Tendência do HYPE por SMA20/SMA50.
- Variação do HYPE na última hora.
- Correlação de Pearson entre retornos de xHYPE e HYPE, usando até 50 pares de candles fechadas com timestamps coincidentes.
- Estado conjunto: ALINHADOS, DIVERGÊNCIA ou SEM CONFIRMAÇÃO.
- Inclusão dessas informações no relatório horário do Telegram.

## Segurança e comportamento
- HYPE é somente referência de mercado; o bot não abre posições em HYPE.
- Entradas, stops, alvos, dimensionamento, carteira e P&L continuam exclusivamente em xHYPE.
- A análise do HYPE é informativa e NÃO bloqueia nem libera sinais automaticamente.
- Se a API da Hyperliquid falhar, o ciclo de xHYPE continua normalmente e o relatório informa que HYPE está indisponível.
- Não altere nem apague `data/trading.db`, o disco persistente do Render ou os arquivos `storage.py` e `telegram.py`.
- Não é necessário adicionar chave de API da Hyperliquid. A consulta é pública.
- Mantenha `MODE=paper`.

## Deploy
1. Baixe e extraia o ZIP.
2. Copie os quatro arquivos listados acima para `app/` no GitHub, substituindo os existentes.
3. Faça commit na branch `main`.
4. Aguarde o deploy automático do Render.
5. Confira os logs: deverá aparecer `HYPE Hyperliquid: ... candles recebidos.`

A correlação só será exibida quando houver pelo menos 10 pares válidos de candles sincronizados. A estimativa usa retornos de candles fechadas, não preços brutos.
