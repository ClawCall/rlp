import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

// Same-origin JSON-RPC proxy. The browser talks to /api/rpc; we forward to the
// paid QuickNode endpoint server-side so the API key never reaches the client.
const UPSTREAM = process.env.ROBINHOOD_RPC || "https://rpc.mainnet.chain.robinhood.com";

// Only read-only methods the dApp actually needs. Everything else (incl. any
// write / admin method) is rejected — the proxy can't be abused as a general
// RPC or to submit transactions.
const ALLOWED = new Set([
  "eth_chainId", "eth_blockNumber", "eth_call", "eth_getBalance", "eth_getCode",
  "eth_getTransactionReceipt", "eth_getTransactionByHash", "eth_getTransactionCount",
  "eth_getBlockByNumber", "eth_getBlockByHash", "eth_gasPrice", "eth_estimateGas",
  "eth_getLogs", "eth_maxPriorityFeePerGas", "eth_feeHistory", "eth_getStorageAt",
  "net_version", "web3_clientVersion",
]);

const MAX_BODY = 64 * 1024; // 64 KB
const MAX_BATCH = 20;

// Best-effort per-instance rate limit (~8 req/s). QuickNode also caps upstream.
let bucket = 8;
let last = 0;
function allowRate(nowMs: number): boolean {
  const refill = ((nowMs - last) / 1000) * 8;
  bucket = Math.min(8, bucket + (last ? refill : 0));
  last = nowMs;
  if (bucket < 1) return false;
  bucket -= 1;
  return true;
}

function methodsOf(body: any): string[] {
  const arr = Array.isArray(body) ? body : [body];
  return arr.map((r) => (r && typeof r.method === "string" ? r.method : ""));
}

export async function POST(req: Request) {
  try {
    const raw = await req.text();
    if (raw.length > MAX_BODY)
      return NextResponse.json({ error: "request too large" }, { status: 413 });

    let body: any;
    try { body = JSON.parse(raw); } catch { return NextResponse.json({ error: "invalid json" }, { status: 400 }); }
    if (Array.isArray(body) && body.length > MAX_BATCH)
      return NextResponse.json({ error: "batch too large" }, { status: 413 });

    const methods = methodsOf(body);
    const bad = methods.find((m) => !ALLOWED.has(m));
    if (bad !== undefined)
      return NextResponse.json({ error: `method not allowed: ${bad || "(missing)"}` }, { status: 403 });

    if (!allowRate(Date.now()))
      return NextResponse.json({ error: "rate limited" }, { status: 429 });

    const r = await fetch(UPSTREAM, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: raw,
    });
    const text = await r.text();
    return new Response(text, {
      status: r.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch (e: any) {
    return NextResponse.json({ error: String(e?.message || e) }, { status: 502 });
  }
}
