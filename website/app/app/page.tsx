import Link from "next/link";
import type { Metadata } from "next";
import Dapp from "@/components/dapp/Dapp";

export const metadata: Metadata = {
  title: "RLP dApp, borrow & repay",
  description: "Borrow ETH against your Robinhood Chain tokens, non-custodial.",
};

export default function AppPage() {
  return (
    <main className="min-h-screen aurora">
      <header className="border-b border-line/70 backdrop-blur-md bg-bg/70">
        <div className="mx-auto max-w-6xl px-5 h-16 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2.5">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/logo.png" alt="RLP" className="h-7 w-7 rounded-lg object-cover" />
            <span className="font-display font-semibold text-lg">RLP</span>
          </Link>
          <Link href="/" className="text-sm text-txt-muted hover:text-txt transition-colors">
            ← Back to site
          </Link>
        </div>
      </header>
      <Dapp />
    </main>
  );
}
