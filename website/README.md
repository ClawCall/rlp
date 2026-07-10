# RLP Website

Next.js 14 landing page for Robinhood Lending Protocol. Robinhood-style black + green theme, live stats from the bot Postgres via `/api/stats`.

## Dev
```
npm install
npm run dev
```

## Env (Vercel)
- `DATABASE_URL` — same Postgres as the bot (enables live stats)
- `COLLATERAL_WHITELIST` — same list as the bot (Whitelisted Tokens count)
- `NEXT_PUBLIC_BOT_URL` — your Telegram bot link

Stats fail soft to zeros when the DB is unset/unreachable, so it deploys cleanly pre-launch.
