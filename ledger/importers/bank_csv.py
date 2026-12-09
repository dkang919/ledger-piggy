# Standard bank CSV (docs/IMPORT_FORMATS.md#bank-csv): chequing, savings and credit card lines.
#   Required columns: date (YYYY-MM-DD), description, amount (+ money in, − money out), account
#   Optional columns: account_type (chequing | savings | card), balance (after this line), post_date (cards), currency
# One file may hold several accounts; each becomes its own statement. Lines starting with # are comments, except an optional
#   # period: 2026-11-01 2026-11-30
# which says which days the file covers (otherwise: its first to its last line). With it, "missing days" in the Statements
# tab are real gaps, not just quiet days without a purchase.
# Checks: when a balance column is there, every line must move the balance by exactly its amount (a missing line breaks
# the chain and the statement is flagged). Without balances there is nothing to check against, so it is trusted as is.
import csv
import io
import re

from . import DATE, guess_acct_type, num, statement

NAME = 'Standard bank CSV'
KIND = 'bank'
EXT = ('.csv',)
PRIORITY = 90  # generic: after any bank-specific importer
REQUIRED = {'date', 'description', 'amount', 'account'}
PERIOD = re.compile(r'^\s*#\s*period\s*:\s*(\d{4}-\d{2}-\d{2})\s*(?:to|~|,|\s)\s*(\d{4}-\d{2}-\d{2})', re.I | re.M)


def _rows(text):
    body = '\n'.join(l for l in text.lstrip('﻿').splitlines() if l.strip() and not l.lstrip().startswith('#'))
    reader = csv.DictReader(io.StringIO(body))
    reader.fieldnames = [str(f or '').strip().lower().replace(' ', '_') for f in reader.fieldnames or []]
    return reader


def detect(path, text):
    return REQUIRED <= set(_rows(text).fieldnames)


def parse(path, text):
    by_acct, skipped = {}, 0
    for r in _rows(text):
        date, amount = (r.get('date') or '').strip(), num(r.get('amount'))
        if not DATE.match(date) or amount is None:
            continue
        if (r.get('currency') or 'CAD').strip().upper() != 'CAD':
            skipped += 1  # v1 keeps bank lines in CAD only (see README "Limits")
            continue
        acct = (r.get('account') or '').strip() or 'Account'
        a = by_acct.setdefault(acct, {'type': (r.get('account_type') or '').strip().lower() or guess_acct_type(acct), 'lines': []})
        post = (r.get('post_date') or '').strip()
        a['lines'].append({'date': date, 'description': (r.get('description') or '').strip(), 'amount': amount,
                           'post_date': post if DATE.match(post) else None, 'balance': num(r.get('balance'))})
    out = []
    for acct, a in by_acct.items():
        ls = a['lines']
        if len(ls) > 1 and ls[0]['date'] > ls[-1]['date']:
            ls.reverse()  # many banks export newest first; balances only chain in date order
        open_bal = close_bal = None
        checked = True
        if ls and all(l['balance'] is not None for l in ls):
            open_bal = round(ls[0]['balance'] - ls[0]['amount'], 2)
            close_bal = ls[-1]['balance']
            if a['type'] == 'card':  # card balance = amount owed: a purchase (−) raises it
                open_bal = round(ls[0]['balance'] + ls[0]['amount'], 2)
            sign = -1 if a['type'] == 'card' else 1
            checked = all(abs(p['balance'] + sign * l['amount'] - l['balance']) < 0.005 for p, l in zip(ls, ls[1:]))
        period = PERIOD.search(text)
        start, end = period.groups() if period else (None, None)
        st = statement(acct, a['type'], ls, start=start, end=end, open_bal=open_bal, close_bal=close_bal, checked=checked)
        st['skipped'] = skipped
        out.append(st)
    if not out:
        raise ValueError('err_csv_format')
    return out
