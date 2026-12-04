# BTC Ledger — variant C: HYBRID REGIME-SWITCH (per-asset trend / range modes).
#
# Stdlib only, pure deterministic integer math (Python ints on the pBTC strings;
# no randomness, no wall clock, no floats anywhere in decision paths).
#
# Idea: each asset (ETH/SOL/RAY, quoted in BTC) is in one of two regimes, detected
# per asset because the three can be in different regimes at once:
#   * TRENDING — the medium EMA has drifted a long way relative to one candle's
#     noise (ATR): follow momentum (buy EMA cross-up / breakout, exit on cross-down
#     or a trailing pullback, with a hard stop).
#   * RANGING — drift is small relative to noise: fade the band (buy the lower
#     Bollinger-style band, sell the upper band / the mean, stop out on a breakdown).
# A regime switch needs 2 consecutive confirming candles, so whipsaw does not flip
# the mode every candle. Position size is inverse to recent realised volatility
# (calmer -> larger, wilder -> 20% minimum) and a portfolio drawdown brake halts
# new buys and trims positions when tracked equity falls ~2% below its peak.
# Every signal must clear the 0.3% fee both ways, so entries demand a real edge
# (EMA gap / band distance), not a one-candle wiggle.
#
# Ledger mirror: the bot tracks its own BTC balance, quantities and pending orders
# exactly like the engine, so it never sends a buy it cannot afford and always
# knows whether a pending order filled (next line exactly t + 15 min) or was
# rejected (gap / last step). A buy fills at the next candle's open; a sell the
# same. Orders on the last step never fill, so no new buys are sent late.
#
# Protocol (agent-fun/btc-ledger/v1): one JSON object per line in, one decision
# per line out, flushed at once, exit at EOF. Nothing else on stdout.

import json
import math
import os
import sys

STEP_MS = 15 * 60_000
SCALE = 10 ** 12
HOLD = {"action": "hold"}
ASSETS = ("ETH", "SOL", "RAY")


def _env(name, default):
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


# --- tunable parameters (defaults are the shipped ones; env only for local tuning) ---
EMA_FAST_N = _env("C_EMA_FAST", 8)
EMA_MID_N = _env("C_EMA_MID", 21)
SMA_N = _env("C_SMA_N", 20)
ATR_N = _env("C_ATR_N", 14)
# Regime: drift of EMA-mid over 10 candles, in units of one candle's typical
# close-to-close move (noise, x100). >= TREND_ON -> trend, <= RANGE_ON -> range,
# between keeps the current mode (hysteresis). NOTE: the quoted high/low are
# widened (asset high over BTC low), so a high-low ATR overstates noise ~3x;
# noise here is mean |close - prev close|, which is what a drift must beat.
TREND_ON = _env("C_TREND_ON", 200)
RANGE_ON = _env("C_RANGE_ON", 100)
CONFIRM = _env("C_CONFIRM", 3)
# Bands: SMA +/- BAND_K * sd(closes around SMA).
BAND_K_NUM = _env("C_BAND_K_NUM", 20)
BAND_K_DEN = _env("C_BAND_K_DEN", 10)
# Momentum: buy needs fast-mid gap >= MOM_GAP_BP bp; exits on cross-down, a
# TRAIL_BP bp pullback from the peak since entry, or a STOP_BP bp loss vs entry.
MOM_GAP_BP = _env("C_MOM_GAP_BP", 120)
TRAIL_BP = _env("C_TRAIL_BP", 300)
STOP_BP = _env("C_STOP_BP", 500)
TAKE_PROFIT_BP = _env("C_TP_BP", 10000)
# Mean reversion: buy at/below lower band, sell at/above upper band or at the
# mean once in profit; stop out BREAK_BP bp below the lower band.
BREAK_BP = _env("C_BREAK_BP", 150)
MEAN_EXIT_BP = _env("C_MEAN_EXIT_BP", 150)
# Sizing: pct = clamp(BASE_SIZE * REF_VOL / noise_bp, 20, 60) of total holdings.
BASE_SIZE = _env("C_BASE_SIZE", 45)
REF_VOL_BP = _env("C_REF_VOL_BP", 30)
SIZE_MAX = _env("C_SIZE_MAX", 60)
# Drawdown brake: halt buys + trim 50% once per asset when equity < peak*(1-2%).
BRAKE_BP = _env("C_BRAKE_BP", 200)
BRAKE_RESUME_BP = _env("C_BRAKE_RESUME_BP", 50)
WARMUP = _env("C_WARMUP", 50)
NO_BUY_AFTER_STEP = _env("C_NO_BUY_AFTER_STEP", 272)


