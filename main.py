"""
RLP — Robinhood Lending Protocol.
Telegram bot: borrow ETH on Robinhood Chain against whitelisted-token collateral.

Model (see README): operator treasury lends ETH; collateral is custodied; a
fixed-term, mcap-triggered liquidation forfeits collateral to the treasury.
"""
from __future__ import annotations

import os
import re
import time
import logging
import asyncio
import datetime as dt
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
load_dotenv()

import swap  # RLP swap engine (auto-sell collateral on liquidation; buy/sell trading)

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters,
)

_ADDR_RE = re.compile(r"0x[0-9a-fA-F]{40}")
BUY_PRESETS = [0.01, 0.05, 0.1, 0.25]   # ETH
SELL_PRESETS = [25, 50, 100]            # percent
import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool
import requests
from web3 import Web3
from eth_account import Account as EthAccount

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("rlp")

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
DATABASE_URL   = os.environ.get("DATABASE_URL", "")
ROBINHOOD_RPC  = os.environ.get("ROBINHOOD_RPC", "https://rpc.mainnet.chain.robinhood.com")
ROBINHOOD_FALLBACK_RPC = os.environ.get("ROBINHOOD_FALLBACK_RPC", "").strip()
TREASURY_PK    = os.environ.get("RLP_TREASURY_PRIVATE_KEY", "").strip()
LOG_GROUP_ID   = int(os.environ.get("LOG_GROUP_ID", "0") or 0)

CHAIN_ID       = 4663
EXPLORER_TX    = "https://robinhoodchain.blockscout.com/tx/"
# Wrapped ETH on Robinhood Chain — used to derive ETH/USD from DexScreener.
WETH_MAINNET   = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"

def _num(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)) or default)
    except ValueError:
        return default

LTV_PCT              = _num("LTV_PCT", 60)
LIQUIDATION_DROP_PCT = _num("LIQUIDATION_DROP_PCT", 35)
REPAY_FEE_PCT        = _num("REPAY_FEE_PCT", 5)
LOAN_TERM_DAYS       = _num("LOAN_TERM_DAYS", 30)
# Per-loan ETH cap and required over-collateralization. Collateral taken is
# worth loan × (1 + buffer%), priced live; the loan is capped at LOAN_MAX_ETH.
LOAN_MAX_ETH         = _num("LOAN_MAX_ETH", 0.1)
COLLATERAL_BUFFER_PCT = _num("COLLATERAL_BUFFER_PCT", 40)
COLLATERAL_WHITELIST = [a.strip().lower() for a in
                        os.environ.get("COLLATERAL_WHITELIST", "").split(",") if a.strip()]

GAS_TOPUP = 0.0005   # ETH pre-funded to a user so they can pay gas to lock collateral
GAS_MIN   = 0.0003   # top up only when the user's ETH is below this
RECEIPT_TIMEOUT = 90

# Risk monitor
MONITOR_TICK_SEC   = _num("MONITOR_TICK_SEC", 6)     # how often we re-price everything
PRICE_WORKERS      = int(_num("PRICE_WORKERS", 8))   # threads for pricing fan-out
LIQ_WORKERS        = int(_num("LIQ_WORKERS", 4))     # concurrent liquidation sells
AUTO_SELL          = os.environ.get("AUTO_SELL", "1") != "0"  # sell collateral on liquidation
LIQ_SLIPPAGE_PCT   = _num("LIQ_SLIPPAGE_PCT", 20)    # slippage tolerance for forced sells
WARN_DROP_PCT      = _num("WARN_DROP_PCT", 25)       # DM borrower when mcap nears liq
# A liquidation trigger must persist this many consecutive monitor ticks before
# firing — a poor-man's TWAP that defeats flash-crash / single-block oracle
# manipulation (a momentary spot crash won't survive N ticks).
LIQ_CONFIRM_TICKS  = int(_num("LIQ_CONFIRM_TICKS", 3))
# On borrow, re-price at execution; reject if the collateral now supports a loan
# more than this % below the quoted loan (stale-price / manipulation guard).
BORROW_REPRICE_TOL_PCT = _num("BORROW_REPRICE_TOL_PCT", 1)

ERC20_ABI = [
    {"inputs": [{"name": "a", "type": "address"}], "name": "balanceOf",
     "outputs": [{"name": "", "type": "uint256"}], "stateMutability": "view", "type": "function"},
    {"inputs": [], "name": "decimals",
     "outputs": [{"name": "", "type": "uint8"}], "stateMutability": "view", "type": "function"},
    {"inputs": [], "name": "symbol",
     "outputs": [{"name": "", "type": "string"}], "stateMutability": "view", "type": "function"},
    {"inputs": [{"name": "to", "type": "address"}, {"name": "amt", "type": "uint256"}],
     "name": "transfer", "outputs": [{"name": "", "type": "bool"}],
     "stateMutability": "nonpayable", "type": "function"},
]

w3 = Web3(Web3.HTTPProvider(ROBINHOOD_RPC, request_kwargs={"timeout": 12}))
w3_fallback = (Web3(Web3.HTTPProvider(ROBINHOOD_FALLBACK_RPC, request_kwargs={"timeout": 12}))
               if ROBINHOOD_FALLBACK_RPC and ROBINHOOD_FALLBACK_RPC != ROBINHOOD_RPC else None)


def validate_config() -> None:
    missing = [k for k, v in (("TELEGRAM_TOKEN", TELEGRAM_TOKEN),
                               ("DATABASE_URL", DATABASE_URL),
                               ("RLP_TREASURY_PRIVATE_KEY", TREASURY_PK)) if not v]
    if missing:
        for k in missing:
            logger.critical("Required env var not set: %s", k)
        raise SystemExit(1)
    if not COLLATERAL_WHITELIST:
        logger.warning("COLLATERAL_WHITELIST is empty — no tokens are borrowable.")


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------
_pool: ThreadedConnectionPool | None = None


def init_pool() -> None:
    global _pool
    _pool = ThreadedConnectionPool(2, 20, dsn=DATABASE_URL)
    logger.info("DB pool initialised")


@contextmanager
def db_conn():
    assert _pool is not None
    conn = _pool.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        _pool.putconn(conn)


