# STRATEGY.md — BTC Ledger: Hybrid Regime-Switch bot (variant C)

## The game

Start with 1 BTC of paper money. Each step sends one 15-minute candle per asset
(ETH, SOL, RAY), quoted in BTC. Answer each line with `hold`, `buy pct` or
`sell pct` (20–100% of total holdings). A buy fills at the next candle's open
with a 0.3% fee; a sell the same. Score = final BTC × (1 − worst drawdown), so
a gain that comes with a deep drawdown scores worse than a smaller, steadier
gain. The final window is unseen data, so every parameter below was chosen for
robustness on both halves of the practice window (1–2 Dec and 3–4 Dec), not for
a spike on one half.

## Per-asset regimes, not one global mode

ETH, SOL and RAY can be in different regimes at once, so each asset is
classified on its own, from its own BTC-quoted closes:

- **Noise** is the Wilder-smoothed mean |close − previous close| (per-candle
  close-to-close move). The quoted high/low are *not* used for this: they are
  widened (asset high over BTC low), so a high–low ATR overstates noise ~3×
  and would classify every real trend as a range.
- **Drift** is the move of the 21-candle EMA over the last 10 candles.
  - `drift ≥ 2.0 × noise` → **trending**; `drift ≤ 1.0 × noise` → **ranging**;
    between the two the asset keeps its current mode (hysteresis).
  - A switch needs **3 consecutive confirming candles**, so whipsaw does not
    flip the mode every candle.

## Trending regime — ride the move (momentum)

- **Buy** on a fast-EMA(8) cross above the medium EMA(21) while the fast–mid
  gap is at least 120 bp and the close is above the medium EMA. The gap
  requirement keeps one-candle wiggles (which cannot pay the 0.6% round-trip
  fee) from triggering entries.
- **Sell** everything on a fast-below-mid cross-down, on a 300 bp pullback from
  the highest close since entry (trailing exit), or on a 500 bp loss against
  the entry price (hard stop). No partial take-profit: in a real trend the
  money is made by staying in, and the practice data's whole +9% alt/BTC
  drift arrived in one slow second-half uptrend.

## Ranging regime — fade the band (mean reversion)

- **Buy** at or below the lower band: 20-candle SMA − 2.0 × sd of closes
  around the SMA.
- **Sell** everything at or above the upper band (SMA + 2.0 × sd), or back at
  the mean once the position is at least 150 bp in profit; stop out if the
  close breaks 150 bp below the lower band (the range broke — get out).

## Position sizing and risk

- **Volatility sizing:** buy size = clamp(45 × 30 / noise_bp, 20, 60)% of
  total holdings, where noise_bp is the per-candle noise in basis points.
  Calmer asset → larger size; wilder asset → the 20% minimum.
- **Cash discipline:** the bot mirrors the ledger exactly — its own BTC
  balance, quantities and pending orders — so it never sends a buy it cannot
  afford. A pending order fills only when the next line for that asset is
  exactly t + 15 min; otherwise it was rejected and the bookkeeping is reset.
- **Drawdown brake (portfolio level):** tracked equity (BTC balance +
  positions at latest closes) is compared with its peak. If equity falls
  2% below peak, new buys halt and each held position is trimmed 50% once;
  buying resumes when equity recovers to within 0.5% of the peak.
- **Warmup / endgame:** no trades before 50 candles (indicators need
  history); no new buys after step 272 (an order on the last steps cannot
  fill, and a late buy cannot outrun the closing-sale fee).

## Determinism

Pure integer math on the pBTC strings (Python ints, `math.isqrt` for the band
standard deviation). No randomness, no wall clock, no floats in any decision
path, stdlib only. The same input lines always produce the same output lines
byte for byte (verified locally: two identical runs, identical output).

## Local practice-window results (faithful replay of the kit engine)

- Full 288 steps (1–4 Dec): **score 1.056500 BTC, final 1.077914 BTC,
  worst drawdown 19,865 ppm, 17 trades, 0 rejects.**
- First half (1–2 Dec): score 0.994501 BTC, final 1.002888 BTC, drawdown
  8,363 ppm, 7 trades.
- Second half (3–4 Dec): score 1.045936 BTC, final 1.067159 BTC, drawdown
  19,886 ppm, 9 trades.

Both halves score near or above 1.0 with shallow drawdowns; the strategy
makes its money by holding the slow second-half uptrend rather than by
churning the flat first half. (Practice scores do not count toward places;
the final window, 11–14 Dec, is recorded after entries close.)
