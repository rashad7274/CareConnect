"""Demo Early Warning Score (EWS) calculation.

These are the simplified five-parameter NEWS-style thresholds already used in
vitals.html. They are a demonstration only and NOT a validated clinical score.
Keeping the calculation on the server means every page sees the same value.
"""

HIGH_RISK = 7
MEDIUM_RISK = 5


def calculate_ews(temperature, pulse, systolic, spo2, resp_rate):
    if resp_rate <= 8:
        resp = 3
    elif resp_rate <= 11:
        resp = 1
    elif resp_rate <= 20:
        resp = 0
    elif resp_rate <= 24:
        resp = 2
    else:
        resp = 3

    if spo2 <= 91:
        oxygen = 3
    elif spo2 <= 93:
        oxygen = 2
    elif spo2 <= 95:
        oxygen = 1
    else:
        oxygen = 0

    if systolic <= 90:
        bp = 3
    elif systolic <= 100:
        bp = 2
    elif systolic <= 110:
        bp = 1
    elif systolic <= 219:
        bp = 0
    else:
        bp = 3

    if pulse <= 40:
        heart = 3
    elif pulse <= 50:
        heart = 1
    elif pulse <= 90:
        heart = 0
    elif pulse <= 110:
        heart = 1
    elif pulse <= 130:
        heart = 2
    else:
        heart = 3

    if temperature <= 35:
        temp = 3
    elif temperature <= 36:
        temp = 1
    elif temperature <= 38:
        temp = 0
    elif temperature <= 39:
        temp = 1
    else:
        temp = 2

    return resp + oxygen + bp + heart + temp


def risk_level(score):
    if score >= HIGH_RISK:
        return "High"
    if score >= MEDIUM_RISK:
        return "Medium"
    return "Low"
