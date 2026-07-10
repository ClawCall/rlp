import { NextResponse } from "next/server";
import { Pool } from "pg";

export const dynamic = "force-dynamic";
export const revalidate = 0;

// One pool per serverless lambda instance (reused across warm invocations).
let pool: Pool | null = null;
function getPool(): Pool | null {
  if (!process.env.DATABASE_URL) return null;
  if (!pool) {
    pool = new Pool({
      connectionString: process.env.DATABASE_URL,
      ssl: process.env.DATABASE_URL.includes("localhost")
        ? undefined
        : { rejectUnauthorized: false },
      max: 2,
      idleTimeoutMillis: 10_000,
      connectionTimeoutMillis: 5_000,
    });
  }
  return pool;
}

function whitelistCount(): number {
  const raw = process.env.COLLATERAL_WHITELIST || "";
  return raw.split(",").map((s) => s.trim()).filter(Boolean).length;
}

export type Stats = {
  live: boolean;
  users: number;
  totalLoans: number;
  activeLoans: number;
  ethLent: number;
  ethRecovered: number;
  whitelistedTokens: number;
  updatedAt: string;
};

const EMPTY = (live: boolean): Stats => ({
  live,
  users: 0,
  totalLoans: 0,
  activeLoans: 0,
  ethLent: 0,
  ethRecovered: 0,
  whitelistedTokens: whitelistCount(),
  updatedAt: new Date().toISOString(),
});

export async function GET() {
  const p = getPool();
  if (!p) {
    // No DB configured yet (pre-launch) — return zeros so the page still renders.
    return NextResponse.json(EMPTY(false), {
      headers: { "Cache-Control": "s-maxage=15, stale-while-revalidate=60" },
    });
  }
  try {
    const [users, loans] = await Promise.all([
      p.query("SELECT COUNT(*)::int AS c FROM rlp_users"),
      p.query(`
        SELECT
          COUNT(*)::int                                              AS total,
          COUNT(*) FILTER (WHERE status='active')::int              AS active,
          COALESCE(SUM(principal_eth), 0)::float8                    AS lent,
          COALESCE(SUM(recovered_eth) FILTER (WHERE status='liquidated'), 0)::float8 AS recovered
        FROM rlp_loans
      `),
    ]);
    const r = loans.rows[0] || {};
    const stats: Stats = {
      live: true,
      users: users.rows[0]?.c ?? 0,
      totalLoans: r.total ?? 0,
      activeLoans: r.active ?? 0,
      ethLent: r.lent ?? 0,
      ethRecovered: r.recovered ?? 0,
      whitelistedTokens: whitelistCount(),
      updatedAt: new Date().toISOString(),
    };
    return NextResponse.json(stats, {
      headers: { "Cache-Control": "s-maxage=15, stale-while-revalidate=60" },
    });
  } catch (e) {
    // DB unreachable / schema not created yet — fail soft.
    return NextResponse.json(EMPTY(false), {
      headers: { "Cache-Control": "s-maxage=5" },
    });
  }
}
