# Single Trading Bot

Telegram bot for trading tokens on EVM (Ethereum, Base, BSC) and Solana chains via the Chainworks API.

## Quickstart

Prerequisites: a Telegram bot token from [@BotFather](https://t.me/BotFather) and a Chainworks API token (free generous tier at [chainworks.co](https://www.chainworks.co/)).

```bash
cp .env.example .env   # fill in BOT_TOKEN, CHAINWORKS_API_AUTH_TOKEN, WALLET_ENCRYPTION_KEY, DB creds
docker compose build
docker compose up -d
```

Then message your bot on Telegram and send `/start`.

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
