"""
RLP swap engine — sell collateral for ETH on Robinhood Chain, ported from
Strix (Uniswap V2 + V3 + V4). Used to auto-recover ETH on liquidation.

Routes by the deepest DexScreener pair's version:
  • V4 pool  → Universal Router (Permit2 + V4_SWAP + UNWRAP_WETH), PoolKey
               resolved on-chain from the PoolManager Initialize log.
  • V3 pool  → SwapRouter02.exactInputSingle → unwrapWETH9 (multicall).
  • else     → V2 Router02 fee-on-transfer-safe swapExactTokensForETH…

sell_amount_for_eth() sells an EXACT raw amount (a single loan's collateral),
never the treasury's whole balance — several loans may share a token — and
returns the treasury's measured ETH balance delta as the recovered amount.
"""
from __future__ import annotations
import time, logging
from web3 import Web3
from eth_abi import encode as abi_encode, decode as abi_decode

logger = logging.getLogger("rlp.swap")

# ── Robinhood Chain Uniswap addresses (verified on-chain, same as Strix) ──
V2_ROUTER   = Web3.to_checksum_address("0x89e5DB8B5aA49aA85AC63f691524311AEB649eba")
WETH        = Web3.to_checksum_address("0x0Bd7D308f8E1639FAb988df18A8011f41EAcAD73")
V3_ROUTER   = Web3.to_checksum_address("0xCaf681a66D020601342297493863E78C959E5cb2")  # SwapRouter02
V3_QUOTER   = Web3.to_checksum_address("0x33e885eD0Ec9bF04EcfB19341582aADCb4c8A9E7")  # QuoterV2
UNIVERSAL_ROUTER = Web3.to_checksum_address("0x8876789976decbfcbbbe364623c63652db8c0904")
V4_POOL_MANAGER  = Web3.to_checksum_address("0x8366a39cc670b4001a1121b8f6a443a643e40951")
PERMIT2          = Web3.to_checksum_address("0x000000000022D473030F116dDEE9F6B43aC78BA3")
_ADDRESS_THIS = "0x0000000000000000000000000000000000000002"
_FEE_TIERS  = (500, 3000, 10000, 100)
RECEIPT_TIMEOUT = 90
APPROVE_TIMEOUT = 120

# ── V4 encoding constants (Universal Router + v4-periphery) ──
V4_ETH_SENTINEL = "0x0000000000000000000000000000000000000000"
UR_ADDR_SENDER  = Web3.to_checksum_address("0x0000000000000000000000000000000000000001")
UR_ADDR_THIS    = Web3.to_checksum_address("0x0000000000000000000000000000000000000002")
UR_CMD_V4_SWAP      = 0x10
UR_CMD_WRAP_ETH     = 0x0b
UR_CMD_UNWRAP_WETH  = 0x0c
V4_ACTION_SWAP_EXACT_IN_SINGLE = 0x06
V4_ACTION_SETTLE               = 0x0b
V4_ACTION_SETTLE_ALL           = 0x0c
V4_ACTION_TAKE                 = 0x0e
V4_ACTION_TAKE_ALL             = 0x0f
_V4_INITIALIZE_SIG = "Initialize(bytes32,address,address,uint24,int24,address,uint160,int24)"
V4_INITIALIZE_TOPIC = "0x" + Web3.keccak(text=_V4_INITIALIZE_SIG).hex()
V4_DEPLOY_BLOCK   = 0        # Robinhood Chain is young — scan from genesis if needed
V4_SECONDS_PER_BLOCK = 2     # Arbitrum-style L2
V4_LOG_CHUNK      = 9_500

