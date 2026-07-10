import { Pool } from "pg";
import {
  createPublicClient,
  createWalletClient,
  http,
  getAddress,
  parseEther,
  formatEther,
  decodeEventLog,
  verifyMessage as viemVerifyMessage,
  type Hex,
} from "viem";
import { privateKeyToAccount } from "viem/accounts";
import { robinhood, RPC_URL, ERC20_ABI } from "./chain";

// ── Protocol parameters (mirror the bot; env-overridable) ──
export const LOAN_MAX_ETH = num("LOAN_MAX_ETH", 0.1);
export const COLLATERAL_BUFFER_PCT = num("COLLATERAL_BUFFER_PCT", 40);
export const REPAY_FEE_PCT = num("REPAY_FEE_PCT", 5);
export const LOAN_TERM_DAYS = num("LOAN_TERM_DAYS", 30);
export const LIQUIDATION_DROP_PCT = num("LIQUIDATION_DROP_PCT", 35);
const GAS_RESERVE = 0.0004; // treasury gas headroom for the ETH payout

function num(k: string, d: number) {
  const v = Number(process.env[k]);
  return Number.isFinite(v) && v > 0 ? v : d;
}

export function whitelist(): string[] {
  return (process.env.COLLATERAL_WHITELIST || "")
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);
}

// ── viem clients ──
// Server-only RPC (holds the QuickNode key). Never exposed to the browser.
export const SERVER_RPC = process.env.ROBINHOOD_RPC || RPC_URL;
export const publicClient = createPublicClient({ chain: robinhood, transport: http(SERVER_RPC) });

export function treasuryAccount() {
  const pk = (process.env.RLP_TREASURY_PRIVATE_KEY || "").trim();
  if (!pk) throw new Error("RLP_TREASURY_PRIVATE_KEY not set");
  return privateKeyToAccount((pk.startsWith("0x") ? pk : "0x" + pk) as Hex);
}
export function treasuryWallet() {
  return createWalletClient({ account: treasuryAccount(), chain: robinhood, transport: http(SERVER_RPC) });
}
export function treasuryAddress() {
  return treasuryAccount().address;
}

// ── DB ──
let pool: Pool | null = null;
export function db(): Pool {
  if (!pool) {
    pool = new Pool({
      connectionString: process.env.DATABASE_URL,
      ssl: process.env.DATABASE_URL?.includes("localhost") ? undefined : { rejectUnauthorized: false },
      max: 3,
      idleTimeoutMillis: 10_000,
      connectionTimeoutMillis: 6_000,
    });
  }
  return pool;
}

let schemaReady = false;
export async function ensureSchema() {
  if (schemaReady) return;
  const p = db();
  await p.query(`CREATE TABLE IF NOT EXISTS rlp_web_users (
    address TEXT PRIMARY KEY, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)`);
  // Web loans live in the same table the bot's monitor liquidates.
  await p.query(`ALTER TABLE rlp_loans ADD COLUMN IF NOT EXISTS borrower_address TEXT`);
  await p.query(`ALTER TABLE rlp_loans ADD COLUMN IF NOT EXISTS source TEXT DEFAULT 'tg'`);
  await p.query(`ALTER TABLE rlp_loans ALTER COLUMN user_id DROP NOT NULL`).catch(() => {});
  // Plain UNIQUE indexes (Postgres already treats multiple NULLs as distinct).
  // ON CONFLICT (col) needs a NON-partial arbiter index, so replace any old
  // partial ones from earlier deploys.
  await p.query(`DROP INDEX IF EXISTS idx_rlp_loans_colltx`).catch(() => {});
  await p.query(`DROP INDEX IF EXISTS idx_rlp_loans_closetx`).catch(() => {});
  await p.query(`CREATE UNIQUE INDEX IF NOT EXISTS uq_rlp_loans_colltx ON rlp_loans(collateral_tx)`);
  await p.query(`CREATE UNIQUE INDEX IF NOT EXISTS uq_rlp_loans_closetx ON rlp_loans(close_tx)`);
  schemaReady = true;
}

// ── Pricing (DexScreener) ──
const WETH_MAINNET = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2";

export async function ethUsd(): Promise<number | null> {
  try {
    const r = await fetch(`https://api.dexscreener.com/latest/dex/tokens/${WETH_MAINNET}`, { cache: "no-store" });
    const pairs = ((await r.json()).pairs || []).filter((p: any) => p.chainId === "ethereum");
    let best = 0, price = 0;
    for (const p of pairs) {
      const liq = Number(p.liquidity?.usd || 0);
      const pr = Number(p.priceUsd || 0);
      if (pr > 0 && liq > best) { best = liq; price = pr; }
    }
    return best > 0 ? price : null;
  } catch {
    return null;
  }
}

export async function tokenInfo(token: string): Promise<{ price: number | null; mcap: number | null; symbol: string | null } | null> {
  try {
    const r = await fetch(`https://api.dexscreener.com/latest/dex/tokens/${token}`, { cache: "no-store" });
    const pairs = ((await r.json()).pairs || []).filter((p: any) => p.chainId === "robinhood");
    if (!pairs.length) return null;
    pairs.sort((a: any, b: any) => Number(b.liquidity?.usd || 0) - Number(a.liquidity?.usd || 0));
    const p = pairs[0];
    return {
      price: Number(p.priceUsd || 0) || null,
      mcap: Number(p.marketCap || p.fdv || 0) || null,
      symbol: p.baseToken?.symbol || null,
    };
  } catch {
    return null;
  }
}

