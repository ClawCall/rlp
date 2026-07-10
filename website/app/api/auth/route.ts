import { NextResponse } from "next/server";
import { ensureSchema, db, verifySignature, getAddress } from "@/lib/server";

export const dynamic = "force-dynamic";

export async function POST(req: Request) {
  try {
    const { address, message, signature } = await req.json();
    if (!address || !message || !signature)
      return NextResponse.json({ error: "missing fields" }, { status: 400 });
    const ok = await verifySignature(address, message, signature);
    if (!ok) return NextResponse.json({ error: "invalid signature" }, { status: 401 });
    await ensureSchema();
    await db().query(
      "INSERT INTO rlp_web_users(address) VALUES($1) ON CONFLICT (address) DO NOTHING",
      [getAddress(address)]
    );
    return NextResponse.json({ ok: true, address: getAddress(address) });
  } catch (e: any) {
    return NextResponse.json({ error: String(e?.message || e) }, { status: 500 });
  }
}
