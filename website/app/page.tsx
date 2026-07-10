import Stats from "@/components/Stats";
import Whitelist from "@/components/Whitelist";
import ThemeToggle from "@/components/ThemeToggle";
import {
  Activity,
  Layers,
  KeyRound,
  ShieldCheck,
  ArrowUpRight,
  ArrowRight,
  Send,
  Wallet,
  Download,
  Banknote,
  RefreshCw,
  Check,
  BadgePercent,
  HandCoins,
  TrendingUp,
} from "lucide-react";

const BOT_URL = process.env.NEXT_PUBLIC_BOT_URL || "https://t.me";

function Logo({ className = "" }: { className?: string }) {
  // eslint-disable-next-line @next/next/no-img-element
  return <img src="/logo.png" alt="Robinhood Lending Protocol" className={`${className} rounded-lg object-cover`} />;
}

function XIcon({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="currentColor" aria-hidden>
      <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231 5.45-6.231Zm-1.161 17.52h1.833L7.084 4.126H5.117L17.083 19.77Z" />
    </svg>
  );
}

function TelegramIcon({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="currentColor" aria-hidden>
      <path d="M11.944 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0Zm4.962 7.224c.1-.002.321.023.465.14a.506.506 0 0 1 .171.325c.016.093.036.306.02.472-.18 1.898-.962 6.502-1.36 8.627-.168.9-.499 1.201-.82 1.23-.696.065-1.225-.46-1.9-.902-1.056-.693-1.653-1.124-2.678-1.8-1.185-.78-.417-1.21.258-1.91.177-.184 3.247-2.977 3.307-3.23.007-.032.014-.15-.056-.212-.07-.062-.174-.041-.249-.024-.106.024-1.793 1.14-5.061 3.345-.48.33-.913.49-1.302.48-.428-.008-1.252-.241-1.865-.44-.752-.245-1.349-.374-1.297-.789.027-.216.325-.437.893-.663 3.498-1.524 5.83-2.529 6.998-3.014 3.332-1.386 4.025-1.627 4.476-1.635Z" />
    </svg>
  );
}

const SOCIALS = [
  { href: "https://x.com/rlprotocol", label: "X", Icon: XIcon },
  { href: "https://t.me/rlprotocol", label: "Telegram", Icon: TelegramIcon },
];

// A realistic mock of the in-bot Borrow panel, signalling the actual product
function BorrowMock() {
  return (
    <div className="panel mint-glow rounded-2xl p-5 sm:p-6 w-full max-w-md">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="h-2.5 w-2.5 rounded-full bg-mint" />
          <span className="font-mono text-xs uppercase tracking-wider text-txt-muted">Borrow</span>
        </div>
        <span className="font-mono text-[0.65rem] uppercase tracking-wider text-txt-faint border border-line rounded-full px-2 py-0.5">
          Preview
        </span>
      </div>

      <div className="mt-5 rounded-xl bg-surface-2 border border-line p-4">
        <div className="flex items-center justify-between">
          <span className="text-sm text-txt-muted">Collateral</span>
          <span className="font-mono text-sm text-txt-faint">$1,240.00</span>
        </div>
        <div className="mt-1.5 flex items-center gap-2.5">
          <span className="grid h-7 w-7 place-items-center rounded-full bg-mint/15 font-mono text-xs text-accent">C</span>
          <span className="font-mono text-lg text-txt">1,000 CASHCAT</span>
        </div>
      </div>

      <div className="mt-4">
        <div className="flex items-center justify-between text-sm">
          <span className="text-txt-muted">Loan to value</span>
          <span className="font-mono text-accent">60%</span>
        </div>
        <div className="mt-2 h-2 rounded-full bg-surface-3 overflow-hidden">
          <div className="h-full rounded-full bg-mint animate-fillbar" />
        </div>
      </div>

      <div className="my-5 hairline" />

      <div className="flex items-end justify-between">
        <span className="text-sm text-txt-muted">You receive</span>
        <span className="font-mono text-3xl text-txt leading-none">0.428 <span className="text-lg text-txt-muted">ETH</span></span>
      </div>
      <div className="mt-2 flex items-center justify-between text-sm">
        <span className="text-txt-muted">Repay by day 30</span>
        <span className="font-mono text-txt-muted">0.449 ETH</span>
      </div>

      <button className="btn-accent mt-5 w-full rounded-xl py-3 font-semibold">Confirm borrow</button>
    </div>
  );
}