ERC20_ABI = [
    {"inputs": [{"name": "a", "type": "address"}], "name": "balanceOf",
     "outputs": [{"name": "", "type": "uint256"}], "stateMutability": "view", "type": "function"},
    {"inputs": [], "name": "decimals", "outputs": [{"name": "", "type": "uint8"}],
     "stateMutability": "view", "type": "function"},
    {"inputs": [{"name": "o", "type": "address"}, {"name": "s", "type": "address"}],
     "name": "allowance", "outputs": [{"name": "", "type": "uint256"}],
     "stateMutability": "view", "type": "function"},
    {"inputs": [{"name": "s", "type": "address"}, {"name": "amt", "type": "uint256"}],
     "name": "approve", "outputs": [{"name": "", "type": "bool"}],
     "stateMutability": "nonpayable", "type": "function"},
]
V2_ROUTER_ABI = [
    {"inputs": [{"name": "amountIn", "type": "uint256"}, {"name": "amountOutMin", "type": "uint256"},
                {"name": "path", "type": "address[]"}, {"name": "to", "type": "address"},
                {"name": "deadline", "type": "uint256"}],
     "name": "swapExactTokensForETHSupportingFeeOnTransferTokens", "outputs": [],
     "stateMutability": "nonpayable", "type": "function"},
    {"inputs": [{"name": "amountOutMin", "type": "uint256"}, {"name": "path", "type": "address[]"},
                {"name": "to", "type": "address"}, {"name": "deadline", "type": "uint256"}],
     "name": "swapExactETHForTokensSupportingFeeOnTransferTokens", "outputs": [],
     "stateMutability": "payable", "type": "function"},
    {"inputs": [{"name": "amountIn", "type": "uint256"}, {"name": "path", "type": "address[]"}],
     "name": "getAmountsOut", "outputs": [{"name": "amounts", "type": "uint256[]"}],
     "stateMutability": "view", "type": "function"},
]
V3_ROUTER_ABI = [
    {"name": "exactInputSingle", "type": "function", "stateMutability": "payable",
     "inputs": [{"name": "p", "type": "tuple", "components": [
         {"name": "tokenIn", "type": "address"}, {"name": "tokenOut", "type": "address"},
         {"name": "fee", "type": "uint24"}, {"name": "recipient", "type": "address"},
         {"name": "amountIn", "type": "uint256"}, {"name": "amountOutMinimum", "type": "uint256"},
         {"name": "sqrtPriceLimitX96", "type": "uint160"}]}],
     "outputs": [{"name": "amountOut", "type": "uint256"}]},
    {"name": "unwrapWETH9", "type": "function", "stateMutability": "payable",
     "inputs": [{"name": "amountMinimum", "type": "uint256"}, {"name": "recipient", "type": "address"}],
     "outputs": []},
    {"name": "multicall", "type": "function", "stateMutability": "payable",
     "inputs": [{"name": "data", "type": "bytes[]"}], "outputs": [{"name": "results", "type": "bytes[]"}]},
]
V3_QUOTER_ABI = [{
    "name": "quoteExactInputSingle", "type": "function", "stateMutability": "nonpayable",
    "inputs": [{"name": "p", "type": "tuple", "components": [
        {"name": "tokenIn", "type": "address"}, {"name": "tokenOut", "type": "address"},
        {"name": "amountIn", "type": "uint256"}, {"name": "fee", "type": "uint24"},
        {"name": "sqrtPriceLimitX96", "type": "uint160"}]}],
    "outputs": [{"name": "amountOut", "type": "uint256"}, {"name": "s", "type": "uint160"},
                {"name": "t", "type": "uint32"}, {"name": "g", "type": "uint256"}]}]
V3_POOL_ABI = [{"name": "fee", "type": "function", "stateMutability": "view",
                "inputs": [], "outputs": [{"name": "", "type": "uint24"}]}]
UNIVERSAL_ROUTER_ABI = [{
    "name": "execute", "type": "function", "stateMutability": "payable",
    "inputs": [{"name": "commands", "type": "bytes"}, {"name": "inputs", "type": "bytes[]"},
               {"name": "deadline", "type": "uint256"}], "outputs": []}]
PERMIT2_ABI = [
    {"name": "allowance", "type": "function", "stateMutability": "view",
     "inputs": [{"name": "owner", "type": "address"}, {"name": "token", "type": "address"},
                {"name": "spender", "type": "address"}],
     "outputs": [{"name": "amount", "type": "uint160"}, {"name": "expiration", "type": "uint48"},
                 {"name": "nonce", "type": "uint48"}]},
    {"name": "approve", "type": "function", "stateMutability": "nonpayable",
     "inputs": [{"name": "token", "type": "address"}, {"name": "spender", "type": "address"},
                {"name": "amount", "type": "uint160"}, {"name": "expiration", "type": "uint48"}],
     "outputs": []},
]

_W3 = None
_W3_FB = None
_CHAIN_ID = 4663
_EXPLORER = ""


