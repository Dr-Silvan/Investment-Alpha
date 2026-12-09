"""One entry rule for every strategy and every baseline: next session's open."""
import math


def forward_return(bars, i, horizon, cost_bps=10):
    """Signal on bar i (known at its close). Buy bar i+1 open, sell bar i+1+horizon close.

    Costs are charged on both sides. Returns None when the window is not complete
    or prices are unusable, so unfinished trades are never counted.
    """
    entry, exit_ = i + 1, i + 1 + horizon
    if i < 0 or exit_ >= len(bars):
        return None
    buy, sell = bars[entry]['open'], bars[exit_]['close']
    if not (isinstance(buy, (int, float)) and isinstance(sell, (int, float))
            and math.isfinite(buy) and math.isfinite(sell) and buy > 0 and sell > 0):
        return None
    cost = cost_bps / 10000
    return sell * (1 - cost) / (buy * (1 + cost)) - 1


def excursions(bars, i, horizon, cost_bps=10):
    """Max gain and max loss over the holding window, relative to the cost-adjusted entry."""
    entry, exit_ = i + 1, i + 1 + horizon
    if i < 0 or exit_ >= len(bars):
        return None
    price = bars[entry]['open'] * (1 + cost_bps / 10000)
    window = bars[entry:exit_ + 1]
    return (max(b['high'] for b in window) / price - 1,
            min(b['low'] for b in window) / price - 1)
