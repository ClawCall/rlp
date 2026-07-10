"use client";

import { useEffect, useRef, useState } from "react";
import {
  Coins,
  FileText,
  Activity,
  Users,
  ListChecks,
  RotateCcw,
  type LucideIcon,
} from "lucide-react";

type Stats = {
  live: boolean;
  users: number;
  totalLoans: number;
  activeLoans: number;
  ethLent: number;
  ethRecovered: number;
  whitelistedTokens: number;
};

const FALLBACK: Stats = {
  live: false,
  users: 0,
  totalLoans: 0,
  activeLoans: 0,
  ethLent: 0,
  ethRecovered: 0,
  whitelistedTokens: 0,
};

function useCountUp(target: number, run: boolean, decimals = 0, ms = 1500) {
  const [val, setVal] = useState(0);
  const fromRef = useRef(0);
  // Re-animate whenever `run` flips true OR `target` changes (e.g. data lands
  // after the scroll trigger already fired) — animates from the current value
  // to the new target, so numbers never get stuck at 0.
  useEffect(() => {
    if (!run) return;
    let raf = 0;
    const from = fromRef.current;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / ms);
      const eased = t === 1 ? 1 : 1 - Math.pow(2, -10 * t);
      const cur = from + (target - from) * eased;
      setVal(cur);
      fromRef.current = cur;
      if (t < 1) raf = requestAnimationFrame(tick);
      else { setVal(target); fromRef.current = target; }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [run, target, ms]);
  return decimals > 0 ? val.toFixed(decimals) : Math.round(val).toLocaleString();
}

function StatCard({
  icon: Icon,
  label,
  value,
  suffix,
  decimals,
  run,
  index,
}: {
  icon: LucideIcon;
  label: string;
  value: number;
  suffix?: string;
  decimals?: number;
  run: boolean;
  index: number;
}) {
  const display = useCountUp(value, run, decimals ?? 0);
  return (
    <div
      className="panel panel-hover rounded-xl p-6 animate-fadeUp"
      style={{ animationDelay: `${index * 70}ms` }}
    >
      <div className="flex items-center gap-2.5 text-txt-faint">
        <Icon className="h-4 w-4" strokeWidth={1.6} />
        <span className="font-mono text-xs uppercase tracking-wider">{label}</span>
      </div>
      <div className="mt-5 font-mono tnum text-4xl sm:text-[2.75rem] leading-none text-txt">
        {display}
        {suffix ? <span className="text-xl text-txt-muted ml-1">{suffix}</span> : null}
      </div>
    </div>
  );
}

export default function Stats() {
  const [stats, setStats] = useState<Stats>(FALLBACK);
  const [run, setRun] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetch("/api/stats")
      .then((r) => r.json())
      .then((d) => setStats({ ...FALLBACK, ...d }))
      .catch(() => {});
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) {
          setRun(true);
          io.disconnect();
        }
      },
      { threshold: 0.2 }
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  return (
    <div ref={ref} className="grid grid-cols-2 lg:grid-cols-3 gap-4">
      <StatCard icon={Coins} label="Total ETH Lent" value={stats.ethLent} decimals={3} run={run} index={0} />
      <StatCard icon={FileText} label="Loans Issued" value={stats.totalLoans} run={run} index={1} />
      <StatCard icon={Activity} label="Active Loans" value={stats.activeLoans} run={run} index={2} />
      <StatCard icon={Users} label="Borrowers" value={stats.users} run={run} index={3} />
      <StatCard icon={ListChecks} label="Whitelisted Assets" value={stats.whitelistedTokens} run={run} index={4} />
      <StatCard icon={RotateCcw} label="ETH Recovered" value={stats.ethRecovered} decimals={3} run={run} index={5} />
    </div>
  );
}
