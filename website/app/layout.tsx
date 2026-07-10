import type { Metadata, Viewport } from "next";
import { Sora, Manrope, JetBrains_Mono } from "next/font/google";
import "./globals.css";

const display = Sora({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-display",
  display: "swap",
});

const sans = Manrope({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const mono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  metadataBase: new URL("https://robinhood-lendingprotocol.online"),
  title: "RLP, Robinhood Lending Protocol",
  description:
    "A collateralized lending protocol on Robinhood Chain. Borrow ETH against whitelisted tokens at up to 60% LTV with automated liquidation. Telegram bot live now.",
  keywords: ["Robinhood Chain", "lending protocol", "DeFi", "ETH loans", "collateral", "Uniswap"],
  openGraph: {
    title: "RLP, Robinhood Lending Protocol",
    description:
      "Borrow ETH against your Robinhood Chain tokens. Live now on web and Telegram.",
    type: "website",
    images: [{ url: "/logo-full.jpg", width: 1038, height: 768, alt: "Robinhood Lending Protocol" }],
  },
};

export const viewport: Viewport = {
  themeColor: "#0A0C0F",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${display.variable} ${sans.variable} ${mono.variable}`}>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html:
              "try{var t=localStorage.getItem('rlp-theme');if(t==='light'||t==='dark'){document.documentElement.setAttribute('data-theme',t);}}catch(e){}",
          }}
        />
      </head>
      <body className="font-sans antialiased">{children}</body>
    </html>
  );
}
