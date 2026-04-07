# Single Trading Bot

Telegram bot for trading tokens on EVM (Ethereum, Base, BSC) and Solana chains via the Chainworks API.

## Quickstart

### Prerequisites

- Python 3.11+
- PostgreSQL 15+
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- A Chainworks API token — sign up for a free generous tier at [chainworks.co](https://www.chainworks.co/)

### 1. Clone and install

```bash
git clone <repo-url> && cd single-trading-bot
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env` and fill in all values:

| Variable | Description |
|---|---|
| `CHAINWORKS_API_URL` | Chainworks API endpoint |
| `CHAINWORKS_API_AUTH_TOKEN` | Your Chainworks API key |
| `DB_USER` / `DB_PASSWORD` / `DB_NAME` / `DB_HOST` / `DB_PORT` | PostgreSQL credentials |
| `BOT_TOKEN` | Telegram bot token |
| `WALLET_ENCRYPTION_KEY` | Any random string — used to encrypt wallet private keys at rest. **Back this up. If lost, all wallets are unrecoverable.** |

### 3. Start the database

Either use an existing PostgreSQL instance or spin one up with Docker:

```bash
docker compose up -d postgres
```

Tables and migrations are applied automatically on first run.

### 4. Run the bot

```bash
python bot.py
```

Or with Docker (bot + database together):

```bash
docker compose up -d
```

### 5. Open Telegram

Message your bot and send `/start`. It will create default wallets and settings for each chain.

## Project Structure

```
bot.py                  Entry point
config.py               Chain configs, defaults, constants
core/
  handlers/             Telegram command & callback handlers
  trading/              Buy/sell execution (EVM + SVM)
  tx/                   Low-level transaction building & signing
  scanning/             Token address detection & analysis
  ui/                   Keyboards and message templates
api_interfaces/
  chainworks/           Chainworks Socket.IO client
db/
  handler.py            DatabaseHandler (asyncpg)
  repos/                Repository mixins (users, wallets, settings, etc.)
  migrations/           Auto-discovered schema migrations
utils/
  helpers.py            Formatting, wallet generation, hex parsing
  crypto.py             Private key encryption (Fernet)
```

## Supported Chains

| Chain | Type | Native Token |
|---|---|---|
| Ethereum | EVM | ETH |
| Base | EVM | ETH |
| BSC | EVM | BNB |
| Solana | SVM | SOL |

## Key Features

- **Multi-wallet** — up to 5 wallets per chain, batch execution across all active wallets
- **Token scanning** — paste a contract address in chat to get price, mcap, liquidity, taxes
- **Buy/sell** — configurable gas tiers, slippage, preset amounts
- **Transfers** — send native or tokens between wallets
- **Encrypted keys** — wallet private keys are Fernet-encrypted at rest in PostgreSQL
- **Position tracking** — FIFO cost basis, realized/unrealized PnL
