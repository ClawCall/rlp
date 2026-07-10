"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ArrowDown, Wallet, ExternalLink, Loader2, CheckCircle2, RefreshCw, Smartphone,
  LogOut, X, Coins, Banknote, RotateCcw, ShieldCheck, Timer, ChevronDown,
} from "lucide-react";
import { useWallet } from "./useWallet";
import { EXPLORER_TX } from "@/lib/chain";

type WlToken = { address: string; name: string; symbol: string; logo: string | null };
type Quote = {
  ok: boolean; error?: string; treasury: string; token: string; symbol: string;
  balanceAmount: number; loan: number; maxLoan: number; collateralRaw: string;
  collateralAmount: number; collateralValueEth: number; payoff: number; liqMcap: number; openMcap: number | null;
};
type Loan = {
  id: number; symbol: string; token: string; collateralAmount: number; principal: number;
  payoff: number; status: string; openMcap: number | null; liqMcap: number | null;
  deadline: string; loanTx: string | null; recoveredEth: number | null;
};

const short = (a: string) => a.slice(0, 6) + "…" + a.slice(-4);
const f = (n: number, d = 4) => n.toLocaleString(undefined, { maximumFractionDigits: d });
const mcap = (m: number | null) => (m ? (m >= 1e6 ? `$${(m / 1e6).toFixed(1)}M` : `$${(m / 1e3).toFixed(0)}K`) : "n/a");