def init_db() -> None:
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS rlp_users (
                telegram_id BIGINT PRIMARY KEY,
                username    TEXT,
                address     TEXT NOT NULL,
                private_key TEXT NOT NULL,
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS rlp_loans (
                id                SERIAL PRIMARY KEY,
                user_id           BIGINT NOT NULL,
                collateral_token  TEXT   NOT NULL,
                collateral_symbol TEXT,
                collateral_raw    NUMERIC(80,0) NOT NULL,
                collateral_dec    INT    NOT NULL,
                collateral_eth    DOUBLE PRECISION NOT NULL,   -- value at open
                open_mcap         DOUBLE PRECISION,            -- token mcap at open
                liq_mcap          DOUBLE PRECISION,            -- open_mcap * (1 - drop%)
                principal_eth     DOUBLE PRECISION NOT NULL,   -- ETH lent
                payoff_eth        DOUBLE PRECISION NOT NULL,   -- principal * (1+fee%)
                status            TEXT NOT NULL DEFAULT 'active',  -- active/liquidating/repaid/liquidated/error
                close_reason      TEXT,
                collateral_tx     TEXT,
                loan_tx           TEXT,
                close_tx          TEXT,
                recovered_eth     DOUBLE PRECISION,            -- ETH recovered by auto-sell on liquidation
                liquidation_tx    TEXT,
                warned            BOOLEAN DEFAULT FALSE,       -- near-liquidation DM sent
                opened_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                deadline          TIMESTAMP,
                closed_at         TIMESTAMP
            )
        """)
        # Idempotent migrations for pre-existing deployments.
        for col, ddl in (
            ("recovered_eth", "DOUBLE PRECISION"),
            ("liquidation_tx", "TEXT"),
            ("warned", "BOOLEAN DEFAULT FALSE"),
        ):
            cur.execute(f"ALTER TABLE rlp_loans ADD COLUMN IF NOT EXISTS {col} {ddl}")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_rlp_loans_user ON rlp_loans(user_id, status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_rlp_loans_active ON rlp_loans(status) WHERE status IN ('active','liquidating')")
    logger.info("DB schema up to date")


# ---------------------------------------------------------------------------
# Wallet / user
# ---------------------------------------------------------------------------
def create_wallet() -> tuple[str, str]:
    acct = EthAccount.create()
    return acct.address, acct.key.hex()


def get_or_create_user(telegram_id: int, username: str | None = None) -> tuple[dict, bool]:
    with db_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM rlp_users WHERE telegram_id=%s", (telegram_id,))
        row = cur.fetchone()
        if row:
            return dict(row), False
        addr, pk = create_wallet()
        cur.execute("""INSERT INTO rlp_users (telegram_id, username, address, private_key)
                       VALUES (%s,%s,%s,%s) RETURNING *""",
                    (telegram_id, username, addr, pk))
        return dict(cur.fetchone()), True


def get_user(telegram_id: int) -> dict | None:
    with db_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM rlp_users WHERE telegram_id=%s", (telegram_id,))
        row = cur.fetchone()
        return dict(row) if row else None


# ---------------------------------------------------------------------------
# EVM helpers
# ---------------------------------------------------------------------------
def _tx0x(h) -> str:
    """0x-prefixed hex for a tx hash — web3 v7 HexBytes.hex() omits 0x and
    Blockscout rejects a bare hash with 422."""
    try:
        s = h.hex()
    except AttributeError:
        s = str(h)
    return s if s.startswith("0x") else "0x" + s


def _broadcast(signed_raw: bytes) -> bytes:
    try:
        return w3.eth.send_raw_transaction(signed_raw)
    except Exception:
        if w3_fallback is not None:
            return w3_fallback.eth.send_raw_transaction(signed_raw)
        raise


def _gas_price() -> int:
    # Robinhood is a cheap L2 — network price + a tiny bump.
    return int(w3.eth.gas_price) + int(Web3.to_wei(0.01, "gwei"))


def get_eth_balance(addr: str) -> float:
    try:
        return float(Web3.from_wei(w3.eth.get_balance(Web3.to_checksum_address(addr)), "ether"))
    except Exception as e:
        logger.warning("get_eth_balance %s: %s", addr[:10], e)
        return 0.0


def get_token_balance_raw(addr: str, token: str) -> tuple[int, int]:
    try:
        c = w3.eth.contract(address=Web3.to_checksum_address(token), abi=ERC20_ABI)
        raw = c.functions.balanceOf(Web3.to_checksum_address(addr)).call()
        dec = c.functions.decimals().call()
        return int(raw), int(dec)
    except Exception as e:
        logger.warning("token bal %s/%s: %s", addr[:8], token[:8], e)
        return 0, 18


def token_symbol(token: str) -> str:
    try:
        return w3.eth.contract(address=Web3.to_checksum_address(token),
                               abi=ERC20_ABI).functions.symbol().call()
    except Exception:
        return token[:6]


_PRICE_CACHE: dict[str, tuple[float, float]] = {}


def _dex_price_mcap(token: str) -> tuple[float | None, float | None, str | None]:
    """(priceUsd, marketCap, symbol) for a Robinhood-chain token via DexScreener.
    Picks the deepest-liquidity RH pair."""
    try:
        r = requests.get(f"https://api.dexscreener.com/latest/dex/tokens/{token}", timeout=10)
        if r.status_code != 200:
            return None, None, None
        pairs = [p for p in (r.json().get("pairs") or []) if p.get("chainId") == "robinhood"]
        if not pairs:
            return None, None, None
        pairs.sort(key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0), reverse=True)
        p = pairs[0]
        price = float(p.get("priceUsd") or 0) or None
        mcap = float(p.get("marketCap") or p.get("fdv") or 0) or None
        sym = (p.get("baseToken") or {}).get("symbol")
        return price, mcap, sym
    except Exception as e:
        logger.warning("dex price %s: %s", token[:10], e)
        return None, None, None


def _dex_price_mcap_many(tokens: list[str]) -> dict[str, dict]:
    """Batch price/mcap for many RH tokens. DexScreener accepts up to 30
    comma-separated addresses per call → few HTTP requests for the whole book.
    Returns {token_lower: {'price','mcap','symbol'}} (deepest RH pair per token)."""
    out: dict[str, dict] = {}
    uniq = list(dict.fromkeys(t.lower() for t in tokens if t))
    for i in range(0, len(uniq), 30):
        chunk = uniq[i:i + 30]
        try:
            r = requests.get(
                "https://api.dexscreener.com/latest/dex/tokens/" + ",".join(chunk), timeout=12)
            if r.status_code != 200:
                continue
            best: dict[str, tuple[float, dict]] = {}
            for p in (r.json().get("pairs") or []):
                if p.get("chainId") != "robinhood":
                    continue
                addr = ((p.get("baseToken") or {}).get("address") or "").lower()
                if addr not in chunk:
                    continue
                liq = float((p.get("liquidity") or {}).get("usd") or 0)
                if addr not in best or liq > best[addr][0]:
                    best[addr] = (liq, p)
            for addr, (_liq, p) in best.items():
                out[addr] = {
                    "price": float(p.get("priceUsd") or 0) or None,
                    "mcap": float(p.get("marketCap") or p.get("fdv") or 0) or None,
                    "symbol": (p.get("baseToken") or {}).get("symbol"),
                }
        except Exception as e:
            logger.warning("batch price chunk %d: %s", i, e)
    return out


def eth_usd() -> float | None:
    hit = _PRICE_CACHE.get("ethusd")
    if hit and time.time() - hit[1] < 30:
        return hit[0]
    try:
        r = requests.get(f"https://api.dexscreener.com/latest/dex/tokens/{WETH_MAINNET}", timeout=10)
        pairs = [p for p in (r.json().get("pairs") or []) if p.get("chainId") == "ethereum"]
        best = 0.0
        for p in pairs:
            liq = float((p.get("liquidity") or {}).get("usd") or 0)
            pr = float(p.get("priceUsd") or 0)
            if pr > 0 and liq > best:
                best, price = liq, pr
        if best > 0:
            _PRICE_CACHE["ethusd"] = (price, time.time())
            return price
    except Exception as e:
        logger.warning("eth_usd: %s", e)
    return _PRICE_CACHE.get("ethusd", (None,))[0]


def send_eth(pk: str, to: str, amount_eth: float) -> tuple[bool, str]:
    try:
        acc = EthAccount.from_key(pk)
        txn = {
            "from": acc.address, "to": Web3.to_checksum_address(to),
            "value": Web3.to_wei(amount_eth, "ether"), "gas": 30_000,
            "gasPrice": _gas_price(),
            "nonce": w3.eth.get_transaction_count(acc.address), "chainId": CHAIN_ID,
        }
        signed = w3.eth.account.sign_transaction(txn, pk)
        h = _broadcast(signed.raw_transaction)
        rcpt = w3.eth.wait_for_transaction_receipt(h, timeout=RECEIPT_TIMEOUT)
        return (rcpt.status == 1), _tx0x(h)
    except Exception as e:
        logger.error("send_eth: %s", e)
        return False, str(e)


def send_token(pk: str, token: str, to: str, amount_raw: int) -> tuple[bool, str]:
    try:
        acc = EthAccount.from_key(pk)
        c = w3.eth.contract(address=Web3.to_checksum_address(token), abi=ERC20_ABI)
        fn = c.functions.transfer(Web3.to_checksum_address(to), int(amount_raw))
        try:
            gas = int(fn.estimate_gas({"from": acc.address}) * 3 // 2)
        except Exception:
            gas = 120_000
        txn = fn.build_transaction({
            "from": acc.address, "gas": max(80_000, min(400_000, gas)),
            "gasPrice": _gas_price(),
            "nonce": w3.eth.get_transaction_count(acc.address), "chainId": CHAIN_ID,
        })
        signed = w3.eth.account.sign_transaction(txn, pk)
        h = _broadcast(signed.raw_transaction)
        rcpt = w3.eth.wait_for_transaction_receipt(h, timeout=RECEIPT_TIMEOUT)
        return (rcpt.status == 1), _tx0x(h)
    except Exception as e:
        logger.error("send_token: %s", e)
        return False, str(e)


# ---------------------------------------------------------------------------
# Loan DB helpers
# ---------------------------------------------------------------------------
def create_loan(**kw) -> int:
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO rlp_loans
              (user_id, collateral_token, collateral_symbol, collateral_raw, collateral_dec,
               collateral_eth, open_mcap, liq_mcap, principal_eth, payoff_eth,
               status, collateral_tx, loan_tx, deadline)
            VALUES (%(user_id)s,%(token)s,%(symbol)s,%(raw)s,%(dec)s,%(coll_eth)s,%(open_mcap)s,
                    %(liq_mcap)s,%(principal)s,%(payoff)s,%(status)s,%(coll_tx)s,%(loan_tx)s,%(deadline)s)
            RETURNING id
        """, kw)
        return int(cur.fetchone()[0])


def get_loan(loan_id: int) -> dict | None:
    with db_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM rlp_loans WHERE id=%s", (loan_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def get_user_loans(user_id: int, active_only: bool = False) -> list[dict]:
    with db_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        q = "SELECT * FROM rlp_loans WHERE user_id=%s"
        if active_only:
            q += " AND status='active'"
        q += " ORDER BY opened_at DESC LIMIT 25"
        cur.execute(q, (user_id,))
        return [dict(r) for r in cur.fetchall()]


def get_all_active_loans() -> list[dict]:
    with db_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM rlp_loans WHERE status='active' ORDER BY id")
        return [dict(r) for r in cur.fetchall()]


# Loan states that count as "open" (collateral still custodied for that token).
_OPEN_STATUSES = ("active", "liquidating", "repaying")


def has_open_loan_for_token(user_id: int, token: str) -> bool:
    """One open loan per token per user. Prevents borrowing twice against the
    same collateral token while a position is still open."""
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM rlp_loans WHERE user_id=%s AND LOWER(collateral_token)=LOWER(%s) "
            "AND status = ANY(%s) LIMIT 1",
            (user_id, token, list(_OPEN_STATUSES)))
        return cur.fetchone() is not None


