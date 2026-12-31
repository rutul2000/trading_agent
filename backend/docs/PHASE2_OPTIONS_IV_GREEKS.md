### Options model-derived IV and Greeks (implementation in progress)

- `GET /api/kite-cli/options/analytics/latest` enriches the latest persisted chain with separately calculated bid-, ask-, midpoint- and LTP-derived implied volatility and Greeks.
- Model: European Black-Scholes-Merton with continuously compounded annual risk-free rate and dividend yield. Defaults are explicit assumptions (6% and 0% respectively) and are overridable per request; they are not represented as verified market rates.
- Time to expiry uses ACT/365 to 15:30 Asia/Kolkata on the supplied expiry date. No exchange-holiday adjustment is made; callers must use the correct listed expiry date.
- IV is solved with bounded bisection. Prices at/below model intrinsic value, at/above the theoretical upper bound, expired contracts and prices outside the solver bracket return an unavailable reason rather than a fabricated IV.
- Greeks are per underlying unit (lot size is not present in the CLI chain): Delta, Gamma, Theta per calendar day, Vega per one volatility percentage point and Rho per one rate percentage point.
- Bid, ask, midpoint and LTP analytics are independent. Midpoint is available only when both bid and ask are present. LTP outside the current spread is flagged; it is not silently replaced by midpoint.
- Every result is model-derived, not provider-supplied. These estimates are research diagnostics, not execution quotes or trade instructions.
