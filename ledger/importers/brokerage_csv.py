# Standard brokerage CSV (docs/IMPORT_FORMATS.md#brokerage-csv): investment accounts. Two kinds of file, told apart by their columns:
#
#   Activity (what happened):  date, account, type, amount   + optional symbol, quantity, price, currency, description,
#                              account_type, fx_rate
#   Holdings (what you own on a date, optional): date, account, symbol, quantity, market_value
#                              + optional name, currency, book_cost, account_type, fx_rate   (symbol CASH = cash in that currency)
#
# type is one of TYPES below. amount is the cash change in the account (+ in, − out); signs are fixed from the type, so
# "buy 10 shares for 500" may be written as 500 or −500. Money you put in from outside (deposit, transfer_in, reward) counts
# as "invested"; buys, sells, fx and moves between your own accounts (internal) do not.
# Same account name across files = same account, so an account moved in-kind from broker A to broker B stays one line.
import csv
import io
import re

from . import DATE, num

NAME = 'Standard brokerage CSV'
KIND = 'brokerage'
EXT = ('.csv',)
PRIORITY = 80  # before the bank CSV: an activity file also has date/account/amount (and often description)
TYPES = {
    'deposit': 1, 'transfer_in': 1, 'reward': 1, 'dividend': 1, 'interest': 1, 'rebate': 1, 'sell': 1,   # cash comes in
    'withdrawal': -1, 'transfer_out': -1, 'fee': -1, 'tax': -1, 'buy': -1,                              # cash goes out
    'fx': 0, 'internal': 0, 'other': 0,                                                                 # sign as written
}
ACCOUNT_TYPES = ('tfsa', 'rrsp', 'fhsa', 'resp', 'rrif', 'lira', 'nonreg', 'other')
ACTIVITY = {'date', 'account', 'type', 'amount'}
HOLDINGS = {'date', 'account', 'symbol', 'quantity', 'market_value'}


def account_type(label, given=''):
    g = (given or '').strip().lower().replace('-', '').replace(' ', '')
    if g in ('taxable', 'nonregistered', 'margin', 'cash', 'personal', 'individual'):
        g = 'nonreg'
    if g in ACCOUNT_TYPES:
        return g
    m = re.search(r'tfsa|rrsp|fhsa|resp|rrif|lira', label or '', re.I)
    return m.group(0).lower() if m else 'nonreg'


def _rows(text):
    body = '\n'.join(l for l in text.lstrip('﻿').splitlines() if l.strip() and not l.lstrip().startswith('#'))
    reader = csv.DictReader(io.StringIO(body))
    reader.fieldnames = [str(f or '').strip().lower().replace(' ', '_') for f in reader.fieldnames or []]
    return reader


def detect(path, text):
    reader = _rows(text)
    cols = set(reader.fieldnames)
    if HOLDINGS <= cols:
        return True
    if not ACTIVITY <= cols:
        return False
    # A bank CSV with its own "type" column (debit/credit) must not be taken for investments: most types must be ours.
    types = [(r.get('type') or '').strip().lower() for r in reader]
    types = [x for x in types if x]
    return bool(types) and sum(x in TYPES for x in types) >= 0.8 * len(types)


def parse(path, text):
    reader = _rows(text)
    cols = set(reader.fieldnames)
    out = {}

    def acct(r):
        name = (r.get('account') or '').strip() or 'Investments'
        return out.setdefault(name, {'account': name, 'type': account_type(name, r.get('account_type')), 'activity': [], 'holdings': {}})

    if ACTIVITY <= cols:
        for r in reader:
            date, typ = (r.get('date') or '').strip(), (r.get('type') or '').strip().lower()
            amount = num(r.get('amount'))
            if not DATE.match(date) or amount is None:
                continue
            if typ not in TYPES:
                typ = 'other'
            sign = TYPES[typ]
            value = abs(amount) * sign if sign else amount
            qty = num(r.get('quantity'))
            if qty is not None and typ in ('buy', 'sell'):
                qty = abs(qty) * (1 if typ == 'buy' else -1)
            price = num(r.get('price'))
            if price is None and qty:
                price = round(abs(amount / qty), 6)
            acct(r)['activity'].append({
                'date': date, 'kind': typ, 'activity': typ, 'symbol': (r.get('symbol') or '').strip().upper(), 'quantity': qty, 'price': price,
                'value': round(value, 2), 'currency': (r.get('currency') or 'CAD').strip().upper() or 'CAD', 'fx': num(r.get('fx_rate')),
                'description': (r.get('description') or typ).strip()[:200]})
    else:
        for r in reader:
            date, sym = (r.get('date') or '').strip(), (r.get('symbol') or '').strip().upper()
            if not DATE.match(date) or not sym:
                continue
            a = acct(r)
            h = a['holdings'].setdefault(date, {'date': date, 'cash': {}, 'fx': {'CAD': 1.0}, 'positions': []})
            ccy = (r.get('currency') or 'CAD').strip().upper() or 'CAD'
            if num(r.get('fx_rate')):
                h['fx'][ccy] = num(r.get('fx_rate'))
            mv = num(r.get('market_value'))
            if sym == 'CASH':
                h['cash'][ccy] = round(h['cash'].get(ccy, 0.0) + (mv if mv is not None else num(r.get('quantity')) or 0.0), 2)
                continue
            h['positions'].append({'symbol': sym, 'name': (r.get('name') or sym).strip(), 'quantity': num(r.get('quantity')) or 0.0,
                                   'currency': ccy, 'market_value': mv, 'book_cost': num(r.get('book_cost'))})
    if not out:
        raise ValueError('err_csv_format')
    for a in out.values():
        a['holdings'] = sorted(a['holdings'].values(), key=lambda h: h['date'])
    return list(out.values())
