"""The analysis screen's indicator gauge, as a vote vector for any past session.

Same nine indicator votes the app's 매도·중립·매수 gauge shows (the tenth, R:R, belongs
to the trade plan and is left out of the key):

  RSI          30 아래 상승 또는 50~70 상승 = buy · 70 위 하락 또는 30~50 하락 = sell
  Stochastic   %K > %D and %K < 80 = buy · %K < %D and %K > 20 = sell
  MACD cross   MACD above / below its signal line
  MACD dir     MACD 3-session change up / down
  Money flow   CMF (>0 and not falling = buy, <0 and not rising = sell) while the gap
               policy allows it; otherwise OBV vs its rising/falling 20 EMA
  Divergence   live bullish only = buy, bearish only = sell (edge_lab.live.recent_divergences)
  Structure    latest confirmed swing low HL = buy, LL = sell
  20 / 50 avg  close above / below its simple average

A session's key is the vote string in that order, e.g. 'NNSSSNSSS'. Coarser keys:
  c:<buy>-<sell>   same buy and sell counts
  r:<bucket>       sell share of the decided votes (0-20, 20-40, ... 80-100%), or r:none
"""
from .stages import TickerData

NAMES = ('RSI', 'Stochastic', 'MACD 교차', 'MACD 방향', '자금 흐름', '다이버전스', '가격 구조', '20일 평균', '50일 평균')
SIDE = {1: 'B', 0: 'N', -1: 'S'}


def _held(objs, j):
    """CMF gap / volume policy at bar j (same as decision_support.analyzer)."""
    lo = max(0, j - 20)
    return any(objs[k].volume <= 0 for k in range(lo, j + 1)) or any(
        objs[k].low > objs[k - 1].high or objs[k].high < objs[k - 1].low for k in range(max(1, lo), j + 1))


class Gauge:
    def __init__(self, data: TickerData):
        from decision_support.core import swings
        self.data = data
        self.s = data.s
        self.closes = [b['close'] for b in data.bars]
        lows = [p for p in swings(data.objs) if p['status'] == 'confirmed' and p['kind'] == 'low'
                and not p['intrabar_order_unknown']]
        lows.sort(key=lambda p: p['confirmed_session'])
        self.lows = lows

    def _v(self, name, i):
        v = self.s[name][i] if 0 <= i < len(self.s[name]) else None
        return v

    def votes(self, i):
        """Vote per indicator at bar i (None when the app would show no card)."""
        v, d, out = self._v, lambda n: (None if i < 3 or v(n, i) is None or v(n, i - 3) is None
                                        else v(n, i) - v(n, i - 3)), {}
        c, dc = v('RSI', i), d('RSI')
        if c is not None and dc is not None:
            out['RSI'] = 1 if (c < 30 and dc > 0) or (50 <= c < 70 and dc > 0) else \
                -1 if (c > 70 and dc < 0) or (30 < c < 50 and dc < 0) else 0
        k, dd = v('Stochastic', i), v('D', i)
        if k is not None and dd is not None:
            out['Stochastic'] = 1 if k > dd and k < 80 else -1 if k < dd and k > 20 else 0
        m, sg = v('MACD', i), v('MACD_signal', i)
        if m is not None and sg is not None:
            out['MACD 교차'] = 1 if m > sg else -1 if m < sg else 0
        dm = d('MACD')
        if dm is not None:
            out['MACD 방향'] = 1 if dm > 0 else -1 if dm < 0 else 0
        objs = self.data.objs
        cmf, dcmf = v('CMF', i), d('CMF')
        if cmf is not None and dcmf is not None and i >= 3 and not _held(objs, i) and not _held(objs, i - 3):
            out['자금 흐름'] = 1 if cmf > 0 and dcmf >= 0 else -1 if cmf < 0 and dcmf <= 0 else 0
        else:
            o, e, de = v('OBV', i), v('OBV_ema', i), d('OBV_ema')
            if o is not None and e is not None and de is not None:
                out['자금 흐름'] = 1 if o > e and de > 0 else -1 if o < e and de < 0 else 0
        out['다이버전스'] = self.divergence(i)
        date = self.data.dates[i]
        low = None
        for p in self.lows:
            if p['confirmed_session'] < date:
                low = p
            else:
                break
        if low is not None and low['label']:
            out['가격 구조'] = 1 if low['label'] == 'HL' else -1 if low['label'] == 'LL' else 0
        last = self.closes[i]
        for n, name in ((20, '20일 평균'), (50, '50일 평균')):
            if i + 1 >= n:
                avg = sum(self.closes[i + 1 - n:i + 1]) / n
                out[name] = 1 if last > avg else -1 if last < avg else 0
        return out

    def divergence(self, i):
        from supplemental import divergence
        start = max(0, i - 90)
        window = self.data.objs[start:i + 1]
        buy = sell = False
        for name in ('RSI', 'Stochastic', 'MACD', 'CMF', 'OBV'):
            if name == 'CMF' and _held(self.data.objs, i):
                continue
            for x in divergence(window, self.s[name][start:i + 1]):
                buy |= x['vote'] == 'buy'
                sell |= x['vote'] == 'sell'
        return 1 if buy and not sell else -1 if sell and not buy else 0

    def keys(self, i):
        """The three matching keys for bar i, finest first."""
        return keys_of(self.votes(i))


def keys_of(votes):
    vec = ''.join(SIDE[votes[n]] if n in votes else '-' for n in NAMES)
    buy = sum(1 for x in votes.values() if x == 1)
    sell = sum(1 for x in votes.values() if x == -1)
    decided = buy + sell
    ratio = 'r:none' if decided == 0 else 'r:' + str(min(4, int(sell / decided * 5)))
    return ('x:' + vec, f'c:{buy}-{sell}', ratio)


RATIO_TEXT = {'r:none': '매수·매도 표 없음', 'r:0': '매도 비율 0~20%', 'r:1': '매도 비율 20~40%',
              'r:2': '매도 비율 40~60%', 'r:3': '매도 비율 60~80%', 'r:4': '매도 비율 80~100%'}
