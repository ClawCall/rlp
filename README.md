# RLP — Robinhood Lending Protocol

A Telegram bot (sibling to Strix) for **collateralized ETH loans on Robinhood Chain (4663)**.
Users lock a whitelisted RH token as collateral and borrow ETH against it.

## Concept
- On `/start`, each user gets an auto-created **Robinhood Chain (EVM) wallet** — address + private key shown once (same UX as Strix).
- **Borrow:** user deposits a whitelisted RH token as collateral → the protocol values it in ETH → lends up to **60% LTV** in RH-ETH from the protocol treasury. Collateral is held in a protocol custody wallet.
  - e.g. deposit 1 ETH-worth of $CASHCAT → borrow up to **0.6 ETH**.
- **Liquidation:** reference is the collateral token's **market cap at loan open** (`open_mcap`). The position is liquidated (borrower **forfeits all collateral** to the treasury — protocol keeps everything) when **either**:
  - live mcap falls to **35% below** open (`live_mcap ≤ 0.65 × open_mcap`), **or**
  - the **fixed term** (`LOAN_TERM_DAYS`) elapses without repayment.
- **Repay:** any time before liquidation, borrower repays **principal × 1.05** (5% fee) in ETH → collateral is returned to their wallet.

## Parameters (configurable via env)
| Param | Default | Meaning |
|-------|---------|---------|
| `LTV_PCT` | 60 | max loan as % of collateral value |
| `LIQUIDATION_DROP_PCT` | 35 | liquidate when mcap drops this % below open |
| `REPAY_FEE_PCT` | 5 | flat fee added to principal at repayment |
| `LOAN_TERM_DAYS` | 30 | fixed term; overdue ⇒ auto-liquidation |
| whitelist | (operator-set) | tokens eligible as collateral (e.g. CASHCAT) |

Loans source: **operator treasury** (`RLP_TREASURY_PRIVATE_KEY`) — the protocol lends its own ETH and custodies collateral. On liquidation the borrower forfeits collateral; the protocol **auto-sells it to ETH** to recover funds.

## Risk monitor (auto-sell liquidations)
A continuous background monitor (`MONITOR_TICK_SEC`, default 6s) batch-prices **every active loan's collateral + the entire whitelist** in one DexScreener call set, then for each loan:
- **Liquidate** if live mcap ≤ `liq_mcap` (35% drop) **or** past the fixed-term deadline. The loan is atomically claimed (so a repay can't race it), then the exact collateral amount is **auto-sold to ETH** via Uniswap **V4** (Universal Router + Permit2, PoolKey resolved on-chain), **V3** (SwapRouter02 → `unwrapWETH9`), or **V2** (fee-on-transfer-safe) — routed by the deepest DexScreener pair. Sells run on a thread pool (`LIQ_WORKERS`) so one slow sell never blocks others.
- **Early-warning DM** to the borrower once mcap drops `WARN_DROP_PCT` (default 25%), before the 35% liquidation line.
- If liquidity is dead / no route resolves on any version, the loan is still liquidated and the collateral is held in the treasury, flagged `sell_failed` for manual recovery.

Transient states (`liquidating`/`repaying`) are reset to `active` on boot so a crash mid-operation self-heals. `recovered_eth` + `liquidation_tx` are recorded per liquidated loan.

## Stack
Python 3.13 · python-telegram-bot · psycopg2 (Postgres) · web3 · Railway.
`swap.py` ports Strix's Uniswap V2/V3/V4 sell engine (incl. the SwapRouter02 `address(2)` recipient fix, V4 Universal-Router + Permit2 flow with on-chain PoolKey resolution, and the `_tx0x` 0x-prefix fix for Blockscout).

## Status
Built + verified read-only: compiles, connects to RH (4663), prices/values collateral, V3/V2 detection + quoting + tx construction all pass live. Not yet deployed — needs `TELEGRAM_TOKEN`, `DATABASE_URL`, `RLP_TREASURY_PRIVATE_KEY` (funded with ETH on RH), `COLLATERAL_WHITELIST`.
