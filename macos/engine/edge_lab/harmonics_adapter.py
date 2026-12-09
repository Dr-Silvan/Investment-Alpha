"""Harmonics buy candidates for a replay window.

historical_replay.py does not compute Harmonics, so this rebuilds the same
first-confirmation signal the live scan uses (harmonics.timeline +
harmonic_signals.evaluate), with the same 200-bar warmup as the replay.
"""
from .events import Event


def harmonic_events(bars_by_ticker, start, end, prefix_checks=3):
    from engine import Bar
    from harmonics import timeline
    from harmonic_signals import evaluate
    out = []
    for ticker, rows in sorted(bars_by_ticker.items()):
        bars = [Bar(**b) for b in rows if b['date'] <= end]
        history = timeline(bars)
        hits = []
        for i, b in enumerate(bars):
            if b.date < start or i < 200:
                continue
            signal = evaluate(dict(status='valid', **history[i]), b.date)
            if signal['status'] == 'BUY_CANDIDATE':
                hits.append(i)
                out.append(Event(ticker, b.date, 'Harmonics', 'BUY_CANDIDATE'))
        # Causality spot checks: a truncated history must give the same state.
        step = max(1, len(hits) // prefix_checks) if hits else 1
        for i in hits[::step][:prefix_checks]:
            if timeline(bars[:i + 1])[-1] != history[i]:
                raise AssertionError(f'Harmonics look-ahead at {ticker} {bars[i].date}')
    return out