def configure(w3, w3_fallback, chain_id, explorer_tx):
    global _W3, _W3_FB, _CHAIN_ID, _EXPLORER
    _W3, _W3_FB, _CHAIN_ID, _EXPLORER = w3, w3_fallback, chain_id, explorer_tx


def _tx0x(h) -> str:
    try:
        s = h.hex()
    except AttributeError:
        s = str(h)
    return s if s.startswith("0x") else "0x" + s


def _gas_price() -> int:
    return int(_W3.eth.gas_price) + int(Web3.to_wei(0.01, "gwei"))


def _broadcast(raw: bytes) -> bytes:
    try:
        return _W3.eth.send_raw_transaction(raw)
    except Exception:
        if _W3_FB is not None:
            return _W3_FB.eth.send_raw_transaction(raw)
        raise


def _eth_bal(addr) -> float:
    return float(Web3.from_wei(_W3.eth.get_balance(Web3.to_checksum_address(addr)), "ether"))


# ── DexScreener version detection ──────────────────────────────────────
import requests

def _best_pair(token: str) -> dict | None:
    try:
        r = requests.get(f"https://api.dexscreener.com/latest/dex/tokens/{token}", timeout=10)
        if r.status_code != 200:
            return None
        pairs = [p for p in (r.json().get("pairs") or []) if p.get("chainId") == "robinhood"]
        if not pairs:
            return None
        pairs.sort(key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0), reverse=True)
        return pairs[0]
    except Exception:
        return None


def _is_v4(pair: dict | None) -> bool:
    if not pair:
        return False
    dex = (pair.get("dexId") or "").lower()
    if "uniswap_v4" in dex or "uni-v4" in dex or dex == "uniswapv4":
        return True
    return any("v4" in (l or "").lower() for l in (pair.get("labels") or []))


def _is_v3(pair: dict | None) -> bool:
    if not pair:
        return False
    labels = [(l or "").lower() for l in (pair.get("labels") or [])]
    if any("v4" in l for l in labels):
        return False
    dex = (pair.get("dexId") or "").lower()
    return "uniswap_v3" in dex or "uni-v3" in dex or any("v3" in l for l in labels)


def _v3_fee(token: str, pair: dict | None) -> int | None:
    tkn = Web3.to_checksum_address(token)
    pool = (pair or {}).get("pairAddress")
    if pool:
        try:
            return int(_W3.eth.contract(address=Web3.to_checksum_address(pool),
                                        abi=V3_POOL_ABI).functions.fee().call())
        except Exception:
            pass
    q = _W3.eth.contract(address=V3_QUOTER, abi=V3_QUOTER_ABI)
    best_fee, best_out = None, 0
    for fee in _FEE_TIERS:
        try:
            out = q.functions.quoteExactInputSingle(
                (tkn, WETH, Web3.to_wei(0.001, "ether"), int(fee), 0)).call()[0]
            if out and out > best_out:
                best_fee, best_out = int(fee), int(out)
        except Exception:
            continue
    return best_fee


# ── V4 PoolKey resolution (on-chain, no subgraph) ──────────────────────
_V4_POOLKEY_CACHE: dict[str, dict] = {}


