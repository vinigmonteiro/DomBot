# DomBot — atualização de correlação e sensibilidade xHYPE/HYPE

## O que muda
Esta versão amplia o diagnóstico informativo entre xHYPE (Birdeye/Solana) e HYPE perp (Hyperliquid):

- Correlação de Pearson em janelas de 15 minutos, 1 hora e 4 horas.
- Sensibilidade (beta): variação percentual de xHYPE associada a 1% de variação do HYPE, estimada por regressão linear dos retornos.
- Busca exploratória de defasagem de até 4 candles (±60 minutos), para observar se um ativo tende a se mover antes do outro.
- Quantidade de pares utilizados em cada cálculo.
- Mantém tendência técnica e variação de 1 hora do HYPE.

## Como interpretar
- Beta não é uma alavancagem fixa nem uma promessa de retorno. É uma estimativa histórica que pode mudar.
- Quando a correlação é baixa, a estimativa de beta tende a ser instável e não deve ser interpretada isoladamente.
- A melhor defasagem é exploratória: testar vários deslocamentos pode encontrar correlações ocasionais. Não prova causalidade nem capacidade preditiva.
- Janelas de 1h e 4h usam retornos sobrepostos de candles de 15m; os pares não são observações estatisticamente independentes.
- Os cálculos usam candles fechados e timestamps coincidentes, exigindo sequência contínua para cada janela.

## Arquivos a substituir
Copie os quatro arquivos para a pasta `app/` do repositório:
- `app/config.py`
- `app/main.py`
- `app/market.py`
- `app/strategy.py`

`config.py`, `market.py` e `strategy.py` mantêm a versão anterior desta atualização; `main.py` recebe as novas métricas e linhas no relatório.

## Segurança / preservação
- HYPE continua sendo apenas referência informativa. O bot não negocia HYPE.
- Entradas, stops, alvos, dimensionamento, saldo e P&L continuam exclusivamente em xHYPE.
- Os filtros de entrada e parâmetros de risco não foram alterados nesta atualização.
- Mantenha `MODE=paper`.
- Não substitua `storage.py` nem `telegram.py`.
- Não apague nem recrie `data/trading.db` e não altere o disco persistente do Render.
- Nenhuma chave da Hyperliquid é necessária; a consulta é pública.

## Deploy
1. Extraia o ZIP.
2. Substitua os quatro arquivos indicados dentro de `app/`.
3. Faça commit na branch `main`.
4. Aguarde o deploy automático do Render.
5. Confira o relatório horário do Telegram: devem aparecer métricas de 15m, 1h e 4h, beta e melhor defasagem observada.

Se uma janela não tiver amostras suficientes, o relatório exibirá `n/d` em vez de inventar uma métrica.

## Nova camada: histórico persistente (esta atualização)

Esta versão adiciona `app/analytics_history.py` e amplia `app/main.py`:

- A cada ciclo bem-sucedido, grava no SQLite uma leitura das correlações, betas, amostras, defasagem e classificação de tendência/alinhamento.
- Usa a mesma variável `DB_PATH` e o mesmo arquivo `data/trading.db` já utilizado pelo bot.
- Cria somente a tabela auxiliar `market_context_history` com `CREATE TABLE IF NOT EXISTS`; não apaga, recria ou migra a tabela `signals` e não altera posições existentes.
- O relatório horário passa a mostrar médias descritivas das métricas nas últimas 24 horas, beta médio em 1h/4h e contagem de leituras alinhadas/divergentes/sem confirmação.
- A gravação do histórico é isolada: se falhar, o ciclo paper principal continua funcionando.

As médias de 24h são resumos descritivos, não intervalos de confiança. Os candles e retornos de janelas sobrepostas não são observações independentes. A referência 3x é apenas comparativa; não é um alvo garantido nem um filtro operacional.

## Instalação desta versão

Substitua os quatro arquivos indicados acima e **adicione** `app/analytics_history.py` ao repositório. Não substitua `storage.py` ou `telegram.py`. Preserve o disco persistente do Render e o banco existente. Mantenha `MODE=paper`.
