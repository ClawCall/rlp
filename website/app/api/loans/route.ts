import { NextResponse } from "next/server";
import { ensureSchema, db, treasuryAddress, getAddress } from "@/lib/server";

export const dynamic = "force-dynamic";

export async function GET(req: Request) {
  try {
    const address = new URL(req.url).searchParams.get("address");
    if (!address) return NextResponse.json({ error: "missing address" }, { status: 400 });
    await ensureSchema();
    const r = await db().query(
      `SELECT id, collateral_symbol, collateral_token, collateral_raw, collateral_dec,
              principal_eth, payoff_eth, status, open_mcap, liq_mcap, deadline,
              collateral_tx, loan_tx, close_tx, recovered_eth, opened_at
       FROM rlp_loans WHERE LOWER(borrower_address)=LOWER($1)
       ORDER BY id DESC LIMIT 50`,
      [address]
    );
    const loans = r.rows.map((l) => ({
      id: l.id,
      symbol: l.collateral_symbol,
      token: l.collateral_token,
      collateralAmount: Number(l.collateral_raw) / 10 ** l.collateral_dec,
      principal: Number(l.principal_eth),
      payoff: Number(l.payoff_eth),
      status: l.status,
      openMcap: l.open_mcap ? Number(l.open_mcap) : null,
      liqMcap: l.liq_mcap ? Number(l.liq_mcap) : null,
      deadline: l.deadline,
      loanTx: l.loan_tx,
      recoveredEth: l.recovered_eth != null ? Number(l.recovered_eth) : null,
    }));
    return NextResponse.json({ ok: true, treasury: getAddress(treasuryAddress()), loans });
  } catch (e: any) {
    return NextResponse.json({ error: String(e?.message || e) }, { status: 500 });
  }
}
