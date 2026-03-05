# Solana Meme Coin Buy/Sell Telegram Alert Bot

This bot tracks trades for a Solana token contract address (CA) and sends Telegram alerts like:
- `buy 1.0000 SOL`
- `sell 0.7000 SOL`

## 1) Install

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 2) Configure

Copy `.env.example` to `.env` and fill values:

- `TELEGRAM_BOT_TOKEN`: from BotFather
- `TELEGRAM_CHAT_ID`: your Telegram user/group chat id
- `TOKEN_CA`: your meme coin contract address (Solana)
- `POLL_INTERVAL_SECONDS`: check interval (default `12`)
- `MIN_SOL_ALERT`: ignore very small trades (example `0.2`)
- `MAX_API_RETRIES`: retries when API returns `429` (default `4`)
- `BACKOFF_BASE_SECONDS`: backoff base seconds for retries (default `2`)
- `WARNING_COOLDOWN_SECONDS`: warning message cooldown to avoid spam (default `300`)

## 3) Run

```bash
python bot.py
```

When started, bot sends a startup message with selected pool address.