const TICKER = [
  "Built on Robinhood Chain",
  "Uniswap V2 · V3 · V4",
  "Automated liquidation",
  "Fixed 30 day term",
  "Up to 60% LTV",
  "Settled in ETH",
];

const STEPS = [
  { n: "01", icon: Wallet, title: "Create a wallet", body: "Open the Telegram bot. A Robinhood Chain wallet is provisioned instantly, with keys shown once." },
  { n: "02", icon: Download, title: "Deposit collateral", body: "Transfer a whitelisted Robinhood Chain token into your RLP wallet." },
  { n: "03", icon: Banknote, title: "Borrow ETH", body: "The protocol locks the token and disburses up to 60% of its ETH value immediately." },
  { n: "04", icon: RefreshCw, title: "Repay and reclaim", body: "Repay principal plus the 5% fee before the term ends to withdraw your collateral." },
];

const FEATURES = [
  { icon: Activity, title: "Continuous risk monitoring", body: "A threaded engine reprices every open position and the full whitelist in real time, so liquidations trigger the moment a threshold is crossed." },
  { icon: RefreshCw, title: "Automated liquidation and recovery", body: "When collateral falls 35% below the opening market cap or the term expires, the position is settled and the collateral auto-sold to ETH." },
  { icon: Layers, title: "Full Uniswap coverage", body: "Valuation and liquidation route across Uniswap V2, V3 and V4 on Robinhood Chain, always to the deepest available liquidity." },
  { icon: KeyRound, title: "Managed execution", body: "Wallet creation, collateral custody, borrowing and repayment are handled end to end inside Telegram. No seed phrases, no manual approvals." },
];

const SPECS = [
  { k: "Maximum LTV", v: "60%" },
  { k: "Liquidation threshold", v: "35% market cap drop" },
  { k: "Repayment fee", v: "5% flat" },
  { k: "Loan term", v: "30 days, fixed" },
  { k: "Settlement asset", v: "ETH" },
  { k: "Network", v: "Robinhood Chain (4663)" },
];

