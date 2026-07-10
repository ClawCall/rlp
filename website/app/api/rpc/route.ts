import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

// Same-origin JSON-RPC proxy. The browser talks to /api/rpc; we forward to the
// paid QuickNode endpoint server-side so the API key never reaches the client.
const UPSTREAM = process.env.ROBINHOOD_RPC || "https://rpc.mainnet.chain.robinhood.com";

export async function POST(req: Request) {
  try {
    const body = await req.text();
    const r = await fetch(UPSTREAM, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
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