def open_loan_tokens(user_id: int) -> set[str]:
    """Lowercased set of tokens the user currently has an open loan against."""
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT LOWER(collateral_token) FROM rlp_loans "
            "WHERE user_id=%s AND status = ANY(%s)",
            (user_id, list(_OPEN_STATUSES)))
        return {r[0] for r in cur.fetchall()}


def claim_loan(loan_id: int, to_status: str) -> dict | None:
    """Atomically move a loan active→to_status. Exactly one caller can win, so
    repay and liquidation never both process the same loan. Returns the loan row
    if this caller claimed it, else None."""
    with db_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            UPDATE rlp_loans SET status=%s WHERE id=%s AND status='active' RETURNING *
        """, (to_status, loan_id))
        row = cur.fetchone()
        return dict(row) if row else None


def release_loan(loan_id: int) -> None:
    """Return a claimed-but-not-finalized loan to active (e.g. repay transfer failed)."""
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE rlp_loans SET status='active' WHERE id=%s AND status IN ('repaying','liquidating')",
                    (loan_id,))


def finalize_loan(loan_id: int, status: str, *, reason: str | None = None,
                  close_tx: str | None = None, liquidation_tx: str | None = None,
                  recovered_eth: float | None = None) -> None:
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("""
            UPDATE rlp_loans SET status=%s, close_reason=%s, close_tx=%s,
                   liquidation_tx=%s, recovered_eth=%s, closed_at=CURRENT_TIMESTAMP
            WHERE id=%s
        """, (status, reason, close_tx, liquidation_tx, recovered_eth, loan_id))


def mark_loan_warned(loan_id: int) -> None:
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE rlp_loans SET warned=TRUE WHERE id=%s", (loan_id,))


def mark_loan_funded(loan_id: int, loan_tx: str) -> None:
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE rlp_loans SET loan_tx=%s WHERE id=%s", (loan_tx, loan_id))


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------
def _btn(label: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(label, callback_data=data)


def fmt_mcap(m: float | None) -> str:
    if not m or m <= 0:
        return "n/a"
    if m >= 1e9:
        return f"${m/1e9:.2f}B"
    if m >= 1e6:
        return f"${m/1e6:.1f}M"
    if m >= 1e3:
        return f"${m/1e3:.0f}K"
    return f"${m:,.0f}"


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🏦 Borrow", "borrow"), _btn("📋 My Loans", "loans")],
        [_btn("📈 Trade", "trade"), _btn("💼 Wallet", "wallet")],
        [_btn("📥 Deposit", "deposit"), _btn("📤 Withdraw", "withdraw")],
        [_btn("ℹ️ How it works", "help")],
    ])


def build_start(user: dict, is_new: bool) -> tuple[str, InlineKeyboardMarkup]:
    if is_new:
        text = (
            "🏦 <b>Robinhood Lending Protocol</b>\n\n"
            "Your wallet is ready:\n\n"
            f"<b>Address:</b>\n<code>{user['address']}</code>\n"
            f"<b>Private key:</b>\n<code>{user['private_key']}</code>\n\n"
            "⚠️ <b>Save your key. Never share it.</b>\n\n"
            "Deposit a whitelisted Robinhood-chain token into this wallet, then "
            "<b>Borrow</b> ETH against it."
        )
    else:
        text = (
            "🏦 <b>Robinhood Lending Protocol</b>\n\n"
            f"Borrow up to <b>{LOAN_MAX_ETH:g} ETH</b> against whitelisted collateral "
            f"(locked at loan + <b>{COLLATERAL_BUFFER_PCT:g}%</b>).\n"
            f"Repay principal + <b>{REPAY_FEE_PCT:g}%</b> within <b>{LOAN_TERM_DAYS:g} days</b> "
            "to reclaim it. Falls below "
            f"<b>{LIQUIDATION_DROP_PCT:g}%</b> of the open market cap (or overdue) ⇒ liquidated."
        )
    return text, main_menu()


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tid = update.effective_user.id
    uname = update.effective_user.username
    user, is_new = await asyncio.to_thread(get_or_create_user, tid, uname)
    text, kb = build_start(user, is_new)
    await update.message.reply_text(text, reply_markup=kb, parse_mode="HTML")


def howitworks_text() -> str:
    return (
        "🛡️ <b>How Robinhood Lending Protocol works</b>\n\n"
        "RLP lets you borrow ETH against your Robinhood Chain tokens — no selling, "
        "no KYC — right here in Telegram.\n\n"

        "<b>1. Your wallet</b>\n"
        "On /start you get a Robinhood Chain wallet (address + private key shown once — "
        "<b>save the key</b>). Fund it by sending ETH or a whitelisted token to your address.\n\n"

        "<b>2. Borrow</b>\n"
        "• Deposit a whitelisted token, then tap 🏦 <b>Borrow</b>.\n"
        f"• Choose how much ETH you want — up to <b>{LOAN_MAX_ETH:g} ETH</b> per loan.\n"
        f"• We lock collateral worth your loan <b>+ {COLLATERAL_BUFFER_PCT:g}%</b> (priced live) — "
        "only that much; the rest of your balance stays in your wallet — and send you the ETH instantly.\n"
        "• One open loan per token at a time.\n\n"

        "<b>3. Repay</b>\n"
        f"Repay principal <b>+ {REPAY_FEE_PCT:g}%</b> anytime within <b>{LOAN_TERM_DAYS:g} days</b> "
        "to get your collateral back, from 📋 <b>My Loans</b>.\n\n"

        "<b>4. Liquidation</b>\n"
        "Your position is liquidated (collateral forfeited) if either:\n"
        f"• the token's market cap falls <b>{LIQUIDATION_DROP_PCT:g}%</b> below its level when you opened, or\n"
        f"• the <b>{LOAN_TERM_DAYS:g}-day</b> term expires unpaid.\n"
        "A 24/7 engine watches prices and auto-sells the collateral to ETH across Uniswap "
        "V2/V3/V4. You get a warning DM as your position nears the liquidation line.\n\n"

        "<b>5. Trade</b>\n"
        "Tap 📈 <b>Trade</b> or paste any Robinhood Chain token address to buy or sell it, "
        "routed to the deepest Uniswap V2/V3/V4 liquidity.\n\n"

        "<b>6. Withdraw</b>\n"
        "📤 <b>Withdraw</b> sends ETH or any token from your wallet to an external address.\n\n"

        "⚙️ <b>Terms:</b> "
        f"{LOAN_MAX_ETH:g} ETH max loan · loan + {COLLATERAL_BUFFER_PCT:g}% collateral · "
        f"{REPAY_FEE_PCT:g}% repay fee · {LOAN_TERM_DAYS:g}-day term · "
        f"liquidation at −{LIQUIDATION_DROP_PCT:g}% market cap.\n\n"

        "⚠️ <b>Custodial:</b> the bot holds your keys and custodies collateral. "
        "Only deposit what you're comfortable with."
    )


async def howitworks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        howitworks_text(),
        reply_markup=InlineKeyboardMarkup([[_btn("🏦 Borrow", "borrow"), _btn("🏠 Menu", "back")]]),
        parse_mode="HTML", disable_web_page_preview=True)


async def _edit(query, text: str, kb: InlineKeyboardMarkup) -> None:
    try:
        await query.edit_message_text(text, reply_markup=kb, parse_mode="HTML",
                                      disable_web_page_preview=True)
    except Exception:
        await query.message.reply_text(text, reply_markup=kb, parse_mode="HTML",
                                        disable_web_page_preview=True)


def _collateral_view(user: dict) -> tuple[float, float | None, list[dict]]:
    """Live ETH balance + eth/usd + the user's whitelisted-token holdings with valuation."""
    ethusd = eth_usd()
    holdings = []
    for token in COLLATERAL_WHITELIST:
        raw, dec = get_token_balance_raw(user["address"], token)
        if raw <= 0:
            continue
        amount = raw / (10 ** dec)
        price, mcap, sym = _dex_price_mcap(token)
        value_eth = (amount * price / ethusd) if (price and ethusd) else 0.0
        holdings.append({"token": token, "raw": raw, "dec": dec, "amount": amount,
                         "price": price, "mcap": mcap, "symbol": sym or token_symbol(token),
                         "value_eth": value_eth})
    return get_eth_balance(user["address"]), ethusd, holdings


