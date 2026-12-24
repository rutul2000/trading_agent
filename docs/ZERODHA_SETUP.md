# Zerodha Kite Connect setup (market data only)

This integration uses the official Kite Connect login flow and WebSocket market-data API. Broker order execution remains disabled; the dashboard continues to use the paper-trading engine.

## 1. Create a Kite Connect app

1. Sign up at https://developers.kite.trade/signup using the Zerodha account you intend to connect.
2. Select the paid Kite Connect plan. The free Personal API plan does not include live WebSocket or historical candle data.
3. Create an app named `Trading Agent`.
4. Set the redirect URL to exactly `http://127.0.0.1:8000/api/brokers/zerodha/callback`.
5. Copy the API key and API secret.

See Zerodha's current plan details at https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/how-do-i-sign-up-for-kite-connect.

## 2. Configure the backend

1. Copy `backend/.env.example` to `backend/.env`.
2. Set `ZERODHA_API_KEY` and `ZERODHA_API_SECRET`.
3. Never commit `backend/.env`, place credentials in frontend code, or share the API secret/access token in chat.
4. Start the backend from the backend directory:

   ```powershell
   cd D:\Rutuls\trading_agent\backend
   python -m uvicorn app.main:app --reload
   ```

The Kite access token is held in backend memory only. It expires at the next day's session boundary, so reconnect through Kite login after a backend restart or token expiry.

## 3. Connect from the dashboard

1. Open http://localhost:3000.
2. In **Zerodha Live Market Data**, click **Connect Zerodha**.
3. Sign in on the official Zerodha Kite page and authorize the app.
4. Zerodha redirects to the configured backend callback, which exchanges the one-time request token, loads the instrument master, and starts the market-data WebSocket.
5. Search for an instrument, select its exchange, and add it to the live watchlist.

Instrument search covers the loaded NSE, BSE, NFO, BFO, CDS, BCD and MCX instrument master. Add only the instruments you want to stream; do not subscribe to every contract at once.

## 4. Verify the connection

- `GET http://127.0.0.1:8000/api/market/status` reports broker/WebSocket status and loaded instrument count.
- `GET http://127.0.0.1:8000/docs` lists the API routes.
- Live quotes appear in the watchlist and the live chart aggregates ticks into the selected candle interval.
- Technical indicators are calculated from stored candles. Historical candles are fetched when an instrument is selected.

## Safety and data-use notes

- This integration uses the broker adapter for authentication and market data only.
- Do not add or enable live order execution as part of this setup. Paper trading remains the only execution mode.
- Access tokens and API secrets are credentials. Keep them on the backend and out of logs, browser storage, screenshots, Git commits, and chat.
- Market-data entitlements, exchange coverage, usage limits, redistribution restrictions and regulatory obligations are governed by Zerodha/exchange terms. Do not redistribute Kite data to other users.
