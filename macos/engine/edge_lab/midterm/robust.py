"""P4 robustness gate: the same signal must keep its sign when the holding
period, thresholds (+-20%), entry (close vs next open) and costs (x3) change.
Also the 'suspicion' checks: share of the top-5 stocks and leave-one-year-out."""
import numpy as np

from . import lab, signals


def settings(name, P, w, cik, purchases):
    """Threshold +-20% versions for the candidates that reached this gate."""
    i0, i1 = w
    if name == 'S3':
        base = dict(min_people=3, min_value=1e5, window=30)
        alt = [dict(base, min_value=8e4, window=24), dict(base, min_value=1.2e5, window=36),
               dict(base, min_people=4)]
        return [('기준', signals.s3(P, i0, i1, purchases, cik, **base))] + \
            [(f'기준값 {k}', signals.s3(P, i0, i1, purchases, cik, **k)) for k in alt]
    if name == 'S3b':
        return [('기준', signals.s3b(P, i0, i1, purchases, cik)),
                ('창 24일', signals.s3b(P, i0, i1, purchases, cik, window=24)),
                ('창 36일', signals.s3b(P, i0, i1, purchases, cik, window=36))]
    raise SystemExit(name)


def check(name, P, w, cik, purchases):
    rows = []
    variants = settings(name, P, w, cik, purchases)
    base_ev = variants[0][1]
    ii, jj = signals.to_arrays(base_ev)
    for H in (21, 42, 63):
        for entry in ('open', 'close'):
            for cost in (0.0015, 0.0045):
                R = lab.forward_returns(P, H, cost=cost, entry=entry)
                r = lab.study(P, (ii, jj), H, w, R=R)
                rows.append(dict(setting=f'{H}일 · {"종가" if entry == "close" else "시가"} 진입 · 비용 {cost * 2:.1%}',
                                 n=r.n, ex_stock=r.excess_stock, t=r.t_stock, ex_univ=r.excess_univ, ex_spy=r.excess_spy))
    R63 = lab.forward_returns(P, 63)
    for label, ev in variants[1:]:
        a, b = signals.to_arrays(ev)
        r = lab.study(P, (a, b), 63, w, R=R63)
        rows.append(dict(setting=f'63일 · {label}', n=r.n, ex_stock=r.excess_stock, t=r.t_stock,
                         ex_univ=r.excess_univ, ex_spy=r.excess_spy))
    # suspicion checks on the base 63-day result
    univ, stock_mean, _ = lab.baselines(P, R63, w)
    keep = P.member[ii, jj] & ~np.isnan(R63[ii, jj]) & (ii >= w[0]) & (ii < w[1])
    a, b = ii[keep], jj[keep]
    ex = R63[a, b] - stock_mean[b]
    by_stock = {}
    for j, x in zip(b, ex):
        by_stock[P.tickers[j]] = by_stock.get(P.tickers[j], 0) + x
    top5 = sorted(by_stock.items(), key=lambda kv: -kv[1])[:5]
    share = sum(v for _, v in top5) / ex.sum() if ex.sum() > 0 else float('nan')
    years = P.dates[a].year
    loyo = {int(y): float(np.mean(ex[years != y])) for y in np.unique(years)}
    all_same_sign = all(np.sign(r['ex_stock']) == np.sign(rows[-len(variants) + 1]['ex_stock'] if False else rows[0]['ex_stock'])
                        for r in rows)
    return dict(rows=rows, top5=[(k, round(v, 3)) for k, v in top5], top5_share=round(float(share), 2),
                leave_one_year_out=loyo, same_sign_everywhere=bool(all_same_sign))
