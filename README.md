# Solana Trading Agent — Paper Trading

Primeira versão de monitoramento e simulação. **Não executa swaps, não assina transações e não movimenta fundos.**

## O que faz
- Consulta candles de 15 minutos da Birdeye para SOL e xHYPE.
- Procura sinais comprados de rompimento e pullback.
- Calcula stop por ATR, alvo com R:R mínimo de 2:1 e tamanho limitado pelo risco normal (US$ 10) e ordem máxima (US$ 250).
- Mantém posições fictícias em SQLite e simula stop/alvo.
- Envia alertas pelo Telegram.
- Rejeita iniciar se `MODE` não for `paper`.

## Importante antes de iniciar
1. Você precisa de uma chave de API da Birdeye.
2. Você precisa confirmar o **mint SPL correto do xHYPE**. O ticker não é identificador único. Não cole endereço de pool no campo `XHYPE_MINT`.
3. O monitoramento usa dados de candles da Birdeye. Verifique plano, créditos e cobertura do token na sua conta.
4. As perdas diária/semanal são limites de resultados realizados simulados; não representam garantia de perda máxima em mercado real.
5. Esta estratégia é um protótipo técnico, não foi validada por backtest e não deve ser tratada como recomendação de investimento.

## Rodar localmente (opcional)
Requer Python 3.11+.

```bash
python -m venv .venv
# Windows PowerShell:
.venv\\Scripts\\Activate.ps1
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Edite `.env` e preencha `BIRDEYE_API_KEY`, `XHYPE_MINT`, `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`.
No PowerShell, carregue variáveis do `.env` manualmente ou use `docker compose`/um gerenciador de variáveis. O programa não lê `.env` automaticamente para evitar dependência extra.

```bash
$env:MODE="paper"
$env:BIRDEYE_API_KEY="SUA_CHAVE"
$env:XHYPE_MINT="MINT_CONFIRMADO"
$env:TELEGRAM_BOT_TOKEN="TOKEN_DO_BOT"
$env:TELEGRAM_CHAT_ID="SEU_CHAT_ID"
python -m app.main
```

## Telegram
1. No Telegram, abra `@BotFather`, envie `/newbot` e siga as instruções.
2. Guarde o token em segredo.
3. Abra o bot que você criou e envie `/start`.
4. Para descobrir seu chat ID, abra no navegador:
   `https://api.telegram.org/botSEU_TOKEN/getUpdates`
   Localize `message.chat.id` na mensagem enviada. Não compartilhe a URL/token.
5. Cadastre o token e o chat ID como variáveis secretas no Render.

## Implantar 24/7 no Render
1. Crie um repositório privado no GitHub e envie o conteúdo desta pasta.
2. Crie uma conta em https://render.com/.
3. No painel do Render, escolha **New + → Blueprint** e conecte o repositório.
4. O Render detectará `render.yaml` e criará um Background Worker Docker com disco persistente.
5. Na tela de configuração, preencha os valores secretos:
   - `BIRDEYE_API_KEY`
   - `XHYPE_MINT`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
6. Confirme que `MODE=paper` e `POLL_MINUTES=15`.
7. Faça o deploy e acompanhe **Logs**. Você deverá receber a mensagem de inicialização no Telegram.

Render Background Workers executam continuamente sem receber tráfego HTTP. O disco persistente preserva o banco SQLite entre reinicializações. Confira custos e limites do plano escolhido antes de ativar.

## Checklist de validação
- [ ] Mensagem de inicialização chegou no Telegram.
- [ ] Logs mostram ciclo concluído a cada 15 minutos.
- [ ] SOL está sendo consultado sem erro.
- [ ] Mint xHYPE foi confirmado e seus candles estão disponíveis.
- [ ] Alertas aparecem quando a estratégia identifica sinal.
- [ ] O banco `data/trading.db` persiste após reiniciar o worker.
- [ ] O modo permanece `paper`.

## Limitações conhecidas desta versão
- Somente sinais comprados; não abre posições vendidas.
- Sem interface web ou comandos Telegram.
- Sem execução real, integração Phantom, carteira, assinatura ou swap.
- O tratamento de candle em que stop e alvo são tocados assume stop primeiro.
- O filtro de volume é ignorado quando o provedor retorna volume zero.
- A lógica é uma versão inicial para teste; precisa de backtest, teste em tempo real e revisão antes de qualquer uso com dinheiro.

## Links oficiais
- Jupiter Developer Platform: https://developers.jup.ag/
- Birdeye Data API: https://docs.birdeye.so/
- Telegram Bot API: https://core.telegram.org/bots/api
- Render Background Workers: https://render.com/docs/background-workers