// ── Terms (mirror compute_borrow_terms) ──
export type Terms = {
  loan: number;
  maxLoan: number;
  ratio: number;
  collateralRaw: string;
  collateralAmount: number;
  collateralValueEth: number;
  payoff: number;
  openMcap: number | null;
  liqMcap: number;
  price: number;
  decimals: number;
  symbol: string;
};

export async function computeTerms(token: string, balanceRaw: bigint, decimals: number, desiredLoan: number | null) {
  const [info, eu] = await Promise.all([tokenInfo(token), ethUsd()]);
  if (!info?.price || !eu || balanceRaw <= 0n) return null;
  const ratio = 1 + COLLATERAL_BUFFER_PCT / 100;
  const amount = Number(balanceRaw) / 10 ** decimals;
  const valueFullEth = (amount * info.price) / eu;
  const maxLoan = Math.min(valueFullEth / ratio, LOAN_MAX_ETH);
  if (maxLoan <= 0) return null;
  const loan = desiredLoan == null ? maxLoan : Math.min(Math.max(0, desiredLoan), maxLoan);
  if (loan <= 0) return null;
  const collateralValueEth = loan * ratio;
  const priceEth = info.price / eu;
  const collTokens = collateralValueEth / priceEth;
  let collRaw = BigInt(Math.round(collTokens * 10 ** decimals));
  if (collRaw > balanceRaw) collRaw = balanceRaw;
  if (collRaw <= 0n) return null;
  const terms: Terms = {
    loan,
    maxLoan,
    ratio,
    collateralRaw: collRaw.toString(),
    collateralAmount: Number(collRaw) / 10 ** decimals,
    collateralValueEth,
    payoff: loan * (1 + REPAY_FEE_PCT / 100),
    openMcap: info.mcap,
    liqMcap: (info.mcap || 0) * (1 - LIQUIDATION_DROP_PCT / 100),
    price: info.price,
    decimals,
    symbol: info.symbol || token.slice(0, 6),
  };
  return terms;
}

export async function tokenDecimals(token: string): Promise<number> {
  try {
    return Number(await publicClient.readContract({
      address: getAddress(token), abi: ERC20_ABI, functionName: "decimals",
    }));
  } catch {
    return 18;
  }
}
export async function tokenBalance(owner: string, token: string): Promise<bigint> {
  try {
    return (await publicClient.readContract({
      address: getAddress(token), abi: ERC20_ABI, functionName: "balanceOf", args: [getAddress(owner)],
    })) as bigint;
  } catch {
    return 0n;
  }
}

// ── On-chain verification ──
export async function verifyErc20Transfer(hash: Hex, token: string, from: string, to: string): Promise<bigint> {
  const receipt = await publicClient.waitForTransactionReceipt({ hash, timeout: 90_000 });
  if (receipt.status !== "success") throw new Error("collateral tx reverted");
  let total = 0n;
  for (const log of receipt.logs) {
    if (getAddress(log.address) !== getAddress(token)) continue;
    try {
      const d = decodeEventLog({ abi: ERC20_ABI, data: log.data, topics: log.topics });
      if (d.eventName === "Transfer") {
        const a = d.args as { from: string; to: string; value: bigint };
        if (getAddress(a.from) === getAddress(from) && getAddress(a.to) === getAddress(to)) total += a.value;
      }
    } catch {}
  }
  if (total <= 0n) throw new Error("no matching collateral transfer found");
  return total;
}

export async function verifyNativeTransfer(hash: Hex, from: string, to: string, minWei: bigint) {
  const [tx, receipt] = await Promise.all([
    publicClient.getTransaction({ hash }),
    publicClient.waitForTransactionReceipt({ hash, timeout: 90_000 }),
  ]);
  if (receipt.status !== "success") throw new Error("repay tx reverted");
  if (getAddress(tx.from) !== getAddress(from)) throw new Error("repay not from borrower");
  if (!tx.to || getAddress(tx.to) !== getAddress(to)) throw new Error("repay not sent to treasury");
  if (tx.value < minWei) throw new Error("repay amount too low");
  return tx.value;
}

export async function verifySignature(address: string, message: string, signature: string) {
  return viemVerifyMessage({ address: getAddress(address) as `0x${string}`, message, signature: signature as Hex });
}

// ── Treasury payouts ──
export async function treasuryHasEth(loanEth: number): Promise<boolean> {
  const bal = await publicClient.getBalance({ address: treasuryAddress() });
  return bal >= parseEther(String(loanEth + GAS_RESERVE));
}
export async function sendEthFromTreasury(to: string, amountEth: number): Promise<Hex> {
  const wallet = treasuryWallet();
  const hash = await wallet.sendTransaction({ to: getAddress(to), value: parseEther(String(amountEth)) });
  const r = await publicClient.waitForTransactionReceipt({ hash, timeout: 90_000 });
  if (r.status !== "success") throw new Error("ETH payout reverted");
  return hash;
}
export async function returnCollateral(to: string, token: string, rawAmount: string): Promise<Hex> {
  const wallet = treasuryWallet();
  const hash = await wallet.writeContract({
    address: getAddress(token), abi: ERC20_ABI, functionName: "transfer",
    args: [getAddress(to), BigInt(rawAmount)],
  });
  const r = await publicClient.waitForTransactionReceipt({ hash, timeout: 90_000 });
  if (r.status !== "success") throw new Error("collateral return reverted");
  return hash;
}

export { formatEther, parseEther, getAddress };
