"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  createWalletClient, createPublicClient, custom, http, getAddress, parseEther, type Hex,
} from "viem";
import { robinhood, CHAIN_ID, CHAIN_ID_HEX, RPC_URL, EXPLORER, ERC20_ABI } from "@/lib/chain";

const WC_PROJECT_ID = process.env.NEXT_PUBLIC_WALLETCONNECT_PROJECT_ID || "";
export const WC_AVAILABLE = !!WC_PROJECT_ID;

type Conn = "injected" | "walletconnect";

function injected(): any {
  return typeof window !== "undefined" ? (window as any).ethereum : undefined;
}

// Lazily-initialised, cached WalletConnect provider (dynamic import keeps it out
// of the initial bundle and avoids any SSR issues).
let wc: any = null;
async function getWC(): Promise<any> {
  if (wc) return wc;
  if (!WC_PROJECT_ID) throw new Error("Mobile wallet is not configured yet.");
  const { EthereumProvider } = await import("@walletconnect/ethereum-provider");
  wc = await EthereumProvider.init({
    projectId: WC_PROJECT_ID,
    chains: [CHAIN_ID],
    optionalChains: [CHAIN_ID],
    rpcMap: { [CHAIN_ID]: RPC_URL },
    showQrModal: true,
    metadata: {
      name: "Robinhood Lending Protocol",
      description: "Borrow ETH against your Robinhood Chain tokens",
      url: "https://robinhood-lendingprotocol.online",
      icons: ["https://robinhood-lendingprotocol.online/icon.png"],
    },
  });
  return wc;
}

// Browser read-client routes through our same-origin /api/rpc proxy (fast paid
// RPC, key hidden). Lazily created so SSR (no window) doesn't break.
let _pub: ReturnType<typeof createPublicClient> | null = null;
function pubClient() {
  if (!_pub) {
    const url = typeof window !== "undefined" ? window.location.origin + "/api/rpc" : RPC_URL;
    _pub = createPublicClient({ chain: robinhood, transport: http(url) });
  }
  return _pub;
}

