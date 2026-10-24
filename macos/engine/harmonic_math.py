# This Source Code Form is subject to MPL-2.0: https://mozilla.org/MPL/2.0/
# Derived from reees/TA/76, reees/TA/85 and reees/Fibonacci/4.
# Python adaptation: explicit None/degenerate-input handling; no trading execution.
"""Pure XABCD numerical kernels, pinned to verified public Pine references."""
import math

NAMES = ('Gartley', 'Bat', 'Butterfly', 'Crab', 'Shark', 'Cypher')
F = {0.618: .6180339887498948, .382: .3819660112501052,
     .786: .7861513777574233, .886: .8866517793121622,
     1.272: 1.2720196495140689, 1.414: 1.4142135623730950,
     1.618: 1.6180339887498948, 2.618: 2.6180339887498948}
# Discrete ratio alternatives, NOT the continuous range between endpoints.
AB = ((F[.618],), (F[.382], .5), (F[.786],), (F[.382], F[.618]), (), (F[.382], F[.618]))
BC = ((F[.382], F[.886]),)*4 + ((1.13,F[1.618]),(F[1.272],F[1.414]))
CD = ((F[1.272],F[1.618]),(F[1.618],F[2.618]),(F[1.618],F[2.618]),(2.24,3.618),(F[1.618],2.24),())
AD = ((F[.786],),(F[.886],),(F[1.272],F[1.618]),(F[1.618],),(F[.886],1.13),(F[.786],))


def ratio_error(value, targets):
    return min(abs(1-value/t) for t in targets) if targets else None


def near(value, targets, pct):
    # Keep Pine's explicit upper/lower multiplication at floating boundaries.
    return any(t*(1-pct/100) <= value <= t*(1+pct/100) for t in targets)


def symmetry(points, pct=250):
    lengths = [points[i+1][0]-points[i][0] for i in range(len(points)-1)]
    if any(x <= 0 for x in lengths):
        return False
    # Pine test_sym's remaining three expressions contain na for incomplete
    # patterns; their conditions are not true. Preserve that behavior.
    if len(lengths) == 3:
        return True
    return all(sum(lengths[:i]+lengths[i+1:])/3*(1-pct/100) <= x <=
               sum(lengths[:i]+lengths[i+1:])/3*(1+pct/100) for i,x in enumerate(lengths))


def valid_types(points, pct=15, asym=250):
    if len(points) not in (4,5) or not symmetry(points,asym):
        return []
    if any(not math.isfinite(y) or y <= 0 for _,y in points):
        return []
    x,a,b,c = [p[1] for p in points[:4]]
    xa,ab,bc = abs(a-x),abs(a-b),abs(c-b)
    if min(xa,ab,bc) == 0:
        return []
    result=[]
    for i in range(6):
        ok = ab/xa < 1 if i==4 else near(ab/xa,AB[i],pct)
        ok = ok and near(bc/ab,BC[i],pct)
        if ok and len(points)==5:
            d=points[4][1]
            if i==5:
                ok = c!=x and near(abs(c-d)/abs(c-x),AD[i],pct)
            else:
                ok = near(abs(c-d)/bc,CD[i],pct) and near(abs(a-d)/xa,AD[i],pct)
        if ok: result.append(i+1)
    return result


def prz(tp, points):
    x,a,b,c=[p[1] for p in points[:4]];bc=c-b;xa=a-x
    if tp==6:return [None,None,c-F[.786]*(c-x),None]
    bc_targets=CD[tp-1];xa_targets=AD[tp-1]
    return [c-bc_targets[0]*bc,c-bc_targets[1]*bc,a-xa_targets[0]*xa,
            a-xa_targets[1]*xa if len(xa_targets)>1 else None]


def closest(levels):
    values=sorted(x for x in levels if x is not None)
    if not values:return None
    if len(values)==1:return values[0],values[0]
    # Python min keeps the first pair for equal distance, as Pine strict <.
    return min(zip(values,values[1:]),key=lambda pair:pair[1]-pair[0])


def score(tp, points):
    """Return ratio errors and PRZ score using original default weights 4/2/3."""
    x,a,b,c=[p[1] for p in points[:4]];xa=abs(a-x);ab=abs(a-b)
    if min(xa,ab)==0:return None
    errors=[ratio_error(ab/xa,AB[tp-1]),ratio_error(abs(c-b)/ab,BC[tp-1])]
    levels=prz(tp,points);lo,hi=closest(levels);prz_score=1-(hi-lo)/xa
    e_d=None
    if len(points)==5:
        d=points[4][1]
        errors.append(ratio_error(abs(c-d)/abs(c-b),CD[tp-1]) if c!=b else None)
        denom=abs(c-x) if tp==6 else xa
        if denom==0:return None
        errors.append(ratio_error(abs(c-d)/denom if tp==6 else abs(a-d)/denom,AD[tp-1]))
        e_d=min(abs(lo-d),abs(hi-d))/xa
    errors=[e for e in errors if e is not None]
    avg=sum(errors)/len(errors)
    numerator=(1-avg)*4;denominator=4
    if tp!=6:numerator+=prz_score*2;denominator+=2
    if e_d is not None:numerator+=(1-e_d)*3;denominator+=3
    return dict(score=numerator/denominator,ratio_error=avg,prz_score=prz_score,
                d_error=e_d,prz_levels=levels,prz_low=min(v for v in levels if v is not None),
                prz_high=max(v for v in levels if v is not None),confluent_low=lo,confluent_high=hi)
