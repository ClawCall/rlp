"use client";

import { useEffect, useState } from "react";
import { ExternalLink, Copy, Check, LineChart } from "lucide-react";

type WlToken = {
  address: string;
  name: string;
  symbol: string;
  logo: string | null;
  priceUsd: number | null;
  marketCap: number | null;
  dexUrl: string;
  explorerUrl: string;
};

function short(a: string) {
  return a.slice(0, 6) + "…" + a.slice(-4);
}
function fmtMcap(m: number | null) {
  if (!m) return null;
  if (m >= 1e9) return `$${(m / 1e9).toFixed(2)}B`;
  if (m >= 1e6) return `$${(m / 1e6).toFixed(1)}M`;
  if (m >= 1e3) return `$${(m / 1e3).toFixed(0)}K`;
  return `$${m.toFixed(0)}`;
}
function fmtPrice(p: number | null) {
  if (!p) return null;
  return p < 1 ? `$${p.toFixed(6).replace(/0+$/, "").replace(/\.$/, "")}` : `$${p.toFixed(4)}`;
}

function Logo({ t }: { t: WlToken }) {
  const [err, setErr] = useState(false);
  if (t.logo && !err) {
    // eslint-disable-next-line @next/next/no-img-element
    return (
      <img
        src={t.logo}
        alt={t.symbol}
        onError={() => setErr(true)}
        className="h-11 w-11 rounded-full border border-line object-cover bg-surface-2"
      />
    );
  }
  return (
    <div className="h-11 w-11 rounded-full grid place-items-center bg-mint/15 border border-mint/25 font-mono text-accent text-lg">
      {(t.symbol || t.name || "?").charAt(0).toUpperCase()}
    </div>
  );
}

function Card({ t }: { t: WlToken }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard?.writeText(t.address).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    });
  };
  return (
    <div className="panel panel-hover rounded-xl p-5">
      <div className="flex items-center gap-3.5">
        <Logo t={t} />
        <div className="min-w-0">
          <div className="font-display font-medium text-lg truncate">{t.name}</div>
          <div className="text-sm text-txt-faint">{t.symbol ? `$${t.symbol}` : "—"}</div>
        </div>
      </div>

      <div className="mt-4 flex items-center gap-4 text-sm">
        {fmtPrice(t.priceUsd) && (
          <span className="text-txt-muted">
            Price <span className="font-mono text-txt">{fmtPrice(t.priceUsd)}</span>
          </span>
        )}
        {fmtMcap(t.marketCap) && (
          <span className="text-txt-muted">
            MC <span className="font-mono text-txt">{fmtMcap(t.marketCap)}</span>
          </span>
        )}
      </div>

      <button
        onClick={copy}
        className="mt-4 w-full flex items-center justify-between gap-2 rounded-lg border border-line bg-surface-2 px-3 py-2 text-left hover:border-mint/40 transition-colors"
        title="Copy contract address"
      >
        <span className="font-mono text-xs text-txt-muted truncate">{short(t.address)}</span>
        {copied ? (
          <Check className="h-4 w-4 text-accent shrink-0" strokeWidth={2} />
        ) : (
          <Copy className="h-4 w-4 text-txt-faint shrink-0" strokeWidth={1.8} />
        )}
      </button>

      <div className="mt-3 grid grid-cols-2 gap-2">
        <a
          href={t.dexUrl}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-mint px-3 py-2 text-sm font-semibold text-mint-ink hover:brightness-105 transition"
        >
          <LineChart className="h-4 w-4" strokeWidth={2} />
          DexScreener
        </a>
        <a
          href={t.explorerUrl}
          target="_blank"
          rel="noreferrer"
          className="btn-ghost inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium"
        >
          <ExternalLink className="h-4 w-4" strokeWidth={1.8} />
          Explorer
        </a>
      </div>
    </div>
  );
}

export default function Whitelist() {
  const [tokens, setTokens] = useState<WlToken[] | null>(null);

  useEffect(() => {
    fetch("/api/whitelist")
      .then((r) => r.json())
      .then((d) => setTokens(d.tokens || []))
      .catch(() => setTokens([]));
  }, []);

  if (tokens === null) {
    return (
      <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="panel rounded-xl p-5 h-48 animate-pulse opacity-40" />
        ))}
      </div>
    );
  }
  if (tokens.length === 0) {
    return <p className="text-txt-muted">No collateral tokens whitelisted yet.</p>;
  }
  return (
    <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
      {tokens.map((t) => (
        <Card key={t.address} t={t} />
      ))}
    </div>
  );
}