export function useWallet() {
  const [address, setAddress] = useState<string | null>(null);
  const [chainId, setChainId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [connector, setConnector] = useState<Conn | null>(null);
  const provRef = useRef<any>(null);

  const bind = useCallback((p: any) => {
    if (!p?.on) return;
    p.on("accountsChanged", (a: string[]) => setAddress(a?.[0] ? getAddress(a[0]) : null));
    p.on("chainChanged", (c: any) => setChainId(typeof c === "string" ? parseInt(c, 16) : Number(c)));
    p.on("disconnect", () => {
      setAddress(null); setConnector(null); provRef.current = null;
      try { localStorage.removeItem("rlp-conn"); } catch {}
    });
  }, []);

  // Restore a previous session on load.
  useEffect(() => {
    (async () => {
      let saved: Conn | null = null;
      try { saved = localStorage.getItem("rlp-conn") as Conn | null; } catch {}
      if (saved === "injected" && injected()) {
        const e = injected();
        const a: string[] = await e.request({ method: "eth_accounts" });
        if (a?.[0]) {
          provRef.current = e; setConnector("injected"); setAddress(getAddress(a[0]));
          setChainId(parseInt(await e.request({ method: "eth_chainId" }), 16));
          bind(e);
        }
      } else if (saved === "walletconnect" && WC_PROJECT_ID) {
        try {
          const p = await getWC();
          if (p.accounts?.length) {
            provRef.current = p; setConnector("walletconnect");
            setAddress(getAddress(p.accounts[0])); setChainId(p.chainId); bind(p);
          }
        } catch {}
      }
    })();
  }, [bind]);

  // Works for BOTH injected and WalletConnect providers (both are EIP-1193).
  const switchOrAdd = useCallback(async (p: any) => {
    try {
      await p.request({ method: "wallet_switchEthereumChain", params: [{ chainId: CHAIN_ID_HEX }] });
    } catch (err: any) {
      const code = err?.code ?? err?.data?.originalError?.code;
      const msg = String(err?.message || "");
      if (code === 4902 || /unrecognized|not been added|add .*chain|missing/i.test(msg)) {
        await p.request({
          method: "wallet_addEthereumChain",
          params: [{
            chainId: CHAIN_ID_HEX, chainName: "Robinhood Chain",
            nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 },
            rpcUrls: [RPC_URL], blockExplorerUrls: [EXPLORER],
          }],
        });
        try { await p.request({ method: "wallet_switchEthereumChain", params: [{ chainId: CHAIN_ID_HEX }] }); } catch {}
      }
      // else: wallet declined; the wrong-chain banner will prompt a retry.
    }
  }, []);

  const ensureChain = useCallback(async () => {
    const p = provRef.current;
    if (!p) return;
    await switchOrAdd(p);
    try { setChainId(parseInt(await p.request({ method: "eth_chainId" }), 16)); } catch {}
  }, [switchOrAdd]);

  const connect = useCallback(async (kind: Conn): Promise<string> => {
    setBusy(true);
    try {
      let accounts: string[] = [];
      if (kind === "injected") {
        const e = injected();
        if (!e) throw new Error("No browser wallet detected. On mobile, use the Mobile wallet option.");
        accounts = (await e.request({ method: "eth_requestAccounts" })) as string[];
        provRef.current = e;
      } else {
        const p = await getWC();
        // enable() opens the QR / deep-links to the wallet app and returns accounts.
        if (p.accounts?.length) accounts = p.accounts;
        else accounts = (await p.enable()) as string[];
        if (!accounts?.length) accounts = (await p.request({ method: "eth_accounts" })) as string[];
        provRef.current = p;
      }
      const acc = accounts?.find(Boolean);
      if (!acc) throw new Error("No wallet account was returned. Unlock your wallet and try again.");
      const addr = getAddress(acc);
      setConnector(kind); setAddress(addr);
      bind(provRef.current);
      await ensureChain(); // push both injected AND WalletConnect onto Robinhood Chain
      try { localStorage.setItem("rlp-conn", kind); } catch {}
      return addr;
    } finally {
      setBusy(false);
    }
  }, [bind, ensureChain]);

  const disconnect = useCallback(async () => {
    try {
      if (connector === "walletconnect" && provRef.current?.disconnect) await provRef.current.disconnect();
    } catch {}
    setAddress(null); setConnector(null); provRef.current = null;
    try { localStorage.removeItem("rlp-conn"); } catch {}
  }, [connector]);

  const client = useCallback((account: string) => {
    const p = provRef.current;
    if (!p) throw new Error("Wallet not connected");
    return createWalletClient({ account: account as Hex, chain: robinhood, transport: custom(p) });
  }, []);

  const signMessage = useCallback(async (message: string, account?: string) => {
    const acc = account || address;
    if (!acc) throw new Error("Wallet not connected");
    return client(acc).signMessage({ account: acc as Hex, message });
  }, [address, client]);

  const transferToken = useCallback(async (token: string, to: string, rawAmount: string) => {
    if (!address) throw new Error("Wallet not connected");
    await ensureChain();
    const hash = await client(address).writeContract({
      address: getAddress(token), abi: ERC20_ABI, functionName: "transfer",
      args: [getAddress(to), BigInt(rawAmount)],
    });
    await pubClient().waitForTransactionReceipt({ hash, timeout: 120_000 });
    return hash as string;
  }, [address, client, ensureChain]);

  const sendNative = useCallback(async (to: string, amountEth: string) => {
    if (!address) throw new Error("Wallet not connected");
    await ensureChain();
    const hash = await client(address).sendTransaction({
      account: address as Hex, to: getAddress(to), value: parseEther(amountEth),
    });
    await pubClient().waitForTransactionReceipt({ hash, timeout: 120_000 });
    return hash as string;
  }, [address, client, ensureChain]);

  return {
    address, chainId, busy, connector,
    wrongChain: chainId != null && chainId !== CHAIN_ID,
    hasInjected: typeof window !== "undefined" && !!injected(),
    wcAvailable: WC_AVAILABLE,
    connect, disconnect, ensureChain, signMessage, transferToken, sendNative, pub: pubClient(),
  };
}
