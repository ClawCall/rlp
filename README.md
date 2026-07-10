<div align="center">

# Robinhood Lending Protocol (RLP)

**Borrow ETH against your Robinhood Chain tokens — without selling.**

[![Web App](https://img.shields.io/badge/Web_App-Live-C6F135?style=for-the-badge)](https://robinhood-lendingprotocol.online/app)
[![Telegram](https://img.shields.io/badge/Telegram_Bot-Live-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://t.me/RobinHoodLPBot)
[![X](https://img.shields.io/badge/Follow-@rlprotocol-000000?style=for-the-badge&logo=x&logoColor=white)](https://x.com/rlprotocol)

[**🌐 robinhood-lendingprotocol.online**](https://robinhood-lendingprotocol.online)

</div>

---

## What is RLP?

RLP is a **collateralized lending protocol on Robinhood Chain** (chainId `4663`). Lock a whitelisted token as collateral and borrow **ETH** against it, then repay on a fixed term to reclaim it. Available as a **non-custodial web app** and a **Telegram bot**.

- **Borrow** up to a set ETH cap against whitelisted collateral (over-collateralized, priced live).
- **Repay** principal plus a flat fee within a fixed term to get your collateral back.
- **Automated liquidation** if the collateral's market cap falls past a threshold or the term expires — the collateral is auto-sold to ETH to keep the protocol solvent.

## Live

| Surface | Link |
|---|---|
| Web app (dApp) | https://robinhood-lendingprotocol.online/app |
| Telegram bot | https://t.me/RobinHoodLPBot |
| Website | https://robinhood-lendingprotocol.online |

## How it works

**Borrow**
1. Connect a wallet (web app) or open the bot (Telegram).
2. Pick a whitelisted collateral token and choose how much ETH to borrow.
3. Sign one transfer locking collateral (loan + buffer, priced live); the protocol sends you ETH.

**Repay**
1. Send back principal + fee in ETH before the deadline.
2. The protocol verifies on-chain and returns your collateral automatically.

**Liquidation**
- A real-time engine reprices every open position and the whole whitelist continuously.
- If a position's market cap drops past its liquidation level, or the fixed term lapses, the loan is liquidated and the collateral is **auto-sold to ETH across Uniswap V2 / V3 / V4** (routed to the deepest liquidity).

## Repository

```
.
├── main.py            # Telegram bot: wallets, borrow/repay, threaded risk monitor
├── swap.py            # Uniswap V2 / V3 / V4 sell engine (liquidation auto-recovery)
├── requirements.txt   # Bot deps (python-telegram-bot, web3, psycopg2, eth-account)
├── Procfile / nixpacks.toml / railway.toml   # Bot deploy (Railway)
└── website/           # Next.js app — marketing site + non-custodial dApp
    ├── app/           # Pages + API routes (borrow/repay/quote/loans/stats/whitelist/rpc proxy)
    ├── components/    # UI + dApp (viem, injected + WalletConnect)
    └── lib/           # Chain config + server (viem clients, terms math, verification)
```

## Tech

- **Bot:** Python, `python-telegram-bot`, `web3`, `eth-account`, PostgreSQL.
- **dApp / site:** Next.js 14, TypeScript, Tailwind, **viem**, WalletConnect.
- **Chain:** Robinhood Chain (Arbitrum-based L2, native ETH), Uniswap V2/V3/V4.
- **Infra:** Railway (bot), Vercel (web).

## Configuration

All secrets are supplied via environment variables (see `.env.example` and `website/.env.example`). Nothing sensitive is committed. Key parameters (LTV, liquidation threshold, repay fee, loan term, per-loan cap, collateral whitelist) are all env-configurable.

## Disclaimer

Experimental software. Loans are custodied by an operator treasury; on liquidation, collateral is forfeited and sold. Not affiliated with Robinhood Markets, Inc. Do your own research and never risk more than you can afford to lose.