def compute_borrow_terms(h: dict, ethusd: float | None,
                         desired_loan: float | None = None) -> dict | None:
    """Size the loan and the collateral to lock.

    `max_loan` = min(balance value / (1 + buffer%), LOAN_MAX_ETH). If
    `desired_loan` is given, the loan is that amount clamped to `max_loan`;
    otherwise it defaults to `max_loan`. We lock only collateral worth
    loan × (1 + buffer%) (priced live), leaving the rest in the wallet."""
    price, mcap = h.get("price"), h.get("mcap")
    if not price or not ethusd or h["raw"] <= 0:
        return None
    ratio = 1 + COLLATERAL_BUFFER_PCT / 100.0          # e.g. 1.40
    value_full_eth = h["amount"] * price / ethusd
    max_loan = min(value_full_eth / ratio, LOAN_MAX_ETH)
    if max_loan <= 0:
        return None
    loan = max_loan if desired_loan is None else min(max(0.0, desired_loan), max_loan)
    if loan <= 0:
        return None
    collateral_value_eth = loan * ratio
    price_eth = price / ethusd                          # ETH per token
    coll_tokens = collateral_value_eth / price_eth
    coll_raw = min(h["raw"], int(round(coll_tokens * (10 ** h["dec"]))))
    if coll_raw <= 0:
        return None
    return {
        "token": h["token"], "symbol": h["symbol"], "dec": h["dec"], "mcap": mcap,
        "loan": loan,
        "max_loan": max_loan,
        "coll_raw": coll_raw,
        "coll_amount": coll_raw / (10 ** h["dec"]),
        "collateral_value_eth": collateral_value_eth,
        "payoff": loan * (1 + REPAY_FEE_PCT / 100.0),
        "liq_mcap": (mcap or 0) * (1 - LIQUIDATION_DROP_PCT / 100.0),
    }


def treasury_can_fund(loan_eth: float) -> tuple[bool, float]:
    """Pre-flight: does the treasury hold enough ETH to disburse the loan plus
    the user gas top-up and its own gas? Returns (ok, treasury_balance)."""
    tre = EthAccount.from_key(TREASURY_PK).address
    bal = get_eth_balance(tre)
    needed = loan_eth + GAS_TOPUP + 0.0003  # loan + user gas top-up + treasury gas
    return (bal >= needed, bal)


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = query.data
    await query.answer()
    tid = update.effective_user.id
    user = await asyncio.to_thread(get_user, tid)
    if not user:
        await query.message.reply_text("Send /start first."); return

    if data == "back":
        t, k = build_start(user, False)
        await _edit(query, t, k); return

    if data == "help":
        await _edit(query, howitworks_text(),
            InlineKeyboardMarkup([[_btn("🏦 Borrow", "borrow"), _btn("⬅️ Back", "back")]])); return

    if data == "wallet":
        bal = await asyncio.to_thread(get_eth_balance, user["address"])
        await _edit(query,
            f"💼 <b>Your wallet</b>\n\n<code>{user['address']}</code>\n\n"
            f"Balance: <b>{bal:.6f} ETH</b>",
            InlineKeyboardMarkup([[_btn("🔑 Private key", "pk")], [_btn("⬅️ Back", "back")]])); return

    if data == "pk":
        await _edit(query,
            f"🔑 <b>Private key</b>\n\n<code>{user['private_key']}</code>\n\n"
            "⚠️ Never share this.",
            InlineKeyboardMarkup([[_btn("⬅️ Back", "wallet")]])); return

    if data == "deposit":
        wl = "\n".join(f"• <code>{a}</code>" for a in COLLATERAL_WHITELIST) or "• (none set)"
        await _edit(query,
            "📥 <b>Deposit collateral</b>\n\n"
            "Send a whitelisted token to your RLP wallet:\n"
            f"<code>{user['address']}</code>\n\n"
            f"<b>Whitelisted tokens:</b>\n{wl}\n\n"
            "Then tap 🏦 Borrow.",
            InlineKeyboardMarkup([[_btn("🏦 Borrow", "borrow")], [_btn("⬅️ Back", "back")]])); return

    if data == "borrow":
        await _edit(query, "⏳ Reading your collateral…",
                    InlineKeyboardMarkup([[_btn("⬅️ Back", "back")]]))
        _bal, _eu, holdings = await asyncio.to_thread(_collateral_view, user)
        if not holdings:
            await _edit(query,
                "🏦 <b>Borrow</b>\n\nNo whitelisted collateral found in your wallet.\n"
                "Deposit one first.",
                InlineKeyboardMarkup([[_btn("📥 Deposit", "deposit")], [_btn("⬅️ Back", "back")]]))
            return
        open_tokens = await asyncio.to_thread(open_loan_tokens, tid)
        _ethusd = await asyncio.to_thread(eth_usd)
        rows, lines, pickable = [], [], 0
        for h in holdings:
            if h["token"].lower() in open_tokens:
                lines.append(f"• <b>{h['symbol']}</b>: {h['amount']:,.4f} "
                             f"— 🔒 open loan (repay to borrow again)")
                continue
            terms = compute_borrow_terms(h, _ethusd)
            if not terms:
                lines.append(f"• <b>{h['symbol']}</b>: {h['amount']:,.4f} — value too low to borrow")
                continue
            lines.append(f"• <b>{h['symbol']}</b>: {h['amount']:,.4f} "
                         f"→ borrow <b>{terms['loan']:.4f} ETH</b> "
                         f"(locks {terms['coll_amount']:,.4f} {h['symbol']})")
            rows.append([_btn(f"Borrow against {h['symbol']}", f"bpick:{h['token']}")])
            pickable += 1
        if open_tokens:
            rows.append([_btn("📋 My Loans", "loans")])
        rows.append([_btn("⬅️ Back", "back")])
        hint = ("\n\nPick collateral:" if pickable else
                "\n\nAll your tokens already have open loans. Repay one to borrow again.")
        await _edit(query, "🏦 <b>Borrow</b>\n\n" + "\n".join(lines) + hint,
                    InlineKeyboardMarkup(rows))
        return

    if data.startswith("bpick:"):
        token = data.split(":", 1)[1]
        if token.lower() not in COLLATERAL_WHITELIST:
            await query.answer("Not whitelisted.", show_alert=True); return
        if await asyncio.to_thread(has_open_loan_for_token, tid, token):
            await _edit(query,
                "🔒 <b>You already have an open loan on this token.</b>\n\n"
                "Only one loan per token at a time. Repay the open one first.",
                InlineKeyboardMarkup([[_btn("📋 My Loans", "loans")], [_btn("⬅️ Back", "borrow")]]))
            return
        _bal, ethusd, holdings = await asyncio.to_thread(_collateral_view, user)
        h = next((x for x in holdings if x["token"].lower() == token.lower()), None)
        if not h:
            await _edit(query, "❌ You no longer hold that token.",
                        InlineKeyboardMarkup([[_btn("⬅️ Back", "borrow")]])); return
        terms = compute_borrow_terms(h, ethusd)  # defaults to the max loan
        if not terms:
            await _edit(query, "❌ Couldn't value this collateral, or it's too small to borrow against.",
                        InlineKeyboardMarkup([[_btn("⬅️ Back", "borrow")]])); return
        max_loan = terms["max_loan"]
        presets = [a for a in (0.01, 0.02, 0.05, 0.1) if a <= max_loan + 1e-9]
        rows = []
        for i in range(0, len(presets), 3):
            rows.append([_btn(f"{a:g} ETH", f"bamt:{token}:{a:g}") for a in presets[i:i + 3]])
        rows.append([_btn(f"Max · {max_loan:.4f} ETH", f"bamt:{token}:{max_loan:.6f}")])
        rows.append([_btn("✏️ Custom amount", f"bcust:{token}")])
        rows.append([_btn("⬅️ Back", "borrow")])
        await _edit(query,
            f"🏦 <b>Borrow against {h['symbol']}</b>\n\n"
            f"You can borrow up to <b>{max_loan:.4f} ETH</b>.\n"
            f"We lock collateral worth your chosen loan + <b>{COLLATERAL_BUFFER_PCT:g}%</b> "
            "(priced live); the rest stays in your wallet.\n\n"
            "How much ETH do you want to borrow?",
            InlineKeyboardMarkup(rows))
        return

    if data.startswith("bamt:"):
        _, token, amt = data.split(":", 2)
        try:
            desired = float(amt)
        except ValueError:
            await query.answer("Bad amount.", show_alert=True); return
        await _present_borrow_confirm(query, context, user, token, desired, is_query=True)
        return

    if data.startswith("bcust:"):
        token = data.split(":", 1)[1]
        context.user_data["await"] = {"kind": "loan_amt", "token": token}
        await _edit(query,
            "✏️ Reply with the amount of <b>ETH</b> you want to borrow (e.g. <code>0.05</code>).",
            InlineKeyboardMarkup([[_btn("⬅️ Back", f"bpick:{token}")]])); return

    if data.startswith("bgo:"):
        await _execute_borrow(update, context, query, user, data.split(":", 1)[1])
        return

    if data == "loans":
        loans = await asyncio.to_thread(get_user_loans, tid, False)
        if not loans:
            await _edit(query, "📋 <b>My Loans</b>\n\nNo loans yet.",
                        InlineKeyboardMarkup([[_btn("🏦 Borrow", "borrow")], [_btn("⬅️ Back", "back")]]))
            return
        rows = []
        for ln in loans:
            badge = {"active": "🟢", "repaid": "✅", "liquidated": "🔴",
                     "liquidating": "⏳", "repaying": "⏳", "error": "⚠️"}.get(ln["status"], "•")
            rows.append([_btn(f"{badge} #{ln['id']} {ln['collateral_symbol']} · {ln['principal_eth']:.3f} ETH",
                              f"loan:{ln['id']}")])
        rows.append([_btn("⬅️ Back", "back")])
        await _edit(query, "📋 <b>My Loans</b>\n\nSelect a loan:", InlineKeyboardMarkup(rows))
        return

    if data.startswith("loan:"):
        ln = await asyncio.to_thread(get_loan, int(data.split(":", 1)[1]))
        if not ln or ln["user_id"] != tid:
            await query.answer("Not found.", show_alert=True); return
        _p, mcap, _s = await asyncio.to_thread(_dex_price_mcap, ln["collateral_token"])
        dl = ln["deadline"].strftime("%Y-%m-%d %H:%M") if ln["deadline"] else "—"
        text = (
            f"📋 <b>Loan #{ln['id']}</b> — {ln['status'].upper()}\n\n"
            f"Collateral: <b>{ln['collateral_symbol']}</b> "
            f"({float(ln['collateral_raw'])/(10**ln['collateral_dec']):,.4f})\n"
            f"Borrowed: <b>{ln['principal_eth']:.4f} ETH</b>\n"
            f"Repay to reclaim: <b>{ln['payoff_eth']:.4f} ETH</b>\n"
            f"Open mcap: <b>{fmt_mcap(ln['open_mcap'])}</b> · Liq mcap: <b>{fmt_mcap(ln['liq_mcap'])}</b>\n"
            f"Live mcap: <b>{fmt_mcap(mcap)}</b>\n"
            f"Deadline: <b>{dl}</b>")
        if ln["status"] == "liquidated" and ln.get("recovered_eth") is not None:
            text += f"\nRecovered by protocol: <b>{float(ln['recovered_eth']):.4f} ETH</b>"
        rows = []
        if ln["status"] == "active":
            rows.append([_btn(f"💸 Repay {ln['payoff_eth']:.4f} ETH", f"repay:{ln['id']}")])
        rows.append([_btn("⬅️ Back", "loans")])
        await _edit(query, text, InlineKeyboardMarkup(rows))
        return

    if data.startswith("repay:"):
        await _execute_repay(update, context, query, user, int(data.split(":", 1)[1]))
        return

    # ── Trading ──
    if data == "trade":
        bal = await asyncio.to_thread(get_eth_balance, user["address"])
        await _edit(query,
            "📈 <b>Trade on Robinhood Chain</b>\n\n"
            f"Balance: <b>{bal:.6f} ETH</b>\n\n"
            "Paste any Robinhood Chain token address to buy or sell it "
            "(routed across Uniswap V2 / V3 / V4).",
            InlineKeyboardMarkup([[_btn("⬅️ Back", "back")]]))
        return

    if data.startswith("tk:"):
        token = data.split(":", 1)[1]
        text, kb = await asyncio.to_thread(build_token_panel, user, token)
        await _edit(query, text, kb); return

    if data.startswith("buy:"):
        _, token, amt = data.split(":", 2)
        await _do_buy(query, context, user, token, float(amt)); return

    if data.startswith("buyc:"):
        token = data.split(":", 1)[1]
        context.user_data["await"] = {"kind": "buy_amt", "token": token}
        await _edit(query,
            "⌨️ Reply with the amount of <b>ETH</b> to spend (e.g. <code>0.03</code>).",
            InlineKeyboardMarkup([[_btn("⬅️ Back", f"tk:{token}")]])); return

    if data.startswith("sell:"):
        _, token, pct = data.split(":", 2)
        await _do_sell(query, context, user, token, int(pct)); return

    # ── Withdraw ──
    if data == "withdraw":
        bal = await asyncio.to_thread(get_eth_balance, user["address"])
        await _edit(query,
            "📤 <b>Withdraw</b>\n\n"
            f"Balance: <b>{bal:.6f} ETH</b>\n\n"
            "Move ETH or any token out of your RLP wallet to an external address.",
            InlineKeyboardMarkup([
                [_btn("Withdraw ETH", "wd_eth")],
                [_btn("Withdraw a token", "wd_tok")],
                [_btn("⬅️ Back", "back")]])); return

    if data == "wd_eth":
        context.user_data["await"] = {"kind": "wd_eth"}
        await _edit(query,
            "📤 <b>Withdraw ETH</b>\n\n"
            "Reply with:\n<code>&lt;destination address&gt; &lt;amount|all&gt;</code>\n\n"
            "Example: <code>0xAbc...123 0.5</code>  or  <code>0xAbc...123 all</code>",
            InlineKeyboardMarkup([[_btn("⬅️ Back", "withdraw")]])); return

    if data == "wd_tok":
        context.user_data["await"] = {"kind": "wd_tok"}
        await _edit(query,
            "📤 <b>Withdraw a token</b>\n\n"
            "Reply with:\n<code>&lt;token address&gt; &lt;destination&gt; &lt;amount|all&gt;</code>\n\n"
            "Example: <code>0xToken... 0xDest... all</code>",
            InlineKeyboardMarkup([[_btn("⬅️ Back", "withdraw")]])); return


