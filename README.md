# Solana Wallet watcher

**Get a Telegram alert seconds after a Solana wallet buys, sells, sends, receives or claims pump.fun fees, including what happened while you were offline.**

Give it a list of wallets. It reads each new transaction from the chain, works out what happened in plain words, and tells you the token, the size, the price and where the trade took place.

![Python](https://img.shields.io/badge/python-3.10+-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-1%20optional-success)
![Tests](https://github.com/nensinga/solana-wallet-watch/actions/workflows/tests.yml/badge.svg)
![License](https://img.shields.io/badge/license-MIT-blue)

```
🟢 Whale 1 bought 885,178 FOLIO
for 0.5 SOL on PumpSwap · 0.0000005648 SOL each
4SyHd5BDwm4QoCJMumSScC1tyUFvNJuQKLWYaiaPpump
https://solscan.io/tx/2nVHf4mR…
```

```
💰 BROK dev: 0.7679 SOL creator fees paid out on Pump.fun
https://solscan.io/tx/5CS5PJjQ…
```

Made for traders, analysts and teams who follow wallets, watch a coin's developer, or keep an eye on a treasury. It only needs public wallet addresses. It never asks for a private key and cannot move funds.

## Try it in 10 seconds

No setup, no API key. Shows what any wallet did recently:

```bash
git clone https://github.com/nensinga/solana-wallet-watch && cd solana-wallet-watch
python -m walletwatch show WALLET_ADDRESS
```

## What makes the alerts trustworthy

| Problem | What solana-wallet-watch does |
|---|---|
| Live streams drop, and whatever happened meanwhile is lost | The stream is only a wake-up call. Alerts come from the wallet's transaction history, read from the last handled transaction onward, so gaps fill themselves. |
| The program, the server or Telegram goes down | Progress is saved after each delivered alert. After a restart it continues in order and marks late alerts ("happened 12 min ago"). |
| New exchanges and routers appear all the time | Trades are read from balance changes, so a swap through an unknown program is still recognised. |
| A free airdrop looks like a tiny "buy" | Network fees and token-account deposits (about 0.002 SOL) are taken out of the numbers. |
| Token transfers into an existing account are missing from the wallet's history | Token balances are compared every minute, and any increase is traced to its transaction. |
| Version 1 transactions are refused with commonly used settings | They are requested and read like any other. |
| Fee payouts arrive in SOL, wrapped SOL or the coin itself | Amounts come from balance changes, so every payout currency is counted. |
| Pump.fun adds new claim instructions and versions | Claims are recognised by the instruction names pump.fun's programs log, including V2 versions and new `Claim…`, `Collect…` and `Distribute…` instructions. |
| Scam tokens put links in their names | Names that contain links, hidden characters or markup are replaced by the token address. |

## Alerts to Telegram

```bash
pip install -r requirements.txt          # optional: instant alerts over WebSocket
cp config.example.json config.json       # add your wallets and chat id
export TELEGRAM_BOT_TOKEN=...            # from @BotFather; without it, alerts print to the console
python -m walletwatch run
```

```json
{
  "telegram_chat_id": "123456789",
  "wallets": [
    {"name": "Whale 1", "address": "...", "alert_on": ["buy", "sell"], "min_trade": {"SOL": 1, "USDC": 100}},
    {"name": "Team treasury", "address": "..."}
  ]
}
```

| Setting | Default | Meaning |
|---|---|---|
| `alert_on` | all | Any of `buy`, `sell`, `swap`, `sent`, `received`, `claim` |
| `coin` | none | A pump.fun coin in place of `address`: watches every wallet that earns its creator fees |
| `min_trade` | none | Ignore buys and sells below this size, per currency (`SOL`, `USDC`, `USDT`) |
| `rpc_urls` | public Solana endpoint | Tried in turn when one fails. Or set `SOLANA_RPC_URL`, comma-separated |
| `ws_url` | from the first RPC URL | WebSocket endpoint. Or set `SOLANA_WS_URL` |
| `poll_seconds` | 5 | How often to check when there is no live stream |
| `safety_poll_seconds` | 10 | How often to check while the stream is connected |
| `incoming_seconds` | 60 | How often to look for incoming token transfers (0 turns it off) |
| `max_catchup` | 200 | Most transactions to read per wallet after downtime. You are told if there were more |

## Pump.fun creator fees

Find out who earns a coin's creator fees. For coins that share their fees, it lists every wallet and its share:

```bash
python -m walletwatch creator 2BDQk7NvcqjVwGMNQJ7KWk9BiP2VH8uF8o9mDJFapump
```

To watch them, put the coin in `config.json` instead of a wallet. Every wallet that earns its fees is watched, and you get its claims and its trades:

```json
{"name": "BROK dev", "coin": "2BDQk7NvcqjVwGMNQJ7KWk9BiP2VH8uF8o9mDJFapump", "alert_on": ["claim", "sell"]}
```

Claims it recognises:

| Alert | Pump.fun instruction |
|---|---|
| creator fees claimed | `collect_creator_fee` (bonding curve), `collect_coin_creator_fee` (PumpSwap) |
| creator fees paid out | `distribute_creator_fees`, for coins that share their fees |
| creator fees claimed, by a GitHub or X account | `claim_social_fee_pda` |
| holder rewards paid out | `distribute_fee_to_holders` |
| cashback and rewards claimed | `claim_cashback`, `claim_token_incentives` |

A claim inside a sell is still alerted as a sell, with a line saying fees were claimed in the same transaction.

## Live test

On 16 December 2026 it followed one active trading wallet on mainnet through the free public endpoint, and was stopped and restarted several times on the way. The result was then compared with the chain:

- 80 of 80 transactions handled, including those made while it was switched off.
- 10 incoming token transfers found that the wallet's own history does not list.
- In the final runs, live trades were alerted 1 to 5 seconds after their block time. Incoming token transfers can take a minute.

## Limits

- The free public endpoint is rate limited and closes live connections about once a minute. It is fine for a few wallets. For many or very busy wallets, use your own RPC provider.
- "Price each" is what the wallet really paid or received per token, including exchange fees and tips.
- Adding liquidity shows up as "sent", because assets leave the wallet.
- Alerts are information about public transactions and no trading advice.

## Tests

```bash
python -m unittest discover -s tests -t .
```

## Background

Built around the ways wallet alerts usually go missing: dropped streams, restarts, and transfers that never show up in a wallet's own history.

## License

MIT
