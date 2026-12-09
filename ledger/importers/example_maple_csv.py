# EXAMPLE importer for a bank's own CSV export. "Maple Bank" is made up; copy this file, rename it after your bank and
# change the column names and date format. Walkthrough: docs/WRITING_IMPORTERS.md. Sample: samples/maple/maple-export.csv
#
#   "Account","Transaction Date","Details","Debit","Credit","Balance"
#   "Maple Chequing 1234","03/02/2025","GROCERY MART #12","45.20","","1,954.80"
#
# Debit = money out (positive number), Credit = money in, date is MM/DD/YYYY, newest line first.
import csv
import io
import re

from . import guess_acct_type, num, statement

NAME = 'Maple Bank CSV (example)'
KIND = 'bank'
EXT = ('.csv',)
PRIORITY = 20  # bank-specific importers go before the generic ones (90)
HEADER = ['Account', 'Transaction Date', 'Details', 'Debit', 'Credit', 'Balance']


def detect(path, text):
    first = next(csv.reader(io.StringIO(text.lstrip('﻿'))), [])
    return [c.strip() for c in first] == HEADER


def parse(path, text):
    by_acct = {}
    for r in csv.DictReader(io.StringIO(text.lstrip('﻿'))):
        m = re.fullmatch(r'(\d{1,2})/(\d{1,2})/(\d{4})', (r.get('Transaction Date') or '').strip())
        if not m:
            continue
        amount = (num(r.get('Credit')) or 0.0) - (num(r.get('Debit')) or 0.0)
        by_acct.setdefault(r['Account'].strip(), []).append({
            'date': '%s-%02d-%02d' % (m.group(3), int(m.group(1)), int(m.group(2))),
            'description': r['Details'].strip(), 'amount': amount, 'balance': num(r.get('Balance'))})
    out = []
    for account, lines in by_acct.items():
        lines.reverse()  # oldest first, so the balance chain can be checked
        typ = guess_acct_type(account)
        ok = all(abs(p['balance'] + l['amount'] - l['balance']) < 0.005 for p, l in zip(lines, lines[1:]))
        out.append(statement(account, typ, lines, open_bal=round(lines[0]['balance'] - lines[0]['amount'], 2), close_bal=lines[-1]['balance'],
                             checked=ok))
    return out
