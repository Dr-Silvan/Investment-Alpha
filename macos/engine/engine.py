"""Default-settings port of Zeiierman Dynamic Swing AVWAP (CC BY-NC-SA 4.0).
Original author: Zeiierman. https://creativecommons.org/licenses/by-nc-sa/4.0/
Research only: emits indicator states, never orders or trading alerts.
"""
from dataclasses import dataclass, asdict
from datetime import date
import math

@dataclass(frozen=True)
class Bar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float

@dataclass(frozen=True)
class State:
    date: str
    close: float
    volume: float
    vwap: float | None
    direction: int
    changed: bool
    anchor_date: str | None
    anchor_price: float | None
    anchor_label: str
    ph: float
    pl: float
    ph_index: int
    pl_index: int
    p_state: float
    volume_state: float
    prev: float | None

def calculate(bars: list[Bar], period: int = 50, base_apt: float = 20,
              use_adapt: bool = False) -> list[State]:
    if use_adapt:
        raise ValueError('ATR adaptation is not implemented; agreed default is False')
    if period < 2 or not math.isfinite(base_apt) or base_apt < 1:
        raise ValueError('Invalid indicator settings')
    previous_date = None
    for b in bars:
        d = date.fromisoformat(b.date)
        if previous_date is not None and d <= previous_date:
            raise ValueError('Bars must have unique ascending dates')
        if not all(math.isfinite(x) for x in (b.open,b.high,b.low,b.close,b.volume)):
            raise ValueError('Non-finite OHLCV')
        if b.volume < 0 or b.low <= 0 or not b.low <= min(b.open,b.close) <= max(b.open,b.close) <= b.high:
            raise ValueError('Invalid OHLCV')
        previous_date = d
    if not bars:
        return []
    # Pine math.round is nearest integer with ties up (positive APT only).
    apt = math.floor(max(5, min(300, base_apt)) + .5)
    alpha = 1 - math.exp(-math.log(2) / apt)
    def pxv(b):
        return ((b.high + b.low + b.close) / 3) * b.volume
    p, vol = pxv(bars[0]), bars[0].volume
    ph = pl = None
    ph_i = pl_i = 0
    prev = None
    direction_before = None
    anchor_date = anchor_price = None
    label = ''
    result = []
    for i, b in enumerate(bars):
        old_ph, old_pl = ph, pl
        window = bars[max(0,i-period+1):i+1]
        # Latest equal extreme wins; explicitly validate this against Pine fixtures.
        if b.high == max(x.high for x in window):
            ph, ph_i = b.high, i
        if b.low == min(x.low for x in window):
            pl, pl_i = b.low, i
        direction = 1 if ph_i > pl_i else -1
        changed = direction_before is not None and direction != direction_before
        if changed:
            x, y = (pl_i,pl) if direction > 0 else (ph_i,ph)
            label = ''
            if prev is not None:
                if direction > 0:
                    label = 'LL' if pl < prev else 'HL' if pl > prev else ''
                else:
                    label = 'LH' if ph < prev else 'HH' if ph > prev else ''
            prev = old_ph if direction > 0 else old_pl
            anchor_date, anchor_price = bars[x].date, y
            p, vol = y * bars[x].volume, bars[x].volume
            # Original loop includes the anchor bar after seeding with extreme price.
            for j in range(x,i+1):
                p = (1-alpha)*p + alpha*pxv(bars[j])
                vol = (1-alpha)*vol + alpha*bars[j].volume
        else:
            p = (1-alpha)*p + alpha*pxv(b)
            vol = (1-alpha)*vol + alpha*b.volume
        result.append(State(b.date,b.close,b.volume,p/vol if vol > 0 else None,
                            direction,changed,anchor_date,anchor_price,label,
                            ph,pl,ph_i,pl_i,p,vol,prev))
        direction_before = direction
    return result

if __name__ == '__main__':
    import argparse,json
    from pathlib import Path
    parser=argparse.ArgumentParser(description='Calculate indicator states only (no orders)')
    parser.add_argument('input',type=Path,help='JSON array of date/open/high/low/close/volume bars')
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    states=calculate([Bar(**b) for b in json.loads(args.input.read_text())])
    args.output.write_text(json.dumps([asdict(s) for s in states],indent=2,allow_nan=False))
    print(f'Calculated {len(states)} daily states; Pine parity is not yet certified.')