async def _present_borrow_confirm(obj, context, user: dict, token: str,
                                  desired: float, is_query: bool) -> None:
    """Size the loan to `desired` ETH, run guards + treasury pre-check, and show
    the confirm screen. `obj` is a callback query (is_query) or a message."""
    async def out(text, kb):
        if is_query:
            await _edit(obj, text, kb)
        else:
            await obj.reply_text(text, reply_markup=kb, parse_mode="HTML",
                                 disable_web_page_preview=True)

    if token.lower() not in COLLATERAL_WHITELIST:
        await out("❌ Not a whitelisted token.", InlineKeyboardMarkup([[_btn("⬅️ Back", "borrow")]])); return
    if await asyncio.to_thread(has_open_loan_for_token, user["telegram_id"], token):
        await out("🔒 <b>You already have an open loan on this token.</b>\nRepay it first.",
                  InlineKeyboardMarkup([[_btn("📋 My Loans", "loans")], [_btn("⬅️ Back", "borrow")]])); return
    _bal, ethusd, holdings = await asyncio.to_thread(_collateral_view, user)
    h = next((x for x in holdings if x["token"].lower() == token.lower()), None)
    if not h:
        await out("❌ You no longer hold that token.", InlineKeyboardMarkup([[_btn("⬅️ Back", "borrow")]])); return
    terms = compute_borrow_terms(h, ethusd, desired)
    if not terms:
        await out("❌ That amount is too small, or the collateral couldn't be valued.",
                  InlineKeyboardMarkup([[_btn("⬅️ Back", f"bpick:{token}")]])); return
    ok_fund, _tre = await asyncio.to_thread(treasury_can_fund, terms["loan"])
    if not ok_fund:
        await out("⚠️ <b>Protocol liquidity too low right now.</b>\n\n"
                  f"The treasury can't fund a {terms['loan']:.4f} ETH loan yet. "
                  "Please try again later. (Your token was not touched.)",
                  InlineKeyboardMarkup([[_btn("⬅️ Back", "borrow")]])); return
    context.user_data.pop("await", None)
    context.user_data["borrow"] = {
        "token": token, "raw": terms["coll_raw"], "dec": terms["dec"],
        "value_eth": terms["collateral_value_eth"], "mcap": terms["mcap"],
        "loan": terms["loan"], "payoff": terms["payoff"], "symbol": terms["symbol"]}
    capped = desired > terms["max_loan"] + 1e-9
    note = f"\n<i>(capped to your max of {terms['max_loan']:.4f} ETH)</i>" if capped else ""
    await out(
        f"🏦 <b>Confirm loan</b>\n\n"
        f"You receive: <b>{terms['loan']:.4f} ETH</b>{note}\n"
        f"Collateral locked: <b>{terms['coll_amount']:,.4f} {terms['symbol']}</b> "
        f"(≈{terms['collateral_value_eth']:.4f} ETH, {COLLATERAL_BUFFER_PCT:g}% over the loan)\n"
        f"Open mcap: <b>{fmt_mcap(terms['mcap'])}</b>\n\n"
        f"Repay: <b>{terms['payoff']:.4f} ETH</b> (+{REPAY_FEE_PCT:g}%) within <b>{LOAN_TERM_DAYS:g}d</b>\n"
        f"Liquidation mcap: <b>{fmt_mcap(terms['liq_mcap'])}</b> (−{LIQUIDATION_DROP_PCT:g}%)\n\n"
        "The rest of your balance stays in your wallet. Proceed?",
        InlineKeyboardMarkup([[_btn("✅ Confirm borrow", f"bgo:{token}")],
                              [_btn("⬅️ Back", f"bpick:{token}")]]))