def _fetch_v4_pool_key(pool_id: str, pair_created_ms: int | None = None) -> dict | None:
    """Resolve a V4 pool's PoolKey by scanning the PoolManager Initialize log
    for the matching pool id. Returns {currency0,currency1,fee,tick_spacing,hooks}."""
    pid = pool_id.lower()
    if not pid.startswith("0x"):
        pid = "0x" + pid
    if pid in _V4_POOLKEY_CACHE:
        return _V4_POOLKEY_CACHE[pid]
    pid_topic = pid if len(pid) == 66 else ("0x" + pid[2:].rjust(64, "0"))
    latest = _W3.eth.block_number

    windows: list[tuple[int, int]] = []
    if pair_created_ms:
        try:
            seconds_ago = (time.time() * 1000 - pair_created_ms) / 1000
            est = max(V4_DEPLOY_BLOCK, latest - int(seconds_ago / V4_SECONDS_PER_BLOCK))
            windows.append((max(V4_DEPLOY_BLOCK, est - 100_000), min(latest, est + 100_000)))
        except Exception:
            pass
    windows.append((max(V4_DEPLOY_BLOCK, latest - 5_000_000), latest))
    windows.append((V4_DEPLOY_BLOCK, latest))

    for win_start, win_end in windows:
        cur = win_start
        while cur <= win_end:
            end = min(cur + V4_LOG_CHUNK, win_end)
            try:
                logs = _W3.eth.get_logs({"fromBlock": cur, "toBlock": end,
                                         "address": V4_POOL_MANAGER,
                                         "topics": [V4_INITIALIZE_TOPIC, pid_topic]})
            except Exception as e:
                logger.warning("v4 getLogs %s-%s: %s", cur, end, str(e)[:100])
                logs = []
            if logs:
                log = logs[0]
                c0 = "0x" + log["topics"][2].hex()[-40:]
                c1 = "0x" + log["topics"][3].hex()[-40:]
                data = log["data"]
                if not isinstance(data, bytes):
                    data = bytes.fromhex(data[2:] if data.startswith("0x") else data)
                fee, ts, hooks, _sqrt, _tick = abi_decode(
                    ["uint24", "int24", "address", "uint160", "int24"], data)
                pk = {"currency0": Web3.to_checksum_address(c0),
                      "currency1": Web3.to_checksum_address(c1),
                      "fee": int(fee), "tick_spacing": int(ts),
                      "hooks": Web3.to_checksum_address(hooks)}
                _V4_POOLKEY_CACHE[pid] = pk
                return pk
            cur = end + 1
    return None


def _v4_pool_uses_weth(pool_key: dict) -> bool:
    weth_l = WETH.lower()
    return (pool_key["currency0"].lower() == weth_l or pool_key["currency1"].lower() == weth_l)


def _v4_encode_pool_key(pk: dict) -> tuple:
    return (pk["currency0"], pk["currency1"], pk["fee"], pk["tick_spacing"], pk["hooks"])


def _v4_encode_swap_input(pool_key: dict, zero_for_one: bool, amount_in: int,
                          currency_in: str, currency_out: str,
                          take_recipient: str | None = None,
                          payer_is_user: bool = True) -> bytes:
    """SWAP_EXACT_IN_SINGLE + (SETTLE_ALL | SETTLE) + (TAKE | TAKE_ALL). amount_out_min=0."""
    use_take = take_recipient is not None
    actions = bytes([
        V4_ACTION_SWAP_EXACT_IN_SINGLE,
        V4_ACTION_SETTLE_ALL if payer_is_user else V4_ACTION_SETTLE,
        V4_ACTION_TAKE if use_take else V4_ACTION_TAKE_ALL,
    ])
    p0 = abi_encode(
        ["((address,address,uint24,int24,address),bool,uint128,uint128,bytes)"],
        [(_v4_encode_pool_key(pool_key), zero_for_one, int(amount_in), 0, b"")])
    if payer_is_user:
        p1 = abi_encode(["address", "uint256"],
                        [Web3.to_checksum_address(currency_in), int(amount_in)])
    else:
        p1 = abi_encode(["address", "uint256", "bool"],
                        [Web3.to_checksum_address(currency_in), int(amount_in), False])
    if use_take:
        p2 = abi_encode(["address", "address", "uint256"],
                        [Web3.to_checksum_address(currency_out),
                         Web3.to_checksum_address(take_recipient), 0])
    else:
        p2 = abi_encode(["address", "uint256"], [Web3.to_checksum_address(currency_out), 0])
    return abi_encode(["bytes", "bytes[]"], [actions, [p0, p1, p2]])


def _encode_wrap_eth_input(recipient: str, amount: int) -> bytes:
    return abi_encode(["address", "uint256"], [Web3.to_checksum_address(recipient), int(amount)])


def _encode_unwrap_weth_input(recipient: str, amount_min: int) -> bytes:
    return abi_encode(["address", "uint256"], [Web3.to_checksum_address(recipient), int(amount_min)])


