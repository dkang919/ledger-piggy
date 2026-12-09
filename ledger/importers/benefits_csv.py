# Standard company benefits CSV (docs/IMPORT_FORMATS.md#company-benefits-csv): pension and employee savings plans.
# One row per statement period
# (quarter, month or year — periods must not overlap). Several rows with the same period and different `plan` names
# are added together and shown as a breakdown (e.g. a savings plan and a pension plan from the same employer).
#   Required: start, end, opening_value, closing_value
#   Optional: plan, my_contributions, employer_contributions, dividends, gains
# Check: opening + my + employer + dividends + gains = closing (to 2 cents), per row.
import csv
import io

from . import DATE, num

NAME = 'Standard company benefits CSV'
KIND = 'benefits'
EXT = ('.csv',)
PRIORITY = 80  # its columns are distinctive, so it can go before the bank CSV
REQUIRED = {'start', 'end', 'opening_value', 'closing_value'}
PARTS = (('mine', 'my_contributions'), ('employer', 'employer_contributions'), ('div', 'dividends'), ('gain', 'gains'))


def _rows(text):
    body = '\n'.join(l for l in text.lstrip('﻿').splitlines() if l.strip() and not l.lstrip().startswith('#'))
    reader = csv.DictReader(io.StringIO(body))
    reader.fieldnames = [str(f or '').strip().lower().replace(' ', '_') for f in reader.fieldnames or []]
    return reader


def detect(path, text):
    return REQUIRED <= set(_rows(text).fieldnames)


def parse(path, text):
    periods = {}
    for r in _rows(text):
        a, b = (r.get('start') or '').strip(), (r.get('end') or '').strip()
        if not DATE.match(a) or not DATE.match(b):
            continue
        p = periods.setdefault((a, b), {'start': a, 'end': b, 'open': 0.0, 'close': 0.0, 'mine': 0.0, 'employer': 0.0, 'div': 0.0, 'gain': 0.0,
                                        'plans': {}, 'checked': True})
        row = {k: num(r.get(col)) or 0.0 for k, col in PARTS}
        o, c = num(r.get('opening_value')) or 0.0, num(r.get('closing_value')) or 0.0
        if abs(o + sum(row.values()) - c) >= 0.02:
            p['checked'] = False
        p['open'] += o
        p['close'] += c
        for k, v in row.items():
            p[k] += v
        name = (r.get('plan') or '').strip() or 'Plan'
        p['plans'][name] = round(p['plans'].get(name, 0.0) + c, 2)
    if not periods:
        raise ValueError('err_csv_format')
    return [dict(p, **{k: round(p[k], 2) for k in ('open', 'close', 'mine', 'employer', 'div', 'gain')}) for p in periods.values()]