async def _execute_borrow(update, context, query, user: dict, token: str) -> None:
    b = context.user_data.get("borrow")
    if not b or b["token"].lower() != token.lower():
        await query.answer("Session expired — reopen Borrow.", show_alert=True); return
    if b["loan"] <= 0:
        await _edit(query, "❌ Couldn't value the collateral. Try again.",
                    InlineKeyboardMarkup([[_btn("⬅️ Back", "borrow")]])); return

    # Race-safe re-check: no second loan on a token with an open position.
    if await asyncio.to_thread(has_open_loan_for_token, tid_of(update), token):
        context.user_data.pop("borrow", None)
        await _edit(query,
            "🔒 <b>You already have an open loan on this token.</b>\n\n"
            "Only one loan per token at a time. Repay the open one first.",
            InlineKeyboardMarkup([[_btn("📋 My Loans", "loans")], [_btn("⬅️ Back", "borrow")]])); return

    treasury = EthAccount.from_key(TREASURY_PK).address

    # 0. PRE-FLIGHT: confirm the treasury can fund the loan BEFORE we touch the
    #    user's collateral. Prevents locking a token when liquidity is empty.
    ok_fund, tre_bal = await asyncio.to_thread(treasury_can_fund, b["loan"])
    if not ok_fund:
        context.user_data.pop("borrow", None)
        await _edit(query,
            "⚠️ <b>Protocol liquidity too low right now.</b>\n\n"
            f"The treasury can't fund a {b['loan']:.4f} ETH loan at the moment. "
            "Please try again later.\n\n<b>Your token was not touched.</b>",
            InlineKeyboardMarkup([[_btn("⬅️ Back", "borrow")]])); return

    # 0b. RE-PRICE at execution. Terms were quoted at confirm time; a token's
    #     price can move (or be manipulated) before the user taps Confirm. Never
    #     disburse more ETH than the CURRENT collateral value supports.
    price_now, mcap_now, _sym = await asyncio.to_thread(_dex_price_mcap, token)
    ethusd_now = await asyncio.to_thread(eth_usd)
    if not price_now or not ethusd_now:
        context.user_data.pop("borrow", None)
        await _edit(query, "⚠️ Couldn't re-check the price just now. Please reopen Borrow.",
                    InlineKeyboardMarkup([[_btn("🏦 Borrow", "borrow")]])); return
    coll_value_now = (int(b["raw"]) / (10 ** b["dec"])) * price_now / ethusd_now
    max_loan_now = coll_value_now / (1 + COLLATERAL_BUFFER_PCT / 100.0)
    if b["loan"] > max_loan_now * (1 + BORROW_REPRICE_TOL_PCT / 100.0):
        context.user_data.pop("borrow", None)
        await _edit(query,
            "⚠️ <b>Price moved while you were confirming.</b>\n\n"
            "Your quote is stale. Reopen Borrow for fresh terms.\n\n"
            "<b>Your token was not touched.</b>",
            InlineKeyboardMarkup([[_btn("🏦 Borrow", "borrow")]])); return
    # Record the loan against the fresh valuation.
    b["value_eth"] = coll_value_now
    b["mcap"] = mcap_now

    await _edit(query, "⏳ <b>Locking collateral…</b>",
                InlineKeyboardMarkup([[_btn("⬅️ Back", "back")]]))

    # 1. Ensure the user can pay gas to move the collateral.
    if await asyncio.to_thread(get_eth_balance, user["address"]) < GAS_MIN:
        ok, tx = await asyncio.to_thread(send_eth, TREASURY_PK, user["address"], GAS_TOPUP)
        if not ok:
            await _edit(query, f"❌ Gas top-up failed: {tx[:120]}",
                        InlineKeyboardMarkup([[_btn("⬅️ Back", "borrow")]])); return
        await asyncio.sleep(2)

    # 2. Move collateral user -> treasury.
    ok, coll_tx = await asyncio.to_thread(
        send_token, user["private_key"], token, treasury, int(b["raw"]))
    if not ok:
        await _edit(query, f"❌ Couldn't lock collateral: {coll_tx[:140]}",
                    InlineKeyboardMarkup([[_btn("⬅️ Back", "borrow")]])); return

    # 3. Record the loan (funded next) so we never lose track of custody.
    liq_mcap = (b["mcap"] or 0) * (1 - LIQUIDATION_DROP_PCT / 100.0)
    deadline = dt.datetime.utcnow() + dt.timedelta(days=LOAN_TERM_DAYS)
    loan_id = await asyncio.to_thread(create_loan,
        user_id=tid_of(update), token=token, symbol=b["symbol"], raw=str(int(b["raw"])),
        dec=b["dec"], coll_eth=b["value_eth"], open_mcap=b["mcap"], liq_mcap=liq_mcap,
        principal=b["loan"], payoff=b["payoff"], status="active",
        coll_tx=coll_tx, loan_tx=None, deadline=deadline)

    # 4. Send the loan ETH treasury -> user.
    ok, loan_tx = await asyncio.to_thread(send_eth, TREASURY_PK, user["address"], b["loan"])
    if not ok:
        await asyncio.to_thread(finalize_loan, loan_id, "error", reason=f"funding_failed:{loan_tx[:80]}")
        await _edit(query,
            f"⚠️ Collateral locked (loan #{loan_id}) but sending ETH failed:\n{loan_tx[:140]}\n\n"
            "Support will resolve this — your collateral is safe.",
            InlineKeyboardMarkup([[_btn("⬅️ Back", "back")]])); return
    await asyncio.to_thread(mark_loan_funded, loan_id, loan_tx)
    context.user_data.pop("borrow", None)

    await _edit(query,
        f"✅ <b>Loan #{loan_id} funded</b>\n\n"
        f"Received: <b>{b['loan']:.4f} ETH</b>\n"
        f"Repay <b>{b['payoff']:.4f} ETH</b> within <b>{LOAN_TERM_DAYS:g} days</b> to reclaim "
        f"your {b['symbol']}.\n"
        f"Tx: <a href='{EXPLORER_TX}{loan_tx}'>{loan_tx[:12]}…</a>",
        InlineKeyboardMarkup([[_btn("📋 My Loans", "loans")], [_btn("⬅️ Back", "back")]]))
    await _log(context, f"Loan #{loan_id}: {b['symbol']} → {b['loan']:.4f} ETH (user {tid_of(update)})")


async def _execute_repay(update, context, query, user: dict, loan_id: int) -> None:
    ln = await asyncio.to_thread(get_loan, loan_id)
    if not ln or ln["user_id"] != tid_of(update) or ln["status"] != "active":
        await query.answer("Loan not repayable.", show_alert=True); return
    payoff = float(ln["payoff_eth"])
    bal = await asyncio.to_thread(get_eth_balance, user["address"])
    if bal < payoff:
        await _edit(query,
            f"❌ <b>Insufficient ETH to repay</b>\n\n"
            f"Need <b>{payoff:.4f} ETH</b> (+gas), have <b>{bal:.6f} ETH</b>.\n"
            "Top up your wallet and try again.",
            InlineKeyboardMarkup([[_btn("⬅️ Back", f"loan:{loan_id}")]])); return

    treasury = EthAccount.from_key(TREASURY_PK).address
    await _edit(query, "⏳ <b>Processing repayment…</b>",
                InlineKeyboardMarkup([[_btn("⬅️ Back", "back")]]))

    # 1. Claim the loan FIRST (atomic active→repaying) so the monitor can't
    #    liquidate it while we take the money.
    claimed = await asyncio.to_thread(claim_loan, loan_id, "repaying")
    if not claimed:
        await _edit(query, "⚠️ This loan is being liquidated or already closed — check My Loans.",
                    InlineKeyboardMarkup([[_btn("📋 My Loans", "loans")]])); return

    # 2. Take payoff ETH user -> treasury. On failure, release the claim.
    ok, pay_tx = await asyncio.to_thread(send_eth, user["private_key"], treasury, payoff)
    if not ok:
        await asyncio.to_thread(release_loan, loan_id)
        await _edit(query, f"❌ Repayment transfer failed: {pay_tx[:140]}",
                    InlineKeyboardMarkup([[_btn("⬅️ Back", f"loan:{loan_id}")]])); return

    # 3. Return collateral treasury -> user, then finalize.
    ok, back_tx = await asyncio.to_thread(
        send_token, TREASURY_PK, ln["collateral_token"], user["address"], int(float(ln["collateral_raw"])))
    await asyncio.to_thread(finalize_loan, loan_id, "repaid", reason="user_repaid",
                            close_tx=(back_tx if ok else pay_tx))
    if not ok:
        await _edit(query,
            f"⚠️ Repayment received but returning collateral failed:\n{back_tx[:140]}\n"
            "Support will send it manually.",
            InlineKeyboardMarkup([[_btn("⬅️ Back", "back")]])); return

    await _edit(query,
        f"✅ <b>Loan #{loan_id} repaid</b>\n\n"
        f"Your <b>{ln['collateral_symbol']}</b> collateral has been returned.\n"
        f"Tx: <a href='{EXPLORER_TX}{back_tx}'>{back_tx[:12]}…</a>",
        InlineKeyboardMarkup([[_btn("📋 My Loans", "loans")], [_btn("⬅️ Back", "back")]]))
    await _log(context, f"Loan #{loan_id} repaid ({ln['collateral_symbol']})")


def tid_of(update: Update) -> int:
    return update.effective_user.id


async def _log(context, text: str) -> None:
    if LOG_GROUP_ID:
        try:
            await context.bot.send_message(LOG_GROUP_ID, f"🏦 {text}")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Trading (buy / sell on Robinhood Chain, like Strix) + Withdraw
