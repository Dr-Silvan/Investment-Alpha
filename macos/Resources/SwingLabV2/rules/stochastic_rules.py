"""Shared causal Stochastic episodes; book pp.466–467.

The above-80 bearish cross is distinct from leaving the overbought region.
The discretionary first-peak condition is not inferred or backdated.
"""
import math

def stochastic_events(k_values, d_values):
    """Causal episodes. Each threshold fires once per jointly extreme episode."""
    if len(k_values) != len(d_values):
        raise ValueError('K/D length mismatch')
    oversold = overbought = None
    output = []
    previous = None
    for i, (k, d) in enumerate(zip(k_values, d_values)):
        events = []
        if k is None or d is None:
            oversold = overbought = previous = None
            output.append(events)
            continue
        if not all(math.isfinite(x) for x in (k, d)):
            raise ValueError('Nonfinite K/D')
        if k <= 20 and d <= 20:
            if oversold is None:
                oversold = {'id': i, 'fired': set()}
            overbought = None
        if k >= 80 and d >= 80:
            if overbought is None:
                overbought = {'id': i, 'fired': set()}
            oversold = None
        for episode, levels, prefix, up in (
            (oversold, (20, 30), 'RECOVER', True),
            (overbought, (80,), 'LEAVE', False),
        ):
            if episode is None:
                continue
            for level in levels:
                passed = min(k, d) > level if up else max(k, d) < level
                if passed and level not in episode['fired']:
                    events.append({'code': prefix + str(level), 'direction': 'bullish' if up else 'bearish',
                                   'episode_index': episode['id']})
                    episode['fired'].add(level)
            # A new jointly extreme visit after recovery starts a new episode.
            if up and 20 in episode['fired'] and k <= 20 and d <= 20:
                oversold = {'id': i, 'fired': set()}
            if not up and 80 in episode['fired'] and k >= 80 and d >= 80:
                overbought = {'id': i, 'fired': set()}
        if previous is not None:
            pk, pd = previous
            if pk <= pd and k > d and min(k, d) > 20:
                events.append({'code': 'CROSS_ABOVE20', 'direction': 'bullish'})
            if pk >= pd and k < d and min(k, d) >= 80:
                events.append({'code': 'CROSS_DOWN_ABOVE80', 'direction': 'bearish'})
        previous = k, d
        output.append(events)
    return output