def ema_update(ema, price, n):
    """Integer EMA: ema += (price - ema) * 2 // (n + 1)."""
    if ema is None:
        return price
    return ema + (price - ema) * 2 // (n + 1)


def after_fee(x):
    return x * 9970 // 10000


def value(qty, price):
    return qty * price // SCALE


DEBUG = bool(os.environ.get("C_DEBUG"))


class Asset:
    def __init__(self):
        self.closes = []          # close per candle, ints
        self.highs = []
        self.lows = []
        self.ema_fast = None
        self.ema_mid = None
        self.ema_mid_hist = []    # ema_mid per candle
        self.prev_fast = None
        self.prev_mid = None
        self.noise = None       # Wilder-smoothed mean |close - prev close|
        self.qty = 0
        self.pending = None       # (side, t_decided, amount) amount: spend (buy) / qty (sell)
        self.entry = None         # fill open price of current position
        self.peak = None          # highest close since entry
        self.mode = None          # "trend" | "range" | None
        self.mode_votes = 0       # consecutive candles voting for the other mode
        self.brake_sold = False
        self.tp_taken = False     # take-profit partial already taken on this position

    # -- indicators, updated once per candle ---------------------------------
    def update(self, o, h, l, c):
        n = len(self.closes)
        if n:
            dc = abs(c - self.closes[-1])
            self.noise = dc if self.noise is None else (self.noise * (ATR_N - 1) + dc) // ATR_N
        self.closes.append(c)
        self.highs.append(h)
        self.lows.append(l)
        self.prev_fast, self.prev_mid = self.ema_fast, self.ema_mid
        self.ema_fast = ema_update(self.ema_fast, c, EMA_FAST_N)
        self.ema_mid = ema_update(self.ema_mid, c, EMA_MID_N)
        self.ema_mid_hist.append(self.ema_mid)
        if self.peak is not None and c > self.peak:
            self.peak = c

    def sma_sd(self):
        """(SMA, sd) of the last SMA_N closes; sd via integer sqrt. None if short."""
        if len(self.closes) < SMA_N:
            return None
        w = self.closes[-SMA_N:]
        mean = sum(w) // SMA_N
        var = sum((x - mean) * (x - mean) for x in w) // SMA_N
        return mean, math.isqrt(var)

    def regime_vote(self):
        """'trend' / 'range' / None from EMA-mid drift vs per-candle noise."""
        if self.noise is None or self.noise <= 0 or len(self.ema_mid_hist) <= 10:
            return None
        drift = abs(self.ema_mid - self.ema_mid_hist[-11])
        if drift * 100 >= TREND_ON * self.noise:
            return "trend"
        if drift * 100 <= RANGE_ON * self.noise:
            return "range"
        return None

    def refresh_mode(self):
        """Switch mode only after CONFIRM consecutive candles voting the other way."""
        vote = self.regime_vote()
        if vote is None:
            self.mode_votes = 0
            return
        if self.mode is None:
            self.mode = vote
            self.mode_votes = 0
            return
        if vote == self.mode:
            self.mode_votes = 0
            return
        self.mode_votes += 1
        if self.mode_votes >= CONFIRM:
            self.mode = vote
            self.mode_votes = 0


