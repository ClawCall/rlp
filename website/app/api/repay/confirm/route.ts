import { NextResponse } from "next/server";
import {
  ensureSchema, db, treasuryAddress, verifyNativeTransfer, returnCollateral,
  getAddress, parseEther,
} from "@/lib/server";
import type { Hex } from "viem";

export const dynamic = "force-dynamic";

export async function POST(req: Request) {
  try {
    const { loanId, address, repayTxHash } = await req.json();
    if (!loanId || !address || !repayTxHash)
      return NextResponse.json({ error: "missing fields" }, { status: 400 });

    await ensureSchema();
    const p = db();
    const treasury = getAddress(treasuryAddress());

    const dup = await p.query("SELECT id FROM rlp_loans WHERE close_tx=$1", [repayTxHash]);
    if (dup.rowCount) return NextResponse.json({ error: "This repayment was already processed." }, { status: 409 });

    const q = await p.query("SELECT * FROM rlp_loans WHERE id=$1", [loanId]);
    if (!q.rowCount) return NextResponse.json({ error: "loan not found" }, { status: 404 });
    const loan = q.rows[0];
    if (getAddress(loan.borrower_address || "0x0000000000000000000000000000000000000000") !== getAddress(address))
      return NextResponse.json({ error: "not your loan" }, { status: 403 });
    if (loan.status !== "active")
      return NextResponse.json({ error: "loan is not active (being liquidated or already closed)" }, { status: 409 });

    // Verify the borrower sent payoff ETH to the treasury (0.5% tolerance).
    const payoffWei = parseEther(Number(loan.payoff_eth).toFixed(18));
    const minWei = (payoffWei * 995n) / 1000n;
    await verifyNativeTransfer(repayTxHash as Hex, address, treasury, minWei);

    // Atomically claim the loan so the bot monitor can't liquidate mid-repay.
    const claim = await p.query(
      "UPDATE rlp_loans SET status='repaying' WHERE id=$1 AND status='active' RETURNING id",
      [loanId]
    );
    if (!claim.rowCount) return NextResponse.json({ error: "loan already closed" }, { status: 409 });

    // Return the collateral.
    let backTx: string;
    try {
      backTx = await returnCollateral(address, loan.collateral_token, String(loan.collateral_raw));
    } catch (e: any) {
      await p.query("UPDATE rlp_loans SET status='active' WHERE id=$1 AND status='repaying'", [loanId]);
      return NextResponse.json({ error: "collateral return failed: " + String(e?.message || e) }, { status: 500 });
    }

    await p.query(
      "UPDATE rlp_loans SET status='repaid', close_reason='web_repaid', close_tx=$2, liquidation_tx=$3, closed_at=CURRENT_TIMESTAMP WHERE id=$1",
      [loanId, repayTxHash, backTx]
    );

    return NextResponse.json({ ok: true, collateralReturnTx: backTx, symbol: loan.collateral_symbol });
  } catch (e: any) {
    return NextResponse.json({ error: String(e?.message || e) }, { status: 500 });
  }
}