async function api(path: string, method: string, body?: any) {
  const r = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

function Hash({ hash, label }: { hash: string; label: string }) {
  return (
    <a href={EXPLORER_TX + hash} target="_blank" rel="noreferrer"
      className="inline-flex items-center gap-1 text-accent hover:underline">
      {label} <ExternalLink className="h-3 w-3" />
    </a>
  );
}

const HIW = {
  borrow: [
    { Icon: Wallet, title: "Pick collateral", body: "Connect and choose a whitelisted Robinhood Chain token." },
    { Icon: Coins, title: "Lock it", body: "Sign one transfer sending collateral worth your loan + 40% to the protocol." },
    { Icon: Banknote, title: "Receive ETH", body: "The treasury sends ETH straight to your wallet, up to 0.1 per loan." },
    { Icon: ShieldCheck, title: "Reclaim", body: "Repay principal + 5% within 30 days to get your collateral back." },
  ],
  repay: [
    { Icon: Banknote, title: "Send the payoff", body: "Pay principal + 5% in ETH from the wallet that borrowed." },
    { Icon: RotateCcw, title: "Collateral returned", body: "The protocol verifies on-chain and sends your token straight back." },
    { Icon: Timer, title: "Mind the clock", body: "Loans auto-liquidate at −35% market cap or after the 30-day term." },
  ],
};

function HowItWorks({ mode }: { mode: "borrow" | "repay" }) {
  return (
    <div className="mt-7">
      <div className="eyebrow mb-3">How {mode === "borrow" ? "borrowing" : "repaying"} works</div>
      <div className="relative pl-1">
        {HIW[mode].map((s, i) => (
          <div key={i} className="relative flex gap-3.5 pb-4 last:pb-0">
            {i < HIW[mode].length - 1 && <span className="absolute left-[15px] top-9 bottom-1 w-px step-line" />}
            <span className="relative z-10 grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-mint/15 border border-mint/25 text-accent">
              <s.Icon className="h-4 w-4" strokeWidth={1.8} />
            </span>
            <div className="pt-0.5">
              <div className="text-sm font-medium">{s.title}</div>
              <div className="text-xs text-txt-muted leading-relaxed mt-0.5">{s.body}</div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function Dapp() {
  const w = useWallet();
  const [tab, setTab] = useState<"borrow" | "loans">("borrow");
  const [signed, setSigned] = useState(false);
  const [picker, setPicker] = useState(false);

  useEffect(() => {
    if (w.address && typeof localStorage !== "undefined")
      setSigned(localStorage.getItem("rlp-signed-" + w.address.toLowerCase()) === "1");
  }, [w.address]);

  const doConnect = async (kind: "injected" | "walletconnect") => {
    setPicker(false);
    try {
      const addr = await w.connect(kind);
      try {
        const message = `Sign in to Robinhood Lending Protocol\nAddress: ${addr}`;
        const signature = await w.signMessage(message, addr);
        await api("/api/auth", "POST", { address: addr, message, signature });
        localStorage.setItem("rlp-signed-" + addr.toLowerCase(), "1");
        setSigned(true);
      } catch { /* connected but not signed; borrow still verifies via tx sender */ }
    } catch (e: any) {
      alert(e?.message || "Failed to connect");
    }
  };

  const onConnectClick = () => {
    if (w.wcAvailable && w.hasInjected) setPicker(true);
    else if (w.hasInjected) doConnect("injected");
    else if (w.wcAvailable) doConnect("walletconnect");
    else setPicker(true);
  };

  return (
    <div className="mx-auto max-w-md px-5 py-8">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div>
          <div className="eyebrow">Robinhood Lending</div>
          <h1 className="mt-1 font-display font-semibold text-2xl tracking-[-0.02em]">
            {tab === "borrow" ? "Borrow ETH" : "Your loans"}
          </h1>
        </div>
        {w.address ? (
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-1.5 text-sm">
              <span className={`h-2 w-2 rounded-full ${w.wrongChain ? "bg-orange-400" : "bg-mint"}`} />
              <span className="font-mono text-txt-muted">{short(w.address)}</span>
            </span>
            <button onClick={() => w.disconnect()} title="Disconnect"
              className="grid h-9 w-9 place-items-center rounded-lg border border-line text-txt-muted hover:text-txt transition-colors">
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        ) : (
          <button onClick={onConnectClick} disabled={w.busy}
            className="btn-accent inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold">
            <Wallet className="h-4 w-4" /> {w.busy ? "Connecting…" : "Connect"}
          </button>
        )}
      </div>

      {picker && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 backdrop-blur-sm px-5" onClick={() => setPicker(false)}>
          <div className="w-full max-w-sm panel rounded-2xl p-5 animate-fadeUp" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <span className="font-display font-semibold text-lg">Connect a wallet</span>
              <button onClick={() => setPicker(false)} className="text-txt-faint hover:text-txt"><X className="h-5 w-5" /></button>
            </div>
            {!w.hasInjected && !w.wcAvailable && (
              <p className="text-sm text-txt-muted">No wallet available. Install MetaMask or Rabby, or open this site in your wallet&apos;s browser.</p>
            )}
            <div className="space-y-2">
              {w.hasInjected && (
                <button onClick={() => doConnect("injected")}
                  className="w-full flex items-center gap-3 rounded-xl border border-line bg-surface-2 p-3.5 hover:border-accent/50 transition">
                  <span className="grid h-9 w-9 place-items-center rounded-lg bg-mint/15 text-accent"><Wallet className="h-5 w-5" /></span>
                  <span className="text-left"><span className="block font-medium">Browser wallet</span>
                    <span className="block text-xs text-txt-faint">MetaMask, Rabby, Robinhood Wallet</span></span>
                </button>
              )}
              {w.wcAvailable && (
                <button onClick={() => doConnect("walletconnect")}
                  className="w-full flex items-center gap-3 rounded-xl border border-line bg-surface-2 p-3.5 hover:border-accent/50 transition">
                  <span className="grid h-9 w-9 place-items-center rounded-lg bg-mint/15 text-accent"><Smartphone className="h-5 w-5" /></span>
                  <span className="text-left"><span className="block font-medium">Mobile wallet</span>
                    <span className="block text-xs text-txt-faint">Opens your wallet app (or scan a QR)</span></span>
                </button>
              )}
            </div>
            {w.wcAvailable && (
              <p className="mt-3 text-xs text-txt-faint text-center">
                On a phone? Pick <span className="text-txt-muted">Mobile wallet</span> to open your wallet app.
              </p>
            )}
          </div>
        </div>
      )}

      {w.wrongChain && (
        <button onClick={() => w.ensureChain()}
          className="w-full mb-4 rounded-lg border border-orange-400/40 bg-orange-400/10 px-4 py-2.5 text-sm text-orange-300">
          Wrong network. Click to switch to Robinhood Chain.
        </button>
      )}

      {/* Tabs */}
      <div className="relative flex p-1 rounded-xl bg-surface-2 border border-line mb-5">
        <span className={`absolute top-1 bottom-1 w-[calc(50%-4px)] rounded-lg bg-mint transition-transform duration-300 ${tab === "loans" ? "translate-x-[calc(100%+2px)]" : ""}`} />
        {(["borrow", "loans"] as const).map((t) => (
          <button key={t} onClick={() => setTab(t)}
            className={`relative z-10 flex-1 rounded-lg py-2 text-sm font-medium transition-colors ${tab === t ? "text-mint-ink" : "text-txt-muted hover:text-txt"}`}>
            {t === "borrow" ? "Borrow" : "My Loans"}
          </button>
        ))}
      </div>

      {tab === "borrow" ? <Borrow w={w} /> : <Loans w={w} />}
    </div>
  );
}

function Borrow({ w }: { w: ReturnType<typeof useWallet> }) {
  const [tokens, setTokens] = useState<WlToken[]>([]);
  const [sel, setSel] = useState<WlToken | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [amount, setAmount] = useState("");
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ loanTx: string; loanEth: number; symbol: string } | null>(null);

  useEffect(() => {
    fetch("/api/whitelist").then((r) => r.json()).then((d) => setTokens(d.tokens || [])).catch(() => {});
  }, []);

  const refreshQuote = useCallback(async (loan?: number) => {
    if (!w.address || !sel) return;
    setError(null);
    try {
      const q: Quote = await api("/api/borrow/quote", "POST", { address: w.address, token: sel.address, loan: loan ?? null });
      setQuote(q);
      if (loan == null) setAmount(q.loan.toFixed(4));
    } catch (e: any) {
      setQuote(null); setError(e.message);
    }
  }, [w.address, sel]);

  useEffect(() => { if (sel && w.address) refreshQuote(); }, [sel, w.address, refreshQuote]);

  useEffect(() => {
    if (!sel || !w.address || amount === "") return;
    const v = Number(amount);
    if (!Number.isFinite(v) || v <= 0) return;
    const t = setTimeout(() => refreshQuote(v), 450);
    return () => clearTimeout(t);
  }, [amount]); // eslint-disable-line react-hooks/exhaustive-deps

  const takeLoan = async () => {
    if (!w.address || !sel) return;
    setLoading(true); setError(null); setResult(null);
    try {
      const desired = Number(amount);
      setStatus("Fetching quote…");
      const q: Quote = await api("/api/borrow/quote", "POST", { address: w.address, token: sel.address, loan: desired });
      setStatus("Confirm the collateral transfer in your wallet…");
      const collateralTxHash = await w.transferToken(sel.address, q.treasury, q.collateralRaw);
      setStatus("Collateral locked. Sending your ETH…");
      const res = await api("/api/borrow/confirm", "POST", { address: w.address, token: sel.address, loan: desired, collateralTxHash });
      setResult({ loanTx: res.loanTxHash, loanEth: res.loanEth, symbol: res.symbol });
      setStatus(null); refreshQuote();
    } catch (e: any) {
      setError(e?.shortMessage || e?.message || "Transaction failed"); setStatus(null);
    } finally { setLoading(false); }
  };

  if (!w.address)
    return (
      <>
        <div className="swap-card p-8 text-center">
          <span className="mx-auto grid h-12 w-12 place-items-center rounded-xl bg-mint/15 border border-mint/25 text-accent"><Wallet className="h-6 w-6" /></span>
          <p className="mt-4 text-txt-muted">Connect your wallet to borrow ETH against your tokens.</p>
        </div>
        <HowItWorks mode="borrow" />
      </>
    );

  if (result)
    return (
      <>
        <div className="swap-card p-8 text-center">
          <CheckCircle2 className="h-14 w-14 mx-auto text-mint" />
          <div className="mt-4 font-display text-2xl">Loan funded</div>
          <div className="mt-1 font-mono text-4xl text-txt">{f(result.loanEth)} <span className="text-xl text-txt-muted">ETH</span></div>
          <p className="mt-2 text-sm text-txt-muted">sent to your wallet against your {result.symbol}.</p>
          <div className="mt-4"><Hash hash={result.loanTx} label="View payout transaction" /></div>
          <button onClick={() => setResult(null)} className="btn-accent mt-6 rounded-lg px-6 py-3 text-sm font-semibold">New loan</button>
        </div>
        <HowItWorks mode="borrow" />
      </>
    );

  return (
    <>
      <div className="swap-card p-4 sm:p-5">
        {/* Collateral in */}
        <div className="io-box rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-txt-faint mb-2.5">
            <span>You deposit</span>
            {quote && <button onClick={() => setAmount(quote.maxLoan.toFixed(4))} className="hover:text-txt">Balance: {f(quote.balanceAmount)} {sel?.symbol}</button>}
          </div>
          <div className="flex items-center justify-between gap-3">
            <TokenPicker tokens={tokens} sel={sel} onSelect={setSel} />
            <div className="text-right min-w-0">
              <div className="font-mono text-xl text-txt truncate">{quote ? f(quote.collateralAmount) : "—"}</div>
              {quote && <div className="text-xs text-txt-faint">≈ {f(quote.collateralValueEth)} ETH collateral</div>}
            </div>
          </div>
        </div>

        {/* Connector */}
        <div className="relative flex justify-center" style={{ height: 0 }}>
          <div className="notch absolute -top-3.5 grid h-8 w-8 place-items-center rounded-xl">
            <ArrowDown className="h-4 w-4 text-accent" />
          </div>
        </div>

        {/* ETH out */}
        <div className="io-box rounded-2xl p-4 mt-1.5">
          <div className="flex items-center justify-between text-xs text-txt-faint mb-2.5">
            <span>You borrow</span>
            {quote && <span>Max {f(quote.maxLoan)} ETH</span>}
          </div>
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 shrink-0 rounded-full border border-line bg-surface pl-1.5 pr-3 py-1.5">
              <span className="grid h-7 w-7 place-items-center rounded-full bg-white">
                <EthLogo className="h-4 w-4" />
              </span>
              <span className="font-medium text-sm">ETH</span>
            </div>
            <input
              value={amount}
              onChange={(e) => setAmount(e.target.value.replace(/[^0-9.]/g, ""))}
              placeholder="0.0" inputMode="decimal" disabled={!quote}
              className="min-w-0 flex-1 bg-transparent text-right font-mono text-3xl text-txt outline-none placeholder:text-txt-faint"
            />
          </div>
          {quote && (
            <div className="mt-3 flex gap-1.5 justify-end">
              {[0.25, 0.5, 1].map((frac) => (
                <button key={frac} onClick={() => setAmount((quote.maxLoan * frac).toFixed(4))}
                  className="rounded-md border border-line px-2.5 py-1 text-xs text-txt-muted hover:border-accent/50 hover:text-txt transition-colors">
                  {frac === 1 ? "Max" : `${frac * 100}%`}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Receipt */}
        {quote && (
          <div className="mt-4 px-1 space-y-2 text-sm">
            <Row k="Collateral buffer" v={`+40% over the loan`} />
            <Row k="Repay to reclaim" v={`${f(quote.payoff)} ETH`} />
            <Row k="Liquidation mcap" v={mcap(quote.liqMcap)} />
            <div className="dashed my-2.5" />
            <Row k="Term" v="30 days · 5% fee" muted />
          </div>
        )}

        {error && <div className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-sm text-red-300">{error}</div>}
        {status && (
          <div className="mt-4 rounded-lg border border-line bg-surface-2 px-4 py-2.5 text-sm text-txt-muted flex items-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin shrink-0" /> {status}
          </div>
        )}

        <button
          onClick={takeLoan}
          disabled={loading || !quote || Number(amount) <= 0}
          className="btn-accent cta-shine w-full mt-4 rounded-xl py-4 font-semibold disabled:opacity-40 disabled:cursor-not-allowed">
          {loading ? "Processing…" : !quote ? "Select collateral" : "Take loan"}
        </button>
        <p className="text-center text-xs text-txt-faint mt-2.5">
          One signature locks collateral; the protocol sends ETH to your wallet.
        </p>
      </div>

      <HowItWorks mode="borrow" />
    </>
  );
}

function TokenPicker({ tokens, sel, onSelect }: { tokens: WlToken[]; sel: WlToken | null; onSelect: (t: WlToken) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative shrink-0">
      <button onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-2 rounded-full border border-line bg-surface pl-1.5 pr-2.5 py-1.5 hover:border-accent/50 transition-colors">
        {sel ? <TokenLogo t={sel} /> : <span className="h-7 w-7 rounded-full bg-surface-3" />}
        <span className="font-medium text-sm">{sel ? sel.symbol : "Select"}</span>
        <ChevronDown className="h-3.5 w-3.5 text-txt-faint" />
      </button>
      {open && (
        <div className="absolute z-20 mt-2 w-60 rounded-xl border border-line bg-surface p-1.5 shadow-2xl">
          {tokens.length === 0 && <div className="px-3 py-2 text-sm text-txt-faint">No tokens</div>}
          {tokens.map((t) => (
            <button key={t.address} onClick={() => { onSelect(t); setOpen(false); }}
              className="w-full flex items-center gap-2.5 rounded-lg px-2.5 py-2 hover:bg-surface-2 text-left transition-colors">
              <TokenLogo t={t} />
              <span className="min-w-0">
                <span className="block text-sm font-medium truncate">{t.symbol}</span>
                <span className="block text-xs text-txt-faint truncate">{t.name}</span>
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function EthLogo({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 256 417" className={className} preserveAspectRatio="xMidYMid" aria-hidden>
      <path fill="#343434" d="M127.961 0l-2.795 9.5v275.668l2.795 2.79 127.962-75.638z" />
      <path fill="#8C8C8C" d="M127.962 0L0 212.32l127.962 75.639V154.158z" />
      <path fill="#3C3C3B" d="M127.961 312.187l-1.575 1.92v98.199l1.575 4.6L256 236.587z" />
      <path fill="#8C8C8C" d="M127.962 416.905v-104.72L0 236.585z" />
      <path fill="#141414" d="M127.961 287.958l127.96-75.637-127.96-58.162z" />
      <path fill="#393939" d="M0 212.32l127.96 75.638v-133.8z" />
    </svg>
  );
}

function TokenLogo({ t }: { t: WlToken }) {
  const [err, setErr] = useState(false);
  if (t.logo && !err)
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={t.logo} alt={t.symbol} onError={() => setErr(true)} className="h-7 w-7 rounded-full object-cover bg-surface-2" />;
  return <span className="grid h-7 w-7 place-items-center rounded-full bg-mint/15 text-accent font-mono text-xs">{(t.symbol || "?")[0]}</span>;
}

function Row({ k, v, muted }: { k: string; v: string; muted?: boolean }) {
  return (
    <div className="flex justify-between">
      <span className="text-txt-muted">{k}</span>
      <span className={`font-mono ${muted ? "text-txt-muted" : "text-txt"}`}>{v}</span>
    </div>
  );
}

function daysLeft(deadline: string) {
  const d = Math.ceil((new Date(deadline).getTime() - Date.now()) / 86400_000);
  return d;
}

function LoanLogo({ logo, symbol }: { logo: string | null; symbol: string }) {
  const [err, setErr] = useState(false);
  if (logo && !err)
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={logo} alt={symbol} onError={() => setErr(true)} className="h-9 w-9 rounded-full object-cover bg-surface-2 border border-line" />;
  return <span className="grid h-9 w-9 place-items-center rounded-full bg-mint/15 text-accent font-mono text-sm">{(symbol || "?")[0]}</span>;
}

function Loans({ w }: { w: ReturnType<typeof useWallet> }) {
  const [loans, setLoans] = useState<Loan[]>([]);
  const [treasury, setTreasury] = useState("");
  const [logos, setLogos] = useState<Record<string, string | null>>({});
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<Record<number, { repay: string; back: string }>>({});

  useEffect(() => {
    fetch("/api/whitelist").then((r) => r.json()).then((d) => {
      const m: Record<string, string | null> = {};
      for (const t of d.tokens || []) m[t.address.toLowerCase()] = t.logo;
      setLogos(m);
    }).catch(() => {});
  }, []);

  const load = useCallback(async () => {
    if (!w.address) return;
    setLoading(true);
    try {
      const d = await api(`/api/loans?address=${w.address}`, "GET");
      setLoans(d.loans); setTreasury(d.treasury);
    } catch (e: any) { setErr(e.message); } finally { setLoading(false); }
  }, [w.address]);

  useEffect(() => { load(); }, [load]);

  const repay = async (l: Loan) => {
    setBusyId(l.id); setErr(null); setMsg(null);
    try {
      setMsg(`Confirm sending ${f(l.payoff)} ETH in your wallet…`);
      const repayTxHash = await w.sendNative(treasury, l.payoff.toFixed(18));
      setMsg("Repayment received. Returning your collateral…");
      const res = await api("/api/repay/confirm", "POST", { loanId: l.id, address: w.address, repayTxHash });
      setDone((d) => ({ ...d, [l.id]: { repay: repayTxHash, back: res.collateralReturnTx } }));
      setMsg(null);
      load();
    } catch (e: any) {
      setErr(e?.shortMessage || e?.message || "Repay failed"); setMsg(null);
    } finally { setBusyId(null); }
  };

  if (!w.address)
    return (
      <>
        <div className="swap-card p-8 text-center">
          <span className="mx-auto grid h-12 w-12 place-items-center rounded-xl bg-mint/15 border border-mint/25 text-accent"><Coins className="h-6 w-6" /></span>
          <p className="mt-4 text-txt-muted">Connect your wallet to see and repay your loans.</p>
        </div>
        <HowItWorks mode="repay" />
      </>
    );

  const STATUS: Record<string, { t: string; c: string }> = {
    active: { t: "Active", c: "bg-mint/15 text-accent border-mint/30" },
    repaid: { t: "Repaid", c: "bg-surface-2 text-txt-muted border-line" },
    liquidated: { t: "Liquidated", c: "bg-red-500/10 text-red-300 border-red-500/30" },
    error: { t: "Error", c: "bg-orange-400/10 text-orange-300 border-orange-400/30" },
    repaying: { t: "Processing", c: "bg-surface-2 text-txt-muted border-line" },
    liquidating: { t: "Processing", c: "bg-surface-2 text-txt-muted border-line" },
  };

  return (
    <>
      <div className="flex items-center justify-between mb-3">
        <span className="text-sm text-txt-muted">{loans.length} loan{loans.length === 1 ? "" : "s"}</span>
        <button onClick={load} className="inline-flex items-center gap-1.5 text-sm text-txt-muted hover:text-txt transition-colors">
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} /> Refresh
        </button>
      </div>
      {err && <div className="mb-3 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-sm text-red-300">{err}</div>}
      {msg && (
        <div className="mb-3 rounded-lg border border-line bg-surface-2 px-4 py-2.5 text-sm text-txt-muted flex items-center gap-2">
          <Loader2 className="h-4 w-4 animate-spin shrink-0" /> {msg}
        </div>
      )}
      {loans.length === 0 && !loading && (
        <div className="swap-card p-8 text-center text-txt-muted">No loans yet. Head to Borrow to open one.</div>
      )}
      <div className="space-y-3">
        {loans.map((l) => {
          const st = STATUS[l.status] || { t: l.status, c: "bg-surface-2 text-txt-muted border-line" };
          const dl = l.status === "active" ? daysLeft(l.deadline) : null;
          const receipt = done[l.id];
          return (
            <div key={l.id} className="swap-card p-5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <LoanLogo logo={logos[l.token.toLowerCase()] ?? null} symbol={l.symbol} />
                  <div>
                    <div className="font-display font-medium leading-tight">{l.symbol}</div>
                    <div className="text-xs text-txt-faint">Loan #{l.id}</div>
                  </div>
                </div>
                <span className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${st.c}`}>{st.t}</span>
              </div>

              <div className="mt-4 grid grid-cols-3 gap-2 text-center">
                <Stat k="Borrowed" v={`${f(l.principal)}`} u="ETH" />
                <Stat k="Repay" v={`${f(l.payoff)}`} u="ETH" />
                <Stat k="Collateral" v={f(l.collateralAmount, 2)} u={l.symbol} />
              </div>

              {l.liqMcap != null && (
                <div className="mt-3 flex items-center justify-between text-xs px-1">
                  <span className="text-txt-faint">Liquidation market cap</span>
                  <span className="font-mono text-txt-muted">{mcap(l.liqMcap)}</span>
                </div>
              )}

              {receipt ? (
                <div className="mt-3 rounded-xl border border-mint/25 bg-mint/[0.06] px-3 py-2.5 text-center">
                  <div className="inline-flex items-center gap-1.5 text-sm font-medium text-accent">
                    <CheckCircle2 className="h-4 w-4" /> Repaid, collateral returned
                  </div>
                  <div className="mt-1.5 flex items-center justify-center gap-4 text-xs">
                    <Hash hash={receipt.repay} label="Payment" />
                    <Hash hash={receipt.back} label="Collateral back" />
                  </div>
                </div>
              ) : l.status === "active" ? (
                <>
                  {dl != null && (
                    <div className="mt-3 text-center text-xs text-txt-faint">
                      {dl > 0 ? `Due in ${dl} day${dl === 1 ? "" : "s"}` : "Term expired, may be liquidated"}
                    </div>
                  )}
                  <button onClick={() => repay(l)} disabled={busyId === l.id}
                    className="btn-accent cta-shine w-full mt-3 rounded-xl py-3 text-sm font-semibold disabled:opacity-40">
                    {busyId === l.id ? "Processing…" : `Repay ${f(l.payoff)} ETH`}
                  </button>
                </>
              ) : l.status === "liquidated" && l.recoveredEth != null ? (
                <div className="mt-3 text-center text-xs text-txt-faint">Collateral was auto-sold for {f(l.recoveredEth)} ETH.</div>
              ) : null}
            </div>
          );
        })}
      </div>

      <HowItWorks mode="repay" />
    </>
  );
}

function Stat({ k, v, u }: { k: string; v: string; u: string }) {
  return (
    <div className="io-box rounded-xl py-2.5">
      <div className="font-mono text-sm text-txt">{v}<span className="text-txt-faint text-[0.65rem] ml-0.5">{u}</span></div>
      <div className="text-[0.65rem] uppercase tracking-wider text-txt-faint mt-0.5">{k}</div>
    </div>
  );
}
