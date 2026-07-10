import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        // Theme-aware, driven by CSS variables (see globals.css). Channels are
        // space-separated RGB so Tailwind's /opacity modifiers keep working.
        bg: "rgb(var(--c-bg) / <alpha-value>)",
        surface: {
          DEFAULT: "rgb(var(--c-surface) / <alpha-value>)",
          2: "rgb(var(--c-surface-2) / <alpha-value>)",
          3: "rgb(var(--c-surface-3) / <alpha-value>)",
        },
        line: "rgb(var(--c-line) / <alpha-value>)",
        txt: {
          DEFAULT: "rgb(var(--c-txt) / <alpha-value>)",
          muted: "rgb(var(--c-txt-muted) / <alpha-value>)",
          faint: "rgb(var(--c-txt-faint) / <alpha-value>)",
        },
        // Bright lime for fills (buttons, dots, bars) — same in both themes.
        mint: {
          DEFAULT: "rgb(var(--c-mint) / <alpha-value>)",
          deep: "rgb(var(--c-mint-deep) / <alpha-value>)",
          ink: "rgb(var(--c-mint-ink) / <alpha-value>)",
        },
        // Readable accent for TEXT (lime in dark, deep olive-lime in light).
        accent: "rgb(var(--c-accent) / <alpha-value>)",
      },
      fontFamily: {
        display: ["var(--font-display)", "system-ui", "sans-serif"],
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
      },
      keyframes: {
        fadeUp: {
          "0%": { opacity: "0", transform: "translateY(18px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        marquee: {
          "0%": { transform: "translateX(0)" },
          "100%": { transform: "translateX(-50%)" },
        },
        pulseDot: {
          "0%,100%": { opacity: "1", transform: "scale(1)" },
          "50%": { opacity: "0.4", transform: "scale(0.75)" },
        },
        fillbar: {
          "0%": { width: "0%" },
          "100%": { width: "60%" },
        },
        floaty: {
          "0%,100%": { transform: "translateY(0)" },
          "50%": { transform: "translateY(-7px)" },
        },
      },
      animation: {
        fadeUp: "fadeUp 0.8s cubic-bezier(0.16,1,0.3,1) both",
        marquee: "marquee 40s linear infinite",
        pulseDot: "pulseDot 1.8s ease-in-out infinite",
        fillbar: "fillbar 1.4s cubic-bezier(0.16,1,0.3,1) both",
        floaty: "floaty 7s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};
export default config;
