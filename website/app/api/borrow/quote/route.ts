import { NextResponse } from "next/server";
import {
  ensureSchema, db, whitelist, tokenDecimals, tokenBalance, computeTerms,
  treasuryHasEth, treasuryAddress, getAddress,
} from "@/lib/server";

export const dynamic = "force-dynamic";

const OPEN = ["active", "liquidating", "repaying"];

export async function POST(req: Request) {
  try {
    const { address, token, loan } = await req.json();
    if (!address || !token) return NextResponse.json({ error: "missing fields" }, { status: 400 });
    if (!whitelist().includes(String(token).toLowerCase()))
      return NextResponse.json({ error: "token not whitelisted" }, { status: 400 });

    await ensureSchema();
    const open = await db().query(
      "SELECT 1 FROM rlp_loans WHERE LOWER(borrower_address)=LOWER($1) AND LOWER(collateral_token)=LOWER($2) AND status = ANY($3) LIMIT 1",
      [address, token, OPEN]
    );
    if (open.rowCount)
      return NextResponse.json({ error: "You already have an open loan on this token. Repay it first." }, { status: 409 });

    const decimals = await tokenDecimals(token);
    const balance = await tokenBalance(address, token);
    if (balance <= 0n) return NextResponse.json({ error: "You don't hold this token." }, { status: 400 });

    const terms = await computeTerms(token, balance, decimals, loan == null ? null : Number(loan));
    if (!terms) return NextResponse.json({ error: "Amount too small, or price unavailable." }, { status: 400 });

    if (!(await treasuryHasEth(terms.loan)))
      return NextResponse.json({ error: "Protocol liquidity too low right now. Try a smaller amount or later." }, { status: 503 });

    return NextResponse.json({
      ok: true,
      treasury: getAddress(treasuryAddress()),
      token: getAddress(token),
      balanceRaw: balance.toString(),
      balanceAmount: Number(balance) / 10 ** decimals,
      ...terms,
    });
  } catch (e: any) {
    return NextResponse.json({ error: String(e?.message || e) }, { status: 500 });
  }
}