export default function Home() {
  return (
    <main className="relative min-h-screen aurora overflow-x-clip">
      {/* Nav */}
      <header className="sticky top-0 z-50 backdrop-blur-md bg-bg/70 border-b border-line/70">
        <nav className="mx-auto max-w-6xl px-5 h-16 flex items-center justify-between">
          <a href="#" className="flex items-center gap-2.5">
            <Logo className="h-7 w-7" />
            <span className="font-display font-semibold text-lg tracking-tight">RLP</span>
          </a>
          <div className="hidden md:flex items-center gap-9 text-sm text-txt-muted">
            <a href="#how" className="hover:text-txt transition-colors">How it works</a>
            <a href="#features" className="hover:text-txt transition-colors">Protocol</a>
            <a href="#token" className="hover:text-txt transition-colors">$RLP</a>
            <a href="#tokens" className="hover:text-txt transition-colors">Collateral</a>
            <a href="#stats" className="hover:text-txt transition-colors">Stats</a>
          </div>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <a
              href={BOT_URL}
              target="_blank"
              rel="noreferrer"
              className="btn-ghost hidden sm:inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium"
            >
              <Send className="h-4 w-4" strokeWidth={2} />
              Open TG
            </a>
            <a
              href="/app"
              className="btn-accent inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold"
            >
              Open app
            </a>
          </div>
        </nav>
      </header>

      {/* Hero */}
      <section className="relative">
        <div className="absolute inset-0 grid-fine pointer-events-none" />
        <div className="relative mx-auto max-w-6xl px-5 pt-16 pb-14 sm:pt-24 sm:pb-20">
          <div className="grid lg:grid-cols-[1.05fr_0.95fr] gap-12 items-center">
            <div>
              <div className="eyebrow animate-fadeUp">Lending Protocol · Robinhood Chain</div>
              <h1 className="mt-5 font-display font-semibold text-[2.7rem] leading-[1.05] sm:text-[3.75rem] tracking-[-0.025em] animate-fadeUp" style={{ animationDelay: "80ms" }}>
                Borrow ETH against your Robinhood Chain tokens
              </h1>
              <p className="mt-6 max-w-xl text-lg text-txt-muted leading-relaxed animate-fadeUp" style={{ animationDelay: "160ms" }}>
                RLP is a collateralized lending protocol. Lock a whitelisted token,
                draw instant ETH at up to 60% LTV, and repay on a fixed term.
                Automated liquidation keeps the protocol solvent.
              </p>

              <div className="mt-7 flex flex-wrap items-center gap-3 animate-fadeUp" style={{ animationDelay: "240ms" }}>
                <span className="inline-flex items-center gap-2 rounded-full border border-mint/30 bg-mint/10 px-3.5 py-1.5 text-sm text-accent">
                  <span className="relative flex h-2 w-2">
                    <span className="absolute inline-flex h-full w-full rounded-full bg-mint animate-pulseDot" />
                    <span className="relative inline-flex h-2 w-2 rounded-full bg-mint" />
                  </span>
                  Telegram bot live
                </span>
                <a href="/app" className="inline-flex items-center gap-2 rounded-full border border-mint/30 bg-mint/10 px-3.5 py-1.5 text-sm text-accent hover:border-mint/60 transition-colors">
                  <span className="relative flex h-2 w-2">
                    <span className="absolute inline-flex h-full w-full rounded-full bg-mint animate-pulseDot" />
                    <span className="relative inline-flex h-2 w-2 rounded-full bg-mint" />
                  </span>
                  Web app live
                </a>
              </div>

              <div className="mt-8 flex flex-col sm:flex-row gap-3 animate-fadeUp" style={{ animationDelay: "320ms" }}>
                <a href="/app" className="btn-accent inline-flex items-center justify-center gap-2 rounded-lg px-6 py-3.5 text-base font-semibold">
                  Open app
                  <ArrowUpRight className="h-5 w-5" strokeWidth={2} />
                </a>
                <a href={BOT_URL} target="_blank" rel="noreferrer" className="btn-ghost inline-flex items-center justify-center gap-2 rounded-lg px-6 py-3.5 text-base font-medium">
                  <Send className="h-5 w-5" strokeWidth={2} />
                  Open TG
                </a>
              </div>
            </div>

            <div className="flex justify-center lg:justify-end animate-fadeUp" style={{ animationDelay: "200ms" }}>
              <div className="animate-floaty w-full flex justify-center lg:justify-end">
                <BorrowMock />
              </div>
            </div>
          </div>
        </div>

        {/* Trust ticker */}
        <div className="border-y border-line/70 bg-surface/40 py-3.5 overflow-hidden">
          <div className="flex w-max animate-marquee">
            {[...TICKER, ...TICKER].map((t, i) => (
              <span key={i} className="flex items-center gap-3 px-7 font-mono text-xs uppercase tracking-wider text-txt-faint whitespace-nowrap">
                <Check className="h-3.5 w-3.5 text-accent" strokeWidth={2.4} />
                {t}
              </span>
            ))}
          </div>
        </div>
      </section>

      {/* How it works */}
      <section id="how" className="relative mx-auto max-w-6xl px-5 py-20 sm:py-24">
        <div className="eyebrow">How it works</div>
        <h2 className="mt-3 font-display font-semibold text-3xl sm:text-4xl tracking-[-0.02em] max-w-2xl">
          A loan in four steps, start to finish
        </h2>
        <div className="mt-12 grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {STEPS.map((s) => (
            <div key={s.n} className="panel panel-hover rounded-xl p-6">
              <div className="flex items-center justify-between">
                <span className="font-mono text-sm text-accent">{s.n}</span>
                <s.icon className="h-5 w-5 text-txt-faint" strokeWidth={1.5} />
              </div>
              <div className="mt-6 font-display font-medium text-lg">{s.title}</div>
              <p className="mt-2 text-sm text-txt-muted leading-relaxed">{s.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Features */}
      <section id="features" className="relative mx-auto max-w-6xl px-5 py-16 sm:py-20">
        <div className="eyebrow">The protocol</div>
        <h2 className="mt-3 font-display font-semibold text-3xl sm:text-4xl tracking-[-0.02em] max-w-2xl">
          Built to stay solvent, automatically
        </h2>
        <div className="mt-12 grid sm:grid-cols-2 gap-4">
          {FEATURES.map((f) => (
            <div key={f.title} className="panel panel-hover rounded-xl p-7 flex gap-5">
              <span className="shrink-0 grid h-11 w-11 place-items-center rounded-lg border border-mint/25 bg-mint/10">
                <f.icon className="h-5 w-5 text-accent" strokeWidth={1.6} />
              </span>
              <div>
                <div className="font-display font-medium text-lg">{f.title}</div>
                <p className="mt-2 text-txt-muted leading-relaxed">{f.body}</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* $RLP token utility */}
      <section id="token" className="relative mx-auto max-w-6xl px-5 py-20 sm:py-28 overflow-hidden">
        <div className="absolute inset-x-0 top-0 h-72 aurora pointer-events-none" />
        <div className="relative text-center">
          <div className="relative inline-grid place-items-center mb-6">
            <div className="absolute h-24 w-24 rounded-full bg-mint/25 blur-2xl" />
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/logo.png" alt="$RLP" className="relative h-16 w-16 rounded-2xl object-cover border border-mint/30 animate-floaty" />
          </div>
          <div className="eyebrow">The $RLP token</div>
          <h2 className="mt-3 font-display font-semibold text-3xl sm:text-5xl tracking-[-0.02em]">
            Hold <span className="italic">$RLP</span>, borrow better
          </h2>
          <p className="mx-auto mt-4 max-w-xl text-txt-muted text-lg leading-relaxed">
            The token isn&apos;t just a ticker. It puts the protocol to work for the people who hold it.
          </p>
        </div>

        <div className="relative mt-14 grid sm:grid-cols-2 gap-4 sm:gap-5">
          {/* Benefit 1: no fees */}
          <div className="panel panel-hover rounded-3xl p-8 relative overflow-hidden group">
            <BadgePercent className="absolute -right-6 -bottom-6 h-40 w-40 text-mint/[0.06] group-hover:text-mint/[0.1] transition-colors" strokeWidth={1} />
            <div className="relative flex items-start justify-between">
              <span className="grid h-14 w-14 place-items-center rounded-2xl border border-mint/25 bg-mint/10 text-accent">
                <BadgePercent className="h-7 w-7" strokeWidth={1.7} />
              </span>
              <span className="rounded-full border border-mint/30 bg-mint/10 px-3 py-1 text-xs font-medium text-accent">Fee waived</span>
            </div>
            <div className="relative mt-7 font-display text-2xl font-semibold tracking-tight">No fees on your loans</div>
            <p className="relative mt-3 text-txt-muted leading-relaxed">
              Hold $RLP and the 5% repayment fee is waived on every loan you take.
              Borrow, repay, and keep 100% of your upside.
            </p>
            <div className="relative mt-7 inline-flex items-center gap-2.5 rounded-xl border border-line bg-surface-2 px-4 py-2.5 text-sm">
              <span className="text-txt-muted line-through decoration-txt-faint">5% repay fee</span>
              <ArrowRight className="h-4 w-4 text-accent" strokeWidth={2.2} />
              <span className="font-display font-semibold text-lg text-accent">0%</span>
            </div>
          </div>

          {/* Benefit 2: revenue share */}
          <div className="panel panel-hover rounded-3xl p-8 relative overflow-hidden group">
            <HandCoins className="absolute -right-6 -bottom-6 h-40 w-40 text-mint/[0.06] group-hover:text-mint/[0.1] transition-colors" strokeWidth={1} />
            <div className="relative flex items-start justify-between">
              <span className="grid h-14 w-14 place-items-center rounded-2xl border border-mint/25 bg-mint/10 text-accent">
                <HandCoins className="h-7 w-7" strokeWidth={1.7} />
              </span>
              <span className="rounded-full border border-mint/30 bg-mint/10 px-3 py-1 text-xs font-medium text-accent">Revenue share</span>
            </div>
            <div className="relative mt-7 font-display text-2xl font-semibold tracking-tight">Share in protocol revenue</div>
            <p className="relative mt-3 text-txt-muted leading-relaxed">
              A cut of every fee and liquidation the protocol earns flows back to $RLP holders.
              The more the desk lends, the more you earn, passively.
            </p>
            <div className="relative mt-7 inline-flex items-center gap-2.5 rounded-xl border border-line bg-surface-2 px-4 py-2.5 text-sm">
              <TrendingUp className="h-4 w-4 text-accent" strokeWidth={2.2} />
              <span className="text-txt">Earn from every loan &amp; liquidation</span>
            </div>
          </div>
        </div>
      </section>

      {/* Whitelisted tokens */}
      <section id="tokens" className="relative mx-auto max-w-6xl px-5 py-16 sm:py-20">
        <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4 mb-9">
          <div>
            <div className="eyebrow">Accepted collateral</div>
            <h2 className="mt-3 font-display font-semibold text-3xl sm:text-4xl tracking-[-0.02em]">
              Whitelisted tokens
            </h2>
          </div>
          <p className="max-w-xs text-sm text-txt-muted leading-relaxed">
            These Robinhood Chain tokens can be locked as collateral. The list is
            curated for on-chain liquidity so positions can always be settled.
          </p>
        </div>
        <Whitelist />
      </section>

      {/* Stats */}
      <section id="stats" className="relative mx-auto max-w-6xl px-5 py-16 sm:py-20">
        <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4 mb-9">
          <div>
            <div className="eyebrow">Protocol stats</div>
            <h2 className="mt-3 font-display font-semibold text-3xl sm:text-4xl tracking-[-0.02em]">
              Live on-chain metrics
            </h2>
          </div>
          <p className="max-w-xs text-sm text-txt-muted leading-relaxed">
            Read directly from the protocol database. Values start at zero ahead of launch.
          </p>
        </div>
        <Stats />
      </section>

      {/* Specs */}
      <section id="specs" className="relative mx-auto max-w-6xl px-5 py-16 sm:py-20">
        <div className="panel rounded-2xl p-8 sm:p-10">
          <div className="eyebrow">Parameters</div>
          <h2 className="mt-3 font-display font-semibold text-2xl sm:text-3xl tracking-[-0.02em]">
            Terms, in plain numbers
          </h2>
          <div className="mt-8 divide-y divide-line">
            {SPECS.map((s) => (
              <div key={s.k} className="flex items-center justify-between py-4">
                <span className="text-txt-muted">{s.k}</span>
                <span className="font-mono text-txt">{s.v}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="relative mx-auto max-w-6xl px-5 py-16 sm:py-24">
        <div className="relative overflow-hidden rounded-2xl border border-line panel p-10 sm:p-16 text-center">
          <div className="absolute -top-24 left-1/2 -translate-x-1/2 h-56 w-56 rounded-full bg-mint/15 blur-3xl pointer-events-none" />
          <div className="relative">
            <ShieldCheck className="h-10 w-10 mx-auto text-accent" strokeWidth={1.5} />
            <h2 className="mt-6 font-display font-semibold text-3xl sm:text-5xl tracking-[-0.02em]">
              Unlock liquidity without selling
            </h2>
            <p className="mx-auto mt-4 max-w-lg text-txt-muted text-lg leading-relaxed">
              Borrow from the web app or the Telegram bot, both live now.
            </p>
            <div className="mt-8 flex flex-col sm:flex-row items-center justify-center gap-3">
              <a href="/app" className="btn-accent inline-flex items-center gap-2 rounded-lg px-7 py-4 text-base font-semibold">
                Launch app
                <ArrowUpRight className="h-5 w-5" strokeWidth={2} />
              </a>
              <a href={BOT_URL} target="_blank" rel="noreferrer" className="btn-ghost inline-flex items-center gap-2 rounded-lg px-7 py-4 text-base font-medium">
                Open Telegram bot
              </a>
            </div>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-line/70">
        <div className="mx-auto max-w-6xl px-5 py-10 flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <Logo className="h-6 w-6" />
            <span className="font-display font-semibold">RLP</span>
            <span className="text-txt-faint text-sm ml-2 hidden sm:inline">Robinhood Lending Protocol</span>
          </div>
          <div className="flex items-center gap-2.5">
            {SOCIALS.map(({ href, label, Icon }) => (
              <a
                key={label}
                href={href}
                target="_blank"
                rel="noreferrer"
                aria-label={label}
                className="grid h-9 w-9 place-items-center rounded-lg border border-line text-txt-muted hover:text-accent hover:border-accent/40 transition-colors"
              >
                <Icon className="h-[18px] w-[18px]" />
              </a>
            ))}
          </div>
          <div className="text-sm text-txt-faint">
            © {new Date().getFullYear()} RLP. Not affiliated with Robinhood Markets, Inc.
          </div>
        </div>
      </footer>
    </main>
  );
}