def _v4_ensure_permit2_approved(acc, token_addr: str, amount_min: int, pk_hex: str) -> None:
    """Ensure ERC20→Permit2 and Permit2→UniversalRouter allowances exist."""
    token_addr = Web3.to_checksum_address(token_addr)
    erc20 = _W3.eth.contract(address=token_addr, abi=ERC20_ABI)
    if erc20.functions.allowance(acc.address, PERMIT2).call() < amount_min:
        fn = erc20.functions.approve(PERMIT2, 2 ** 256 - 1)
        try:
            gas = max(60_000, int(fn.estimate_gas({"from": acc.address}) * 3 // 2))
        except Exception:
            gas = 100_000
        tx = fn.build_transaction({"from": acc.address, "gas": gas, "gasPrice": _gas_price(),
                                   "nonce": _W3.eth.get_transaction_count(acc.address),
                                   "chainId": _CHAIN_ID})
        h = _broadcast(_W3.eth.account.sign_transaction(tx, pk_hex).raw_transaction)
        _W3.eth.wait_for_transaction_receipt(h, timeout=APPROVE_TIMEOUT)

    permit2 = _W3.eth.contract(address=PERMIT2, abi=PERMIT2_ABI)
    cur_amt, expiration, _n = permit2.functions.allowance(acc.address, token_addr, UNIVERSAL_ROUTER).call()
    now = int(_W3.eth.get_block("latest").timestamp)
    if cur_amt < amount_min or expiration < now + 60:
        new_exp = now + 30 * 24 * 3600
        fn = permit2.functions.approve(token_addr, UNIVERSAL_ROUTER, 2 ** 160 - 1, new_exp)
        try:
            gas = max(80_000, int(fn.estimate_gas({"from": acc.address}) * 3 // 2))
        except Exception:
            gas = 120_000
        tx = fn.build_transaction({"from": acc.address, "gas": gas, "gasPrice": _gas_price(),
                                   "nonce": _W3.eth.get_transaction_count(acc.address),
                                   "chainId": _CHAIN_ID})
        h = _broadcast(_W3.eth.account.sign_transaction(tx, pk_hex).raw_transaction)
        _W3.eth.wait_for_transaction_receipt(h, timeout=APPROVE_TIMEOUT)


# ── Per-version sell implementations (return (ok, tx_or_err)) ──────────
def _sell_v2(acc, pk_hex, tkn, amt, slippage_pct) -> tuple[bool, str]:
    tc = _W3.eth.contract(address=tkn, abi=ERC20_ABI)
    nonce = _W3.eth.get_transaction_count(acc.address)
    if tc.functions.allowance(acc.address, V2_ROUTER).call() < amt:
        ap = tc.functions.approve(V2_ROUTER, 2 ** 256 - 1).build_transaction(
            {"from": acc.address, "gas": 100_000, "gasPrice": _gas_price(),
             "nonce": nonce, "chainId": _CHAIN_ID})
        sh = _broadcast(_W3.eth.account.sign_transaction(ap, pk_hex).raw_transaction)
        if _W3.eth.wait_for_transaction_receipt(sh, timeout=APPROVE_TIMEOUT).status != 1:
            return False, "approve failed"
        nonce += 1
    r = _W3.eth.contract(address=V2_ROUTER, abi=V2_ROUTER_ABI)
    path = [tkn, WETH]
    try:
        exp = r.functions.getAmountsOut(amt, path).call()[-1]
        bps = max(0, min(10_000, int(slippage_pct * 100)))
        out_min = (int(exp) * (10_000 - bps)) // 10_000
    except Exception:
        out_min = 0
    deadline = int(_W3.eth.get_block("latest").timestamp) + 1000
    fn = r.functions.swapExactTokensForETHSupportingFeeOnTransferTokens(
        amt, out_min, path, acc.address, deadline)
    return _send(fn, acc, pk_hex, nonce, gas_default=800_000)


def _sell_v3(acc, pk_hex, tkn, amt, pair, slippage_pct) -> tuple[bool, str]:
    fee = _v3_fee(tkn, pair)
    if not fee:
        return False, "no v3 fee tier"
    tc = _W3.eth.contract(address=tkn, abi=ERC20_ABI)
    nonce = _W3.eth.get_transaction_count(acc.address)
    if tc.functions.allowance(acc.address, V3_ROUTER).call() < amt:
        ap = tc.functions.approve(V3_ROUTER, 2 ** 256 - 1).build_transaction(
            {"from": acc.address, "gas": 100_000, "gasPrice": _gas_price(),
             "nonce": nonce, "chainId": _CHAIN_ID})
        sh = _broadcast(_W3.eth.account.sign_transaction(ap, pk_hex).raw_transaction)
        if _W3.eth.wait_for_transaction_receipt(sh, timeout=APPROVE_TIMEOUT).status != 1:
            return False, "approve failed"
        nonce += 1
    try:
        exp = _W3.eth.contract(address=V3_QUOTER, abi=V3_QUOTER_ABI).functions.\
            quoteExactInputSingle((tkn, WETH, amt, int(fee), 0)).call()[0]
        bps = max(0, min(10_000, int(slippage_pct * 100)))
        out_min = (int(exp) * (10_000 - bps)) // 10_000
    except Exception:
        out_min = 0
    r = _W3.eth.contract(address=V3_ROUTER, abi=V3_ROUTER_ABI)
    swap = r.functions.exactInputSingle((tkn, WETH, int(fee), _ADDRESS_THIS, amt, out_min, 0))
    unwrap = r.functions.unwrapWETH9(out_min, acc.address)
    calls = [Web3.to_bytes(hexstr=swap._encode_transaction_data()),
             Web3.to_bytes(hexstr=unwrap._encode_transaction_data())]
    fn = r.functions.multicall(calls)
    return _send(fn, acc, pk_hex, nonce, gas_default=800_000)


def _sell_v4(acc, pk_hex, tkn, amt, pair) -> tuple[bool, str]:
    pool_id = (pair or {}).get("pairAddress") or (pair or {}).get("poolId") or ""
    if not pool_id:
        return False, "no v4 pool id"
    pool_key = _fetch_v4_pool_key(pool_id, (pair or {}).get("pairCreatedAt"))
    if not pool_key:
        return False, "v4 poolkey not found"
    _v4_ensure_permit2_approved(acc, tkn, amt, pk_hex)
    uses_weth = _v4_pool_uses_weth(pool_key)
    currency_out = WETH if uses_weth else V4_ETH_SENTINEL
    zero_for_one = (pool_key["currency0"].lower() == tkn.lower())
    take_recipient = UR_ADDR_THIS if uses_weth else None
    v4_input = _v4_encode_swap_input(pool_key, zero_for_one, amt, tkn, currency_out,
                                     take_recipient=take_recipient, payer_is_user=True)
    ur = _W3.eth.contract(address=UNIVERSAL_ROUTER, abi=UNIVERSAL_ROUTER_ABI)
    if uses_weth:
        commands = bytes([UR_CMD_V4_SWAP, UR_CMD_UNWRAP_WETH])
        inputs = [v4_input, _encode_unwrap_weth_input(UR_ADDR_SENDER, 0)]
    else:
        commands = bytes([UR_CMD_V4_SWAP])
        inputs = [v4_input]
    deadline = int(_W3.eth.get_block("latest").timestamp) + 600
    fn = ur.functions.execute(commands, inputs, deadline)
    nonce = _W3.eth.get_transaction_count(acc.address)
    return _send(fn, acc, pk_hex, nonce, gas_default=900_000)


def _send(fn, acc, pk_hex, nonce, gas_default) -> tuple[bool, str]:
    try:
        gas = max(200_000, min(1_500_000, int(fn.estimate_gas({"from": acc.address}) * 3 // 2)))
    except Exception as e:
        gas = gas_default
        logger.warning("sell gas estimate failed (%s) using %s", str(e)[:100], gas)
    txn = fn.build_transaction({"from": acc.address, "gas": gas, "gasPrice": _gas_price(),
                                "nonce": nonce, "chainId": _CHAIN_ID})
    sh = _broadcast(_W3.eth.account.sign_transaction(txn, pk_hex).raw_transaction)
    rc = _W3.eth.wait_for_transaction_receipt(sh, timeout=RECEIPT_TIMEOUT)
    if rc.status != 1:
        return False, f"swap reverted {_tx0x(sh)}"
    return True, _tx0x(sh)


# ── Public dispatcher — sell an EXACT raw amount for native ETH ────────
def sell_amount_for_eth(pk_hex: str, token: str, amount_raw: int,
                        slippage_pct: float = 15.0) -> tuple[bool, str, float]:
    """Returns (ok, tx_or_err, eth_received). Routes V4→V3→V2 by the deepest
    DexScreener pair; `eth_received` is the wallet's measured ETH balance delta."""
    from eth_account import Account
    try:
        acc = Account.from_key(pk_hex)
        tkn = Web3.to_checksum_address(token)
        tc = _W3.eth.contract(address=tkn, abi=ERC20_ABI)
        bal = tc.functions.balanceOf(acc.address).call()
        amt = min(int(amount_raw), int(bal))
        if amt <= 0:
            return False, "no collateral balance", 0.0
        eth_before = _eth_bal(acc.address)
        pair = _best_pair(tkn)
        if _is_v4(pair):
            route, (ok, tx) = "v4", _sell_v4(acc, pk_hex, tkn, amt, pair)
        elif _is_v3(pair):
            route, (ok, tx) = "v3", _sell_v3(acc, pk_hex, tkn, amt, pair, slippage_pct)
        else:
            route, (ok, tx) = "v2", _sell_v2(acc, pk_hex, tkn, amt, slippage_pct)
        if not ok:
            return False, f"{route}:{tx}", 0.0
        received = max(0.0, _eth_bal(acc.address) - eth_before)
        logger.info("sell %s via %s -> %.6f ETH (%s)", token[:10], route, received, tx[:12])
        return True, tx, received
    except Exception as e:
        logger.error("sell_amount_for_eth (%s): %s", token[:10], e)
        return False, str(e)[:160], 0.0


# ── Buy: spend native ETH for `token` ──────────────────────────────────
def _send_value(fn, acc, pk_hex, value_wei, gas_default) -> tuple[bool, str]:
    try:
        gas = max(200_000, min(1_500_000,
                  int(fn.estimate_gas({"from": acc.address, "value": value_wei}) * 3 // 2)))
    except Exception as e:
        gas = gas_default
        logger.warning("buy gas estimate failed (%s) using %s", str(e)[:100], gas)
    txn = fn.build_transaction({"from": acc.address, "value": int(value_wei), "gas": gas,
                                "gasPrice": _gas_price(),
                                "nonce": _W3.eth.get_transaction_count(acc.address),
                                "chainId": _CHAIN_ID})
    sh = _broadcast(_W3.eth.account.sign_transaction(txn, pk_hex).raw_transaction)
    rc = _W3.eth.wait_for_transaction_receipt(sh, timeout=RECEIPT_TIMEOUT)
    if rc.status != 1:
        return False, f"swap reverted {_tx0x(sh)}"
    return True, _tx0x(sh)


def _buy_v2(acc, pk_hex, tkn, eth_wei, slippage) -> tuple[bool, str]:
    r = _W3.eth.contract(address=V2_ROUTER, abi=V2_ROUTER_ABI)
    path = [WETH, tkn]
    try:
        exp = r.functions.getAmountsOut(int(eth_wei), path).call()[-1]
        bps = max(0, min(10_000, int(slippage * 100)))
        out_min = (int(exp) * (10_000 - bps)) // 10_000
    except Exception:
        out_min = 0
    deadline = int(_W3.eth.get_block("latest").timestamp) + 1000
    fn = r.functions.swapExactETHForTokensSupportingFeeOnTransferTokens(out_min, path, acc.address, deadline)
    return _send_value(fn, acc, pk_hex, eth_wei, gas_default=600_000)


def _buy_v3(acc, pk_hex, tkn, eth_wei, pair, slippage) -> tuple[bool, str]:
    fee = _v3_fee_buy(tkn, pair, eth_wei)
    if not fee:
        return False, "no v3 fee tier"
    try:
        exp = _W3.eth.contract(address=V3_QUOTER, abi=V3_QUOTER_ABI).functions.\
            quoteExactInputSingle((WETH, tkn, int(eth_wei), int(fee), 0)).call()[0]
        bps = max(0, min(10_000, int(slippage * 100)))
        out_min = (int(exp) * (10_000 - bps)) // 10_000
    except Exception:
        out_min = 0
    r = _W3.eth.contract(address=V3_ROUTER, abi=V3_ROUTER_ABI)
    # SwapRouter02 wraps msg.value when tokenIn is WETH; recipient is the buyer.
    fn = r.functions.exactInputSingle((WETH, tkn, int(fee), acc.address, int(eth_wei), out_min, 0))
    return _send_value(fn, acc, pk_hex, eth_wei, gas_default=500_000)


def _v3_fee_buy(token: str, pair: dict | None, eth_wei: int) -> int | None:
    tkn = Web3.to_checksum_address(token)
    pool = (pair or {}).get("pairAddress")
    if pool:
        try:
            return int(_W3.eth.contract(address=Web3.to_checksum_address(pool),
                                        abi=V3_POOL_ABI).functions.fee().call())
        except Exception:
            pass
    q = _W3.eth.contract(address=V3_QUOTER, abi=V3_QUOTER_ABI)
    best_fee, best_out = None, 0
    probe = max(1, int(eth_wei) // 100)
    for fee in _FEE_TIERS:
        try:
            out = q.functions.quoteExactInputSingle((WETH, tkn, probe, int(fee), 0)).call()[0]
            if out and out > best_out:
                best_fee, best_out = int(fee), int(out)
        except Exception:
            continue
    return best_fee


def _buy_v4(acc, pk_hex, tkn, eth_wei, pair) -> tuple[bool, str]:
    pool_id = (pair or {}).get("pairAddress") or (pair or {}).get("poolId") or ""
    if not pool_id:
        return False, "no v4 pool id"
    pool_key = _fetch_v4_pool_key(pool_id, (pair or {}).get("pairCreatedAt"))
    if not pool_key:
        return False, "v4 poolkey not found"
    uses_weth = _v4_pool_uses_weth(pool_key)
    currency_in = WETH if uses_weth else V4_ETH_SENTINEL
    zero_for_one = (pool_key["currency0"].lower() == currency_in.lower())
    v4_input = _v4_encode_swap_input(pool_key, zero_for_one, int(eth_wei), currency_in, tkn,
                                     take_recipient=None, payer_is_user=not uses_weth)
    ur = _W3.eth.contract(address=UNIVERSAL_ROUTER, abi=UNIVERSAL_ROUTER_ABI)
    if uses_weth:
        commands = bytes([UR_CMD_WRAP_ETH, UR_CMD_V4_SWAP])
        inputs = [_encode_wrap_eth_input(UR_ADDR_THIS, int(eth_wei)), v4_input]
    else:
        commands = bytes([UR_CMD_V4_SWAP])
        inputs = [v4_input]
    deadline = int(_W3.eth.get_block("latest").timestamp) + 600
    fn = ur.functions.execute(commands, inputs, deadline)
    return _send_value(fn, acc, pk_hex, eth_wei, gas_default=900_000)


def buy_with_eth(pk_hex: str, token: str, eth_amount: float,
                 slippage_pct: float = 15.0) -> tuple[bool, str, int]:
    """Spend `eth_amount` ETH to buy `token`. Routes V4→V3→V2 by the deepest
    DexScreener pair. Returns (ok, tx_or_err, tokens_received_raw)."""
    from eth_account import Account
    try:
        acc = Account.from_key(pk_hex)
        tkn = Web3.to_checksum_address(token)
        eth_wei = Web3.to_wei(eth_amount, "ether")
        if eth_wei <= 0:
            return False, "amount is zero", 0
        if _W3.eth.get_balance(acc.address) <= eth_wei:
            return False, "insufficient ETH (need amount + gas)", 0
        tc = _W3.eth.contract(address=tkn, abi=ERC20_ABI)
        bal_before = int(tc.functions.balanceOf(acc.address).call())
        pair = _best_pair(tkn)
        if _is_v4(pair):
            route, (ok, tx) = "v4", _buy_v4(acc, pk_hex, tkn, eth_wei, pair)
        elif _is_v3(pair):
            route, (ok, tx) = "v3", _buy_v3(acc, pk_hex, tkn, eth_wei, pair, slippage_pct)
        else:
            route, (ok, tx) = "v2", _buy_v2(acc, pk_hex, tkn, eth_wei, slippage_pct)
        if not ok:
            return False, f"{route}:{tx}", 0
        got = max(0, int(tc.functions.balanceOf(acc.address).call()) - bal_before)
        logger.info("buy %s via %s: %.5f ETH -> %d raw (%s)", token[:10], route, eth_amount, got, tx[:12])
        return True, tx, got
    except Exception as e:
        logger.error("buy_with_eth (%s): %s", token[:10], e)
        return False, str(e)[:160], 0