class Bot:
    def __init__(self):
        self.assets = {a: Asset() for a in ASSETS}
        self.btc = SCALE
        self.latest = {}          # asset -> latest close
        self.t0 = None
        self.step = 0
        self.peak_equity = SCALE
        self.brake = False

    def equity(self):
        e = self.btc
        for a, v in self.assets.items():
            if v.qty > 0 and a in self.latest:
                e += value(v.qty, self.latest[a])
        return e

    def pending_buy_spend(self):
        return sum(v.pending[2] for v in self.assets.values()
                   if v.pending is not None and v.pending[0] == "buy")

    def resolve_pending(self, asset, t, open_):
        """Fill (or reject) this asset's pending order at this candle's open."""
        v = self.assets[asset]
        if v.pending is None:
            return
        side, t_dec, amount = v.pending
        v.pending = None
        if t != t_dec + STEP_MS:
            return  # no candle next step: rejected, nothing changes
        if side == "buy":
            q = after_fee(amount) * SCALE // open_
            if q == 0:
                return
            self.btc -= amount
            v.qty += q
            v.entry = open_
            v.peak = open_
            v.tp_taken = False
        else:
            self.btc += after_fee(value(amount, open_))
            v.qty -= amount
            if v.qty <= 0:
                v.qty = 0
                v.entry = None
                v.peak = None

    def size_pct(self, v, close):
        """Volatility-based buy size: calmer -> larger, wilder -> 20% minimum."""
        if v.noise is None or v.noise <= 0 or close <= 0:
            return BASE_SIZE
        noise_bp = v.noise * 10000 // close
        if noise_bp <= 0:
            return SIZE_MAX
        pct = BASE_SIZE * REF_VOL_BP // noise_bp
        return max(20, min(SIZE_MAX, pct))

    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset, t, open_, high, low, close = (c.get("asset"), c.get("t"), c.get("open"),
                                             c.get("high"), c.get("low"), c.get("close"))
        if asset not in self.assets or type(t) is not int:
            return HOLD
        if not all(isinstance(x, str) and x.isascii() and x.isdigit()
                   for x in (open_, high, low, close)):
            return HOLD
        if max(len(open_), len(high), len(low), len(close)) > 20:
            return HOLD
        if self.t0 is None:
            self.t0 = t
        self.step = (t - self.t0) // STEP_MS
        o, h, l, k = int(open_), int(high), int(low), int(close)
        v = self.assets[asset]
        self.resolve_pending(asset, t, o)
        self.latest[asset] = k
        v.update(o, h, l, k)
        v.refresh_mode()

        # --- portfolio drawdown brake (tracked equity vs its peak) ------------
        eq = self.equity()
        if eq > self.peak_equity:
            self.peak_equity = eq
        if not self.brake and eq * 10000 < self.peak_equity * (10000 - BRAKE_BP):
            self.brake = True
        elif self.brake and eq * 10000 >= self.peak_equity * (10000 - BRAKE_RESUME_BP):
            self.brake = False
            for av in self.assets.values():
                av.brake_sold = False

        if len(v.closes) < WARMUP:
            return HOLD

        holding = v.qty > 0
        decision = self._decide_inner(v, asset, k, eq, holding)
        if DEBUG:
            gap = (v.ema_fast - v.ema_mid) * 10000 // v.ema_mid if v.ema_mid else 0
            noise_bp = v.noise * 10000 // k if v.noise else 0
            sys.stderr.write("step=%d %s mode=%s hold=%d gap_bp=%d noise_bp=%d close=%d -> %s\n"
                             % (self.step, asset, v.mode, holding, gap, noise_bp, k, decision))
        return decision

    def _decide_inner(self, v, asset, k, eq, holding):
        # --- brake: trim once per asset, never buy ----------------------------
        if self.brake and holding and not v.brake_sold:
            v.brake_sold = True
            return self._sell(v, 50, k)
        if self.brake:
            return HOLD

        # --- exits first -------------------------------------------------------
        if holding:
            exit_dec = self._exit(v, k)
            if exit_dec is not None:
                return exit_dec

        # --- entries -----------------------------------------------------------
        if holding or self.step >= NO_BUY_AFTER_STEP:
            return HOLD
        if v.mode == "trend":
            return self._trend_entry(v, k, eq)
        if v.mode == "range":
            return self._range_entry(v, k, eq)
        return HOLD

    def _buy(self, v, k, eq):
        pct = self.size_pct(v, k)
        spend = eq * pct // 100
        avail = self.btc - self.pending_buy_spend()
        while spend > avail and pct > 20:
            pct = max(20, pct - 5)
            spend = eq * pct // 100
        if spend > avail or spend <= 0:
            return HOLD
        v.pending = ("buy", self._last_t(v), spend)
        return {"action": "buy", "pct": pct}

    def _last_t(self, v):
        return self.t0 + self.step * STEP_MS

    def _sell(self, v, pct, k):
        eq = self.equity()
        want = eq * pct // 100
        q = want * SCALE // k
        if q <= 0:
            return HOLD
        q = q if q < v.qty else v.qty
        v.pending = ("sell", self._last_t(v), q)
        return {"action": "sell", "pct": pct}

    def _trend_entry(self, v, k, eq):
        # Buy a confirmed up-move: fast above mid, gap clears the fee, close above mid.
        if v.prev_fast is None or v.prev_mid is None:
            return HOLD
        gap_bp = (v.ema_fast - v.ema_mid) * 10000 // v.ema_mid if v.ema_mid else 0
        crossed_up = v.prev_fast <= v.prev_mid and v.ema_fast > v.ema_mid
        strong = gap_bp >= MOM_GAP_BP and k > v.ema_mid
        if crossed_up or strong:
            return self._buy(v, k, eq)
        return HOLD

    def _range_entry(self, v, k, eq):
        # Buy the lower band: close at/below SMA - BAND_K*sd.
        sd_pair = v.sma_sd()
        if sd_pair is None:
            return HOLD
        mean, sd = sd_pair
        lower = mean - BAND_K_NUM * sd // BAND_K_DEN
        if k <= lower:
            return self._buy(v, k, eq)
        return HOLD

    def _exit(self, v, k):
        """Exit logic for a held position; None means keep holding."""
        # Hard stop: entry - STOP_BP.
        if v.entry is not None and k * 10000 < v.entry * (10000 - STOP_BP):
            return self._sell(v, 100, k)
        # Take profit: +TAKE_PROFIT_BP vs entry -> sell half, once per position.
        if (v.entry is not None and not v.tp_taken
                and k * 10000 >= v.entry * (10000 + TAKE_PROFIT_BP)):
            v.tp_taken = True
            return self._sell(v, 50, k)
        if v.mode == "trend":
            # Cross-down or trailing pullback from the peak since entry.
            if (v.prev_fast is not None and v.prev_mid is not None
                    and v.prev_fast >= v.prev_mid and v.ema_fast < v.ema_mid):
                return self._sell(v, 100, k)
            if v.peak is not None and k * 10000 < v.peak * (10000 - TRAIL_BP):
                return self._sell(v, 100, k)
            return None
        if v.mode == "range":
            sd_pair = v.sma_sd()
            if sd_pair is None:
                return None
            mean, sd = sd_pair
            upper = mean + BAND_K_NUM * sd // BAND_K_DEN
            lower = mean - BAND_K_NUM * sd // BAND_K_DEN
            if k >= upper:
                return self._sell(v, 100, k)
            # Back at the mean with a profit: bank it.
            if k >= mean and v.entry is not None and k * 10000 >= v.entry * (10000 + MEAN_EXIT_BP):
                return self._sell(v, 100, k)
            # Breakdown below the lower band: the range broke, get out.
            if k * 10000 < lower * (10000 - BREAK_BP):
                return self._sell(v, 100, k)
            return None
        return None


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
