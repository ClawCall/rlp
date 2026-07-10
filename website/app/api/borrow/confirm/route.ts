import { NextResponse } from "next/server";
import {
  ensureSchema, db, whitelist, tokenDecimals, tokenInfo, ethUsd,
  verifyErc20Transfer, treasuryAddress, treasuryHasEth, sendEthFromTreasury,
  returnCollateral, getAddress, LOAN_MAX_ETH, COLLATERAL_BUFFER_PCT,
  REPAY_FEE_PCT, LOAN_TERM_DAYS, LIQUIDATION_DROP_PCT,
} from "@/lib/server";
import type { Hex } from "viem";

export const dynamic = "force-dynamic";

export async function POST(req: Request) {
  try {
    const { address, token, loan, collateralTxHash } = await req.json();
    if (!address || !token || !collateralTxHash)
      return NextResponse.json({ error: "missing fields" }, { status: 400 });
    if (!whitelist().includes(String(token).toLowerCase()))
      return NextResponse.json({ error: "token not whitelisted" }, { status: 400 });

    await ensureSchema();
    const p = db();
    const treasury = getAddress(treasuryAddress());

    // Replay guard: this collateral tx must not already back a loan.
    const dup = await p.query("SELECT id FROM rlp_loans WHERE collateral_tx=$1", [collateralTxHash]);
    if (dup.rowCount) return NextResponse.json({ error: "This collateral transfer was already processed." }, { status: 409 });

    // Verify the user's collateral transfer on-chain (returns the ACTUAL amount).
    const decimals = await tokenDecimals(token);
    const transferred = await verifyErc20Transfer(collateralTxHash as Hex, token, address, treasury);

    // Size the loan from what was actually locked (never over-lend).
    const [info, eu] = await Promise.all([tokenInfo(token), ethUsd()]);
    if (!info?.price || !eu) return NextResponse.json({ error: "price unavailable; will retry" }, { status: 503 });
    const ratio = 1 + COLLATERAL_BUFFER_PCT / 100;
    const transferredAmount = Number(transferred) / 10 ** decimals;
    const collateralValueEth = (transferredAmount * info.price) / eu;
    const requested = Number(loan) || LOAN_MAX_ETH;
    const loanEth = Math.min(requested, collateralValueEth / ratio, LOAN_MAX_ETH);
    if (loanEth <= 0) return NextResponse.json({ error: "collateral too small" }, { status: 400 });

    // If we can't fund, return the collateral rather than stranding it.
    if (!(await treasuryHasEth(loanEth))) {
      let back = "";
      try { back = await returnCollateral(address, token, transferred.toString()); } catch {}
      return NextResponse.json(
        { error: "Protocol liquidity too low. Your collateral was returned.", collateralReturnTx: back },
        { status: 503 }
      );
    }

    const payoff = loanEth * (1 + REPAY_FEE_PCT / 100);
    const liqMcap = (info.mcap || 0) * (1 - LIQUIDATION_DROP_PCT / 100);
    const deadline = new Date(Date.now() + LOAN_TERM_DAYS * 86400_000);

    // Record the loan (unique collateral_tx blocks races/replays).
    const ins = await p.query(
      `INSERT INTO rlp_loans
        (user_id, borrower_address, source, collateral_token, collateral_symbol,
         collateral_raw, collateral_dec, collateral_eth, open_mcap, liq_mcap,
         principal_eth, payoff_eth, status, collateral_tx, deadline)
       VALUES (NULL,$1,'web',$2,$3,$4,$5,$6,$7,$8,$9,$10,'active',$11,$12)
       ON CONFLICT (collateral_tx) DO NOTHING
       RETURNING id`,
      [getAddress(address), getAddress(token), info.symbol || token.slice(0, 6),
       transferred.toString(), decimals, collateralValueEth, info.mcap, liqMcap,
       loanEth, payoff, collateralTxHash, deadline]
    );
    if (!ins.rowCount) return NextResponse.json({ error: "already processed" }, { status: 409 });
    const loanId = ins.rows[0].id;

    // Disburse the ETH.
    let loanTxHash: string;
    try {
      loanTxHash = await sendEthFromTreasury(address, loanEth);
    } catch (e: any) {
      await p.query("UPDATE rlp_loans SET status='error', close_reason=$2 WHERE id=$1",
        [loanId, "funding_failed:" + String(e?.message || e).slice(0, 80)]);
      return NextResponse.json(
        { error: "Collateral locked but ETH payout failed. Support will resolve it; your collateral is safe.", loanId },
        { status: 500 }
      );
    }
    await p.query("UPDATE rlp_loans SET loan_tx=$2 WHERE id=$1", [loanId, loanTxHash]);

    return NextResponse.json({
      ok: true, loanId, loanTxHash,
      loanEth, payoff,
      collateralAmount: transferredAmount, symbol: info.symbol,
    });
  } catch (e: any) {
    return NextResponse.json({ error: String(e?.message || e) }, { status: 500 });
  }
}
