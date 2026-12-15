# BTC Quant research protocol

Scope: BTCUSDT spot and USD-M perpetual; UTC closed 12h and 4h direction, 1h entry. Research and paper only; no private credentials or order endpoints.

## Data
Collect spot and futures OHLCV independently, taker buy volume, aggregate trades, funding, open interest and depth snapshots/deltas. Record exchange and receipt timestamps. Reject missing, stale, duplicate or out-of-order data. Rebuild depth on sequence gaps. Historical depth and OI coverage must be measured; never invent missing values.

## Hypotheses
Baseline: EMA20/50 trend agreement on 12h and 4h, 1h breakout of prior 20 closed bars. Compare against objective confirmed swing breaks, liquidity sweeps and three-candle gaps, then incremental order-flow filters. Swing pivots become available only after confirmation. Taker imbalance is a proxy, not complete order flow. Compare each incremental feature against baseline; no arbitrary score interpreted as probability.

## Validation
Chronological train/validation/test splits; walk-forward with locked final holdout. Enter no earlier than next executable price after signal close. Include spread, fees, slippage, funding, latency, exchange precision and minimum notional. Resolve ambiguous intrabar stop/target conservatively or use finer data. Report trade count, net expectancy, drawdown, profit factor, turnover, exposure and uncertainty by market regime. Stress costs and missing data. Compare spot buy-and-hold and no-trade benchmarks. Paper only until separate review.

## Operational constraints
Separate service from signal_bot. No live execution in this branch. Proposed risk budget 1% aggregate, daily loss limit 2%, weekly 5%, no averaging down. These are hypotheses, not validated limits. Existing Railway deployment is in iad; verify Binance regional eligibility and connectivity without bypassing restrictions. Static outbound IP is Railway Pro feature. No secrets in public repository.

## Sources
- https://github.com/binance/binance-spot-api-docs/blob/master/web-socket-streams.md
- https://developers.binance.me/en/docs/products/caas/market-data-streams
- https://docs.railway.com/networking/static-outbound-ips
- https://escholarship.org/uc/item/4w1110bb
