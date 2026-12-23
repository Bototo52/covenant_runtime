"""Offline specification oracle. The caller supplies canonical, journal-resolved atoms.
A scope is an independent affected branch after nested observations are grouped.
Use exact fractions and split on every boundary before calling this helper.
"""
from collections import defaultdict
from fractions import Fraction as F

def debit(records):
    seen={}
    totals=defaultdict(lambda:[F(),F()])
    gains={}
    for branch,unit,amount,verified,kind,gain_id in records:
        assert isinstance(amount,F) and amount>0
        assert kind in ('hold','move')
        assert gain_id is None or kind=='move'
        # A gain ID identifies a fully matched verified recipient portion.
        # Net the source portion first. No offset is shared with other portions.
        net=amount if verified and gain_id is None else F()
        if gain_id is not None:
            assert gains.setdefault(gain_id,unit)==unit,'gain reused'
        descriptor=(branch,amount,verified,kind,gain_id)
        if unit in seen:
            assert seen[unit]==descriptor,'resolve inconsistent copies against final journal'
            continue
        seen[unit]=descriptor
        totals[branch][0]+=amount if kind=='hold' else F()
        totals[branch][1]+=net
    return sum((max(pair) for pair in totals.values()),F())

def allowed(prior,usage,limits):
    return prior+usage<min(limits)
