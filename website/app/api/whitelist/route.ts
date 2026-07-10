import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const EXPLORER_TOKEN = "https://robinhoodchain.blockscout.com/token/";

export type WlToken = {
  address: string;
  name: string;
  symbol: string;
  logo: string | null;
  priceUsd: number | null;
  marketCap: number | null;
  dexUrl: string;
  explorerUrl: string;
};

function whitelist(): string[] {
  return (process.env.COLLATERAL_WHITELIST || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export async function GET() {
  const addrs = whitelist();
  if (addrs.length === 0) {
    return NextResponse.json({ tokens: [] as WlToken[] });
  }

  // Best (deepest-liquidity) Robinhood-chain pair per token, from DexScreener.
  const best: Record<string, any> = {};
  try {
    const r = await fetch(
      "https://api.dexscreener.com/latest/dex/tokens/" + addrs.join(","),
      { next: { revalidate: 0 }, cache: "no-store" }
    );
    if (r.ok) {
      const data = await r.json();
      for (const p of data.pairs || []) {
        if (p.chainId !== "robinhood") continue;
        const a = (p.baseToken?.address || "").toLowerCase();
        if (!addrs.some((x) => x.toLowerCase() === a)) continue;
        const liq = Number(p.liquidity?.usd || 0);
        if (!best[a] || liq > Number(best[a].liquidity?.usd || 0)) best[a] = p;
      }
    }
  } catch {
    // fall through with whatever we have
  }

  const tokens: WlToken[] = addrs.map((address) => {
    const p = best[address.toLowerCase()];
    return {
      address,
      name: p?.baseToken?.name || "Unknown token",
      symbol: p?.baseToken?.symbol || "",
      logo: p?.info?.imageUrl || null,
      priceUsd: p?.priceUsd ? Number(p.priceUsd) : null,
      marketCap: p?.marketCap || p?.fdv ? Number(p.marketCap || p.fdv) : null,
      dexUrl: p?.url || `https://dexscreener.com/robinhood/${address}`,
      explorerUrl: EXPLORER_TOKEN + address,
    };
  });

  return NextResponse.json(
    { tokens },
    { headers: { "Cache-Control": "s-maxage=30, stale-while-revalidate=120" } }
  );
}
