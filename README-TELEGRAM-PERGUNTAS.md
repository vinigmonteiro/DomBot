# DomBot — respostas a perguntas pelo Telegram

## O que esta atualização adiciona
O bot passa a consultar mensagens novas no Telegram e responder ao chat configurado em `TELEGRAM_CHAT_ID`. As respostas são informativas e usam o último snapshot do ciclo de mercado e os dados do SQLite.

Consultas disponíveis:
- `/ajuda` ou `/start`
- `/status` — preço, saldo, patrimônio-base, tendência e posições
- `/preco` — preço xHYPE e patrimônio-base
- `/saldo` — quantidade xHYPE consultada em modo somente leitura
- `/posicoes` — posições paper abertas
- `/analise` — RSI, ATR, volume, gatilhos e motivos sem entrada
- `/hype` — preço e tendência HYPE na Hyperliquid
- `/correlacao` — correlação, beta/sensibilidade e defasagem
- `/historico` — médias e classificações das últimas 24 horas

Também reconhece perguntas simples em português, como “qual o preço do xHYPE?”, “como está o RSI?” e “tem posição aberta?”. Não é um chatbot de IA geral; usa intenções e palavras-chave conhecidas.

## Instalação
Substitua somente `app/main.py` pelo arquivo deste pacote. Mantenha os demais arquivos da atualização de histórico já instalada.

## Configuração / segurança
- `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` já devem estar configurados no Render.
- Só responde ao `chat_id` autorizado configurado no Render.
- O polling usa `getUpdates`; não configure webhook simultaneamente para o mesmo bot.
- O bot não envia ordens, não altera posições e não aceita comandos de execução.
- Mantenha `MODE=paper`, preserve `storage.py`, `telegram.py`, `data/trading.db` e o disco persistente.