# ---------------------------------------------------------------------------
def _fmt_price(p: float | None) -> str:
    if not p or p <= 0:
        return "n/a"
    return f"${p:.8f}".rstrip("0").rstrip(".") if p < 1 else f"${p:,.4f}"


def build_token_panel(user: dict, token: str) -> tuple[str, InlineKeyboardMarkup]:
    token = Web3.to_checksum_address(token) if token.lower().startswith("0x") else token
    price, mcap, sym = _dex_price_mcap(token)
    raw, dec = get_token_balance_raw(user["address"], token)
    amt = raw / (10 ** dec)
    ethusd = eth_usd()
    eth_bal = get_eth_balance(user["address"])
    val_eth = (amt * price / ethusd) if (price and ethusd) else 0.0
    sym = sym or token_symbol(token)
    if not price:
        return ("❌ Couldn't find this token on Robinhood Chain (no DexScreener pair).\n"
                f"<code>{token}</code>",
                InlineKeyboardMarkup([[_btn("⬅️ Back", "trade")]]))
    text = (
        f"📈 <b>{sym}</b>\n<code>{token}</code>\n\n"
        f"Price: <b>{_fmt_price(price)}</b>\n"
        f"Market cap: <b>{fmt_mcap(mcap)}</b>\n\n"
        f"Your balance: <b>{amt:,.4f} {sym}</b> (≈{val_eth:.4f} ETH)\n"
        f"Wallet ETH: <b>{eth_bal:.6f}</b>")
    rows = [
        [_btn(f"Buy {a:g} ETH", f"buy:{token}:{a:g}") for a in BUY_PRESETS[:2]],
        [_btn(f"Buy {a:g} ETH", f"buy:{token}:{a:g}") for a in BUY_PRESETS[2:]]
        + [_btn("Buy custom", f"buyc:{token}")],
    ]
    if raw > 0:
        rows.append([_btn(f"Sell {p}%", f"sell:{token}:{p}") for p in SELL_PRESETS])
    rows.append([_btn("🔄 Refresh", f"tk:{token}"), _btn("⬅️ Back", "back")])
    return text, InlineKeyboardMarkup(rows)


async def _run_buy(user: dict, token: str, eth_amt: float) -> tuple[str, InlineKeyboardMarkup]:
    ok, tx, got = await asyncio.to_thread(swap.buy_with_eth, user["private_key"], token, eth_amt, 15.0)
    if not ok:
        return (f"❌ <b>Buy failed</b>\n{tx[:180]}",
                InlineKeyboardMarkup([[_btn("⬅️ Back", f"tk:{token}")]]))
    text, kb = await asyncio.to_thread(build_token_panel, user, token)
    return (f"✅ <b>Bought</b> with {eth_amt:g} ETH\n"
            f"Tx: <a href='{EXPLORER_TX}{tx}'>{tx[:12]}…</a>\n\n" + text, kb)


async def _run_sell(user: dict, token: str, pct: int) -> tuple[str, InlineKeyboardMarkup]:
    raw, dec = await asyncio.to_thread(get_token_balance_raw, user["address"], token)
    amt_raw = raw if pct >= 100 else raw * pct // 100
    if amt_raw <= 0:
        return ("❌ No balance to sell.", InlineKeyboardMarkup([[_btn("⬅️ Back", f"tk:{token}")]]))
    ok, tx, eth = await asyncio.to_thread(swap.sell_amount_for_eth, user["private_key"], token, amt_raw, 15.0)
    if not ok:
        return (f"❌ <b>Sell failed</b>\n{tx[:180]}",
                InlineKeyboardMarkup([[_btn("⬅️ Back", f"tk:{token}")]]))
    text, kb = await asyncio.to_thread(build_token_panel, user, token)
    return (f"✅ <b>Sold {pct}%</b> for {eth:.6f} ETH\n"
            f"Tx: <a href='{EXPLORER_TX}{tx}'>{tx[:12]}…</a>\n\n" + text, kb)


async def _do_buy(query, context, user: dict, token: str, eth_amt: float) -> None:
    await _edit(query, "⏳ <b>Buying…</b>", InlineKeyboardMarkup([[_btn("⬅️ Back", f"tk:{token}")]]))
    text, kb = await _run_buy(user, token, eth_amt)
    await _edit(query, text, kb)


async def _do_sell(query, context, user: dict, token: str, pct: int) -> None:
    await _edit(query, "⏳ <b>Selling…</b>", InlineKeyboardMarkup([[_btn("⬅️ Back", f"tk:{token}")]]))
    text, kb = await _run_sell(user, token, pct)
    await _edit(query, text, kb)


async def _do_withdraw_eth(msg, user: dict, dest: str, amount_str: str) -> None:
    bal = await asyncio.to_thread(get_eth_balance, user["address"])
    if amount_str.lower() == "all":
        amount = max(0.0, bal - 0.0002)  # leave dust for gas
    else:
        try:
            amount = float(amount_str)
        except ValueError:
            await msg.reply_text("Couldn't parse the amount."); return
    if amount <= 0 or amount > bal:
        await msg.reply_text(f"Amount exceeds balance ({bal:.6f} ETH)."); return
    note = await msg.reply_text("⏳ Sending ETH…")
    ok, tx = await asyncio.to_thread(send_eth, user["private_key"], dest, amount)
    if ok:
        await note.edit_text(
            f"✅ Sent <b>{amount:.6f} ETH</b> to <code>{dest}</code>\n"
            f"Tx: <a href='{EXPLORER_TX}{tx}'>{tx[:12]}…</a>",
            parse_mode="HTML", disable_web_page_preview=True)
    else:
        await note.edit_text(f"❌ Withdraw failed: {tx[:180]}")


