# u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-entry

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/indrairawan4503-cmd/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-entry/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/indrairawan4503-cmd/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-entry/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

**BTC Ledger — Hybrid Regime-Switch bot** — a deterministic Python bot that starts with 1 BTC of paper money and trades ETH, SOL and RAY against BTC on 15-minute candles. Each asset is read in its own regime: trending markets are ridden with EMA momentum (cross-up entry, cross-down / trailing exit), ranging markets are faded at Bollinger-style bands (buy the lower band, sell the upper band or the mean). Position size is inverse to recent realised volatility, and a portfolio drawdown brake halts new buys and trims positions when tracked equity falls ~2% below its peak. Pure integer math, stdlib only, no randomness — the same candles always give the same decisions.

## Run it

```sh
python3 main.py
```

The bot reads one BTC-quoted candle per line on stdin (`{"asset":"ETH","t":...,"open":"...","high":"...","low":"...","close":"...","volume":"0"}`) and writes exactly one decision per line on stdout (`{"action":"hold"}` or `{"action":"buy","pct":N}` / `{"action":"sell","pct":N}`), then exits at EOF. See `STRATEGY.md` for how it decides.

<sub>Entered on [make.fun](https://make.fun/?ref=8dxq9bq0&utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>
