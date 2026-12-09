# Statement importers ("readers"). Every .py file in this folder that defines NAME, KIND, EXT, detect() and parse()
# is picked up automatically. The app tries them by PRIORITY (lower first) and uses the first whose detect() says yes.
#
# Three categories (KIND), named as in the docs:
#   KIND 'bank'      → chequing, savings and credit card statements. parse() returns a list of statements, one per account:
#                      use statement() below to build each one
#   KIND 'brokerage' → investment accounts. parse() returns a list of accounts: {account, type, activity: [...], holdings: [...]}
#   KIND 'benefits'  → company benefits (pension and employee savings plans). parse() returns a list of statement periods:
#                      {start, end, open, mine, employer, div, gain, close, plans}
#
# The exact shapes are in docs/WRITING_IMPORTERS.md. Importers never touch the database; they only turn a file into these
# dicts, so they are easy to test (see tests/test_ledger.py).
import importlib
import os
import pkgutil
import re
import shutil
import subprocess

KINDS = ('bank', 'brokerage', 'benefits')
ACCT_TYPES = ('chequing', 'savings', 'card')
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def num(s):
    # '1,234.56', '$1,234.56', '(12.00)', '-12' → float. Empty → None.
    s = str(s if s is not None else '').strip().replace(',', '').replace('$', '')
    if not s:
        return None
    neg = s.startswith('(') and s.endswith(')')
    try:
        v = float(s.strip('()'))
    except ValueError:
        return None
    return -v if neg else v


def guess_acct_type(name):
    if re.search(r'visa|master|amex|credit|card', name or '', re.I):
        return 'card'
    if re.search(r'saving', name or '', re.I):
        return 'savings'
    return 'chequing'


def statement(account, acct_type, lines, start=None, end=None, money_in=None, money_out=None, open_bal=None, close_bal=None, kind='csv', checked=None):
    # One bank or card statement in the shape the app stores.
    #   lines: [{date: 'YYYY-MM-DD', description, amount (+ money in, − money out), post_date (optional, cards)}]
    #   money_in / money_out: the totals printed on the statement, if any. When given, the lines must add up to them
    #     (to the cent) or the statement is flagged "check this" in the app. That is how a missed line gets caught.
    #   open_bal / close_bal: balance at the start / end (chequing: money in the account; card: amount owed). Needed for net worth.
    lines = sorted(({'date': l['date'], 'description': str(l['description'])[:200], 'amount': round(float(l['amount']), 2),
                     'post_date': l.get('post_date')} for l in lines), key=lambda l: l['date'])
    for l in lines:
        if not DATE.match(l['date']):
            raise ValueError('err_date_format')
    dates = [l['date'] for l in lines]
    got_in = round(sum(l['amount'] for l in lines if l['amount'] > 0), 2)
    got_out = round(-sum(l['amount'] for l in lines if l['amount'] < 0), 2)
    diff_in = None if money_in is None else round(money_in - got_in, 2)
    diff_out = None if money_out is None else round(money_out - got_out, 2)
    if checked is None:
        checked = (diff_in is None or abs(diff_in) < 0.005) and (diff_out is None or abs(diff_out) < 0.005)
    return {'kind': kind, 'account': account, 'acct_type': acct_type if acct_type in ACCT_TYPES else guess_acct_type(account),
            'start': start or (dates[0] if dates else None), 'end': end or (dates[-1] if dates else None), 'lines': lines,
            'money_in': got_in, 'money_out': got_out, 'diff_in': diff_in, 'diff_out': diff_out, 'checked': bool(checked),
            'open_bal': open_bal, 'close_bal': close_bal}


def pdftotext():
    found = shutil.which('pdftotext')
    if found:
        return found
    for p in (r'C:\Program Files\Git\mingw64\bin\pdftotext.exe', r'C:\Program Files (x86)\Git\mingw64\bin\pdftotext.exe',
              '/opt/homebrew/bin/pdftotext', '/usr/local/bin/pdftotext', '/usr/bin/pdftotext'):
        if os.path.exists(p):
            return p
    return None


def pdf_text(path):
    # Text of a PDF with pdftotext -raw (poppler). Returns '' when pdftotext is not installed.
    exe = pdftotext()
    if not exe:
        return ''
    out = subprocess.run([exe, '-raw', path, '-'], capture_output=True)
    return out.stdout.decode('utf-8', 'replace')


_loaded = None


def load():
    global _loaded
    if _loaded is None:
        mods = []
        for info in pkgutil.iter_modules([os.path.dirname(__file__)]):
            m = importlib.import_module(__name__ + '.' + info.name)
            if all(hasattr(m, k) for k in ('NAME', 'KIND', 'EXT', 'detect', 'parse')) and m.KIND in KINDS:
                mods.append(m)
        _loaded = sorted(mods, key=lambda m: (getattr(m, 'PRIORITY', 50), m.__name__))
    return _loaded


def read_text(path):
    # What detect() and parse() get: the decoded text of a CSV, or the pdftotext text of a PDF.
    if path.lower().endswith('.pdf'):
        return pdf_text(path)
    return open(path, 'rb').read().decode('utf-8-sig', 'replace')


def find(path, text):
    ext = os.path.splitext(path)[1].lower()
    for m in load():
        if ext in m.EXT:
            try:
                if m.detect(path, text):
                    return m
            except Exception:
                continue
    return None