async def _do_withdraw_token(msg, user: dict, token: str, dest: str, amount_str: str) -> None:
    raw, dec = await asyncio.to_thread(get_token_balance_raw, user["address"], token)
    if raw <= 0:
        await msg.reply_text("You don't hold any of that token."); return
    if amount_str.lower() == "all":
        amt_raw = raw
    else:
        try:
            amt_raw = int(float(amount_str) * (10 ** dec))
        except ValueError:
            await msg.reply_text("Couldn't parse the amount."); return
    if amt_raw <= 0 or amt_raw > raw:
        await msg.reply_text(f"Amount exceeds balance ({raw/(10**dec):,.4f})."); return
    if await asyncio.to_thread(get_eth_balance, user["address"]) < GAS_MIN:
        await msg.reply_text("⚠️ You need a little ETH in this wallet to pay gas for the transfer."); return
    note = await msg.reply_text("⏳ Sending token…")
    ok, tx = await asyncio.to_thread(send_token, user["private_key"], token, dest, amt_raw)
    if ok:
        await note.edit_text(
            f"✅ Sent <b>{amt_raw/(10**dec):,.4f}</b> tokens to <code>{dest}</code>\n"
            f"Tx: <a href='{EXPLORER_TX}{tx}'>{tx[:12]}…</a>",
            parse_mode="HTML", disable_web_page_preview=True)
    else:
        await note.edit_text(f"❌ Withdraw failed: {tx[:180]}")


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    text = (msg.text or "").strip()
    tid = update.effective_user.id
    user = await asyncio.to_thread(get_user, tid)
    if not user:
        await msg.reply_text("Send /start first."); return

    aw = context.user_data.get("await")
    if aw:
        context.user_data.pop("await", None)
        kind = aw.get("kind")
        if kind == "buy_amt":
            token = aw["token"]
            try:
                amt = float(text.split()[0])
            except (ValueError, IndexError):
                await msg.reply_text("Couldn't parse the amount. Reopen the token to try again."); return
            note = await msg.reply_text("⏳ <b>Buying…</b>", parse_mode="HTML")
            rtext, kb = await _run_buy(user, token, amt)
            await note.edit_text(rtext, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
            return
        if kind == "loan_amt":
            token = aw["token"]
            try:
                desired = float(text.split()[0])
            except (ValueError, IndexError):
                await msg.reply_text("Couldn't parse the amount. Reopen Borrow to try again."); return
            await _present_borrow_confirm(msg, context, user, token, desired, is_query=False); return
        if kind == "wd_eth":
            parts = text.split()
            if len(parts) < 2 or not _ADDR_RE.fullmatch(parts[0]):
                await msg.reply_text("Format: <code>&lt;dest address&gt; &lt;amount|all&gt;</code>", parse_mode="HTML"); return
            await _do_withdraw_eth(msg, user, parts[0], parts[1]); return
        if kind == "wd_tok":
            parts = text.split()
            if len(parts) < 3 or not _ADDR_RE.fullmatch(parts[0]) or not _ADDR_RE.fullmatch(parts[1]):
                await msg.reply_text("Format: <code>&lt;token&gt; &lt;dest&gt; &lt;amount|all&gt;</code>", parse_mode="HTML"); return
            await _do_withdraw_token(msg, user, parts[0], parts[1], parts[2]); return

    # No pending prompt: a pasted token address opens the trade panel.
    m = _ADDR_RE.search(text)
    if m:
        rtext, kb = await asyncio.to_thread(build_token_panel, user, m.group(0))
        await msg.reply_text(rtext, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)


# ---------------------------------------------------------------------------
# Risk monitor — continuous, batched pricing, threaded auto-sell liquidation
# ---------------------------------------------------------------------------
# Consecutive-tick breach counter per loan id (anti flash-crash liquidation).
_breach_streak: dict[int, int] = {}


def recover_stuck_loans() -> int:
    """On boot, return transient-state loans (a crash mid-repay/mid-liquidation)
    back to active so they get re-evaluated cleanly."""
    with db_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE rlp_loans SET status='active' WHERE status IN ('liquidating','repaying')")
        return cur.rowcount


def _liquidate_worker(loan: dict, reason: str, live_mcap: float | None) -> dict:
    """Runs in a thread. The loan is already claimed (status='liquidating').
    Auto-sell the exact collateral amount → ETH, then finalize. Borrower forfeits
    the collateral regardless; the sell just converts it to ETH for the treasury."""
    lid = loan["id"]
    token = loan["collateral_token"]
    raw = int(float(loan["collateral_raw"]))
    sold, tx, recovered = False, "", 0.0
    try:
        if AUTO_SELL:
            sold, tx, recovered = swap.sell_amount_for_eth(TREASURY_PK, token, raw, LIQ_SLIPPAGE_PCT)
            if sold:
                finalize_loan(lid, "liquidated", reason=reason, liquidation_tx=tx, recovered_eth=recovered)
            else:
                # No route / dead liquidity (V2/V3/V4 all attempted via detection).
                # Keep the token in the treasury and flag it for manual recovery.
                finalize_loan(lid, "liquidated", reason=f"{reason}:sell_failed:{str(tx)[:60]}")
        else:
            finalize_loan(lid, "liquidated", reason=reason)
    except Exception as e:
        logger.error("liquidate worker #%s: %s", lid, e)
        try:
            finalize_loan(lid, "liquidated", reason=f"{reason}:error:{str(e)[:60]}")
        except Exception:
            pass
    return {"loan": loan, "reason": reason, "sold": sold, "tx": tx,
            "recovered": recovered, "live_mcap": live_mcap}


async def _announce_liquidation(app, res: dict) -> None:
    ln, reason = res["loan"], res["reason"]
    base = reason.split(":")[0]
    pretty = ("market cap fell past the liquidation level" if base == "mcap_drop"
              else "the loan term expired")
    if res["sold"]:
        rec = f" Recovered <b>{res['recovered']:.4f} ETH</b>."
        sold_log = f"sold→{res['recovered']:.4f} ETH ({str(res['tx'])[:12]}…)"
    else:
        rec = ""
        sold_log = "SELL FAILED — collateral held for manual recovery"
    logger.info("Liquidated loan #%s (%s) %s", ln["id"], reason, sold_log)
    await _log(app, f"🔴 Loan #{ln['id']} LIQUIDATED — {base} · {ln['collateral_symbol']} · "
                    f"principal {ln['principal_eth']:.4f} ETH · {sold_log}")
    try:
        await app.bot.send_message(ln["user_id"],
            f"🔴 <b>Loan #{ln['id']} liquidated</b>\n\n"
            f"Your <b>{ln['collateral_symbol']}</b> collateral was forfeited because {pretty}.",
            parse_mode="HTML")
    except Exception:
        pass


async def _warn_user(app, ln: dict, mcap: float | None) -> None:
    try:
        await app.bot.send_message(ln["user_id"],
            f"⚠️ <b>Loan #{ln['id']} at risk</b>\n\n"
            f"<b>{ln['collateral_symbol']}</b> market cap is {fmt_mcap(mcap)}, nearing the "
            f"liquidation level {fmt_mcap(ln['liq_mcap'])}.\n"
            f"Repay <b>{ln['payoff_eth']:.4f} ETH</b> to keep your collateral.",
            parse_mode="HTML")
    except Exception:
        pass


async def _monitor_tick(app, loop, executor) -> None:
    loans = await asyncio.to_thread(get_all_active_loans)
    if not loans:
        return
    now = dt.datetime.utcnow()
    # Price the entire book (active collateral ∪ whitelist) in one batched call set.
    tokens = {ln["collateral_token"].lower() for ln in loans} | set(COLLATERAL_WHITELIST)
    prices = await asyncio.to_thread(_dex_price_mcap_many, list(tokens))

    liq_futures, warn_coros = [], []
    for ln in loans:
        try:
            info = prices.get(ln["collateral_token"].lower()) or {}
            mcap = info.get("mcap")
            overdue = ln["deadline"] is not None and now > ln["deadline"]
            breached = bool(mcap and ln["liq_mcap"] and mcap <= float(ln["liq_mcap"]))

            reason = None
            if overdue:
                reason = "term_expired"          # deadline never manipulatable → fire now
            elif breached:
                # Require the mcap breach to PERSIST across ticks before firing.
                # A flash-crash / single-block manipulation won't survive N ticks.
                streak = _breach_streak.get(ln["id"], 0) + 1
                _breach_streak[ln["id"]] = streak
                if streak >= LIQ_CONFIRM_TICKS:
                    reason = "mcap_drop"
            else:
                _breach_streak.pop(ln["id"], None)  # price recovered — reset the streak

            if reason:
                claimed = await asyncio.to_thread(claim_loan, ln["id"], "liquidating")
                if claimed:  # atomic — we own it now, dispatch the sell off-thread
                    _breach_streak.pop(ln["id"], None)
                    liq_futures.append(loop.run_in_executor(
                        executor, _liquidate_worker, claimed, reason, mcap))
                continue
            # Early-warning DM (once) as mcap approaches the liquidation level.
            if (not ln.get("warned") and mcap and ln["open_mcap"]
                    and mcap <= float(ln["open_mcap"]) * (1 - WARN_DROP_PCT / 100.0)):
                await asyncio.to_thread(mark_loan_warned, ln["id"])
                warn_coros.append(_warn_user(app, ln, mcap))
        except Exception as e:
            logger.warning("monitor eval loan #%s: %s", ln.get("id"), e)

    for fut in liq_futures:
        try:
            await _announce_liquidation(app, await fut)
        except Exception as e:
            logger.warning("liquidation dispatch: %s", e)
    if warn_coros:
        await asyncio.gather(*warn_coros, return_exceptions=True)


async def liquidation_monitor(app) -> None:
    loop = asyncio.get_running_loop()
    executor = ThreadPoolExecutor(max_workers=LIQ_WORKERS, thread_name_prefix="liq")
    logger.info("Risk monitor started (tick=%ss, auto_sell=%s, liq_workers=%s)",
                MONITOR_TICK_SEC, AUTO_SELL, LIQ_WORKERS)
    try:
        while True:
            try:
                await asyncio.sleep(MONITOR_TICK_SEC)
            except asyncio.CancelledError:
                break
            try:
                await _monitor_tick(app, loop, executor)
            except Exception as e:
                logger.warning("monitor tick: %s", e)
    finally:
        executor.shutdown(wait=False)


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------
async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled error: %s", context.error)


def main() -> None:
    validate_config()
    init_pool()
    init_db()
    try:
        treasury = EthAccount.from_key(TREASURY_PK).address
        logger.info("Treasury wallet: %s (ETH bal %.4f)", treasury, get_eth_balance(treasury))
    except Exception as e:
        logger.critical("Bad RLP_TREASURY_PRIVATE_KEY: %s", e); raise SystemExit(1)
    logger.info("RH RPC connected=%s chainId=%s", w3.is_connected(), CHAIN_ID)

    # Wire the swap engine (auto-sell collateral on liquidation) to our providers.
    swap.configure(w3, w3_fallback, CHAIN_ID, EXPLORER_TX)
    recovered = recover_stuck_loans()
    if recovered:
        logger.info("Reset %d transient-state loan(s) back to active on boot", recovered)

    async def _post_init(app):
        app.bot_data["liq_task"] = asyncio.create_task(liquidation_monitor(app))
        try:
            from telegram import BotCommand
            await app.bot.set_my_commands([
                BotCommand("start", "Open your wallet and the menu"),
                BotCommand("howitworks", "How the protocol works"),
                BotCommand("help", "How the protocol works"),
            ])
        except Exception as e:
            logger.warning("set_my_commands: %s", e)

    async def _post_shutdown(app):
        t = app.bot_data.get("liq_task")
        if t and not t.done():
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass

    # concurrent_updates(False): process one update at a time so borrow/repay
    # handlers can never interleave (defeats TOCTOU double-borrow races).
    app = (Application.builder().token(TELEGRAM_TOKEN)
           .concurrent_updates(False)
           .post_init(_post_init).post_shutdown(_post_shutdown).build())
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("howitworks", howitworks))
    app.add_handler(CommandHandler("help", howitworks))
    app.add_handler(CallbackQueryHandler(button_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
    logger.info("RLP started")
    try:
        app.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        if _pool:
            _pool.closeall()


if __name__ == "__main__":
    main()
