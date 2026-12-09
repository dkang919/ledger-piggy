# 가계부 꿀꿀이 (Ledger Piggy): a local personal finance app. One Python file serves the screen (web/index.html) and a DuckDB file.
# Run: python ledger/app.py  →  http://localhost:8787  (only this computer can open it)
#   Every time the app opens, it reads new PDF/CSV files under statements/ (subfolders too) with the importers in
#   ledger/importers/ (docs/WRITING_IMPORTERS.md). Files uploaded from the screen are saved there as well.
# Why local: bank data stays on this PC, and queries take milliseconds. Statements are parsed by code, not by AI,
#   and checked against the totals printed on them.
import base64
import bisect
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import duckdb

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auth  # noqa: E402
import importers  # noqa: E402
from rules import (CITIES, GENERIC, IGNORE, KEYWORDS, PROV, guess_area, is_cash, kind_of, merchant_of,  # noqa: E402,F401
                   my_rules, name_key, rent_month, rule_area)
import portfolio  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATEMENTS = os.environ.get('LEDGER_STATEMENTS') or os.path.join(ROOT, 'statements')
DATA = os.environ.get('LEDGER_DATA') or os.path.join(ROOT, 'data')
INDEX = os.path.join(ROOT, 'web', 'index.html')
PORT = int(os.environ.get('LEDGER_PORT', '8787'))

CATEGORIES = [
    ('food', '식생활', 'Food', 'expense'), ('home', '주거/생활', 'Home & Living', 'expense'), ('transport', '이동', 'Transport', 'expense'),
    ('leisure', '여가', 'Leisure', 'expense'), ('growth', '교육/자기계발', 'Learning', 'expense'), ('irregular', '비정기 지출', 'Irregular', 'expense'),
    ('cash', '현금', 'Cash', 'expense'), ('other', '기타', 'Other', 'expense'), ('income', '수입', 'Income', 'income')]
DEFAULT_SETTINGS = {
    'language': os.environ.get('LEDGER_LANG', 'en'), 'default_currency': 'CAD', 'monthly_savings_goal': '0', 'payment_methods': 'Debit,Credit,Cash',
    'ai_note': '', 'rent_cash': '', 'rent_amount': '', 'friend_etransfer_max': '', 'rent_from': ''}  # personal values live only in data/settings.json
TRANSFER_KINDS = ('payment_to_card', 'transfer')
DUP_DAYS, DUP_SLACK = 2, 3

db = None


# ---------------------------------------------------------------- DB
def connect():
    global db
    os.makedirs(DATA, exist_ok=True)
    db = duckdb.connect(os.path.join(DATA, 'ledger.duckdb'))
    db.execute("""
      CREATE TABLE IF NOT EXISTS statements (id VARCHAR PRIMARY KEY, file VARCHAR, md5 VARCHAR, kind VARCHAR, account VARCHAR, acct_type VARCHAR,
        start VARCHAR, "end" VARCHAR, money_in DOUBLE, money_out DOUBLE, diff_in DOUBLE, diff_out DOUBLE, checked BOOLEAN,
        status VARCHAR, error VARCHAR, added TIMESTAMP, open_bal DOUBLE, close_bal DOUBLE, importer VARCHAR);
      CREATE TABLE IF NOT EXISTS lines (id VARCHAR PRIMARY KEY, statement VARCHAR, account VARCHAR, acct_type VARCHAR, date VARCHAR,
        description VARCHAR, merchant VARCHAR, amount DOUBLE, kind VARCHAR, area VARCHAR, status VARCHAR, tx_id VARCHAR, post_date VARCHAR);
      CREATE TABLE IF NOT EXISTS transactions (id VARCHAR PRIMARY KEY, date VARCHAR, type VARCHAR, merchant VARCHAR, total DOUBLE, tax DOUBLE,
        currency VARCHAR, payment VARCHAR, source VARCHAR, status VARCHAR, note VARCHAR, created_at TIMESTAMP, manual BOOLEAN DEFAULT false);
      CREATE TABLE IF NOT EXISTS items (id VARCHAR PRIMARY KEY, tx_id VARCHAR, date VARCHAR, type VARCHAR, name VARCHAR, qty DOUBLE, amount DOUBLE, area VARCHAR);
      CREATE TABLE IF NOT EXISTS settings (key VARCHAR PRIMARY KEY, value VARCHAR);
      CREATE TABLE IF NOT EXISTS inv_files (md5 VARCHAR PRIMARY KEY, file VARCHAR, kind VARCHAR, account VARCHAR, added TIMESTAMP);
      CREATE TABLE IF NOT EXISTS inv_accounts (account VARCHAR PRIMARY KEY, type VARCHAR);
      CREATE TABLE IF NOT EXISTS inv_activity (id VARCHAR PRIMARY KEY, account VARCHAR, label VARCHAR, date VARCHAR, activity VARCHAR, kind VARCHAR,
        symbol VARCHAR, quantity DOUBLE, price DOUBLE, value DOUBLE, currency VARCHAR, fx DOUBLE, description VARCHAR);
      CREATE TABLE IF NOT EXISTS plan_files (md5 VARCHAR PRIMARY KEY, file VARCHAR, added TIMESTAMP);
      CREATE TABLE IF NOT EXISTS plan_periods (start VARCHAR, "end" VARCHAR, open DOUBLE, mine DOUBLE, employer DOUBLE, div DOUBLE, gain DOUBLE,
        close DOUBLE, plans VARCHAR, checked BOOLEAN, file VARCHAR, PRIMARY KEY (start, "end"));
      CREATE TABLE IF NOT EXISTS prices (symbol VARCHAR, date VARCHAR, close DOUBLE, PRIMARY KEY (symbol, date));
      CREATE TABLE IF NOT EXISTS fx (date VARCHAR PRIMARY KEY, rate DOUBLE);
      CREATE TABLE IF NOT EXISTS inv_snapshots (id VARCHAR PRIMARY KEY, account VARCHAR, label VARCHAR, date VARCHAR, total_cad DOUBLE, book_cad DOUBLE,
        unrealized_cad DOUBLE, trailing12 DOUBLE, fx_usd DOUBLE, cash VARCHAR, positions VARCHAR);
    """)
    have = {r[0]: r[1] for r in db.execute('SELECT key, value FROM settings').fetchall()}
    saved = {}
    if os.path.exists(os.path.join(DATA, 'settings.json')):
        try:
            saved = json.load(open(os.path.join(DATA, 'settings.json'), encoding='utf-8'))
        except ValueError:
            saved = {}
    for k, v in dict(DEFAULT_SETTINGS, **saved).items():
        if not have.get(k):  # 비어 있거나 없는 값만 채운다 (DB 값이 먼저)
            db.execute('INSERT OR REPLACE INTO settings VALUES (?, ?)', [k, str(v)])
    keep_settings()
    # Manual categories: each transaction can be marked "set by me", each merchant (name key) can have my category, and changes are logged.
    #   Priority: my merchant rule > rent / e-Transfer rules > merchant memory > built-in keywords. Auto rules never touch manual ones.
    db.execute('CREATE TABLE IF NOT EXISTS overrides (key VARCHAR PRIMARY KEY, name VARCHAR, area VARCHAR, updated TIMESTAMP)')
    db.execute('CREATE TABLE IF NOT EXISTS category_log (ts TIMESTAMP, tx_id VARCHAR, merchant VARCHAR, old VARCHAR, new VARCHAR, how VARCHAR)')
    if not db.execute('SELECT count(*) FROM overrides').fetchone()[0] and os.path.exists(os.path.join(DATA, 'overrides.json')):
        try:
            for k, v in json.load(open(os.path.join(DATA, 'overrides.json'), encoding='utf-8')).items():
                db.execute('INSERT INTO overrides VALUES (?, ?, ?, ?)', [k, v.get('name', ''), v['area'], dt.datetime.now()])
        except (ValueError, KeyError):
            pass


ST_COLS = 'id, file, md5, kind, account, acct_type, start, "end", money_in, money_out, diff_in, diff_out, checked, status, error, added'


def rows(sql, params=None):
    cur = db.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def settings():
    return {r['key']: r['value'] for r in rows('SELECT key, value FROM settings')}


def uid():
    return str(uuid.uuid4())


def r2(x):
    return round(x + 0.0, 2)


def day(s):
    return dt.date.fromisoformat(s)


def gap(a, b):
    return abs((day(a) - day(b)).days)


def memory():
    # 지출 거래에서 배운다: 상호의 최근 3건이 모두 한 카테고리면 그 카테고리, 품목 이름이 같으면 마지막 카테고리.
    by_tx = {}
    for r in rows("SELECT i.tx_id, i.area, t.merchant, t.created_at FROM items i JOIN transactions t ON t.id = i.tx_id "
                  "WHERE t.type = 'expense' ORDER BY t.created_at, t.date"):
        e = by_tx.setdefault(r['tx_id'], {'m': r['merchant'], 'areas': set()})
        e['areas'].add(r['area'])
    hist = {}
    for e in by_tx.values():
        hist.setdefault(name_key(e['m']), []).append(next(iter(e['areas'])) if len(e['areas']) == 1 else None)
    return {k: v[-3:][0] for k, v in hist.items() if k and v[-3:][0] and all(a == v[-3:][0] for a in v[-3:])}


def payment_for(acct_type, s):
    methods = [m.strip() for m in (s.get('payment_methods') or '').split(',') if m.strip()]
    pat = r'credit|visa|master' if acct_type == 'card' else r'debit|chequing|checking'
    return next((m for m in methods if re.search(pat, m, re.I)), 'Credit' if acct_type == 'card' else 'Debit')


# ---------------------------------------------------------------- 거래 만들기
def write_tx(line, area, s, rules, merchant=None, parts=None, ttype=None):
    income = (ttype or ('income' if area == 'income' else 'expense')) == 'income'
    total = line['amount'] if income else -line['amount']
    tid = uid()
    name = merchant or line['merchant']
    db.execute('INSERT INTO transactions (id, date, type, merchant, total, tax, currency, payment, source, status, note, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
               [tid, line['date'], 'income' if income else 'expense', name, r2(total), 0.0, 'CAD', payment_for(line['acct_type'], s),
                'bank', 'verified', line['description'], dt.datetime.now()])
    if parts is None:
        rc = rules['rent_cash']
        if area == 'home' and rc and is_cash(line) and total > rc['amount'] + 0.005:
            parts = [('home', rc['amount']), ('cash', r2(total - rc['amount']))]
        else:
            parts = [(area, total)]
    for a, amt in parts:
        db.execute('INSERT INTO items VALUES (?,?,?,?,?,?,?,?)', [uid(), tid, line['date'], 'income' if income else 'expense', name, 1.0, r2(amt), a])
    db.execute("UPDATE lines SET status = 'imported', tx_id = ?, area = ? WHERE id = ?", [tid, area, line['id']])
    return tid


def drop_tx(tx_ids):
    for t in [t for t in tx_ids if t]:
        db.execute('DELETE FROM items WHERE tx_id = ?', [t])
        db.execute('DELETE FROM transactions WHERE id = ?', [t])


# ---------------------------------------------------------------- reading statements
def md5_of(data):
    return hashlib.md5(data).hexdigest()


def rel(path):
    try:
        return os.path.relpath(path, ROOT)
    except ValueError:  # another drive on Windows
        return path


def add_statement(parsed, path, md5, sid=None, importer=''):
    # Store the lines. A line that another statement of the same account already has becomes 'duplicate'.
    # Lines whose category is known (rules, memory, keywords) become transactions right away; the rest wait in "To review".
    sid = sid or uid()
    db.execute('DELETE FROM statements WHERE id = ?', [sid])
    db.execute('INSERT INTO statements (' + ST_COLS + ') VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
               [sid, rel(path), md5, parsed['kind'], parsed['account'], parsed['acct_type'], parsed['start'], parsed['end'],
                parsed['money_in'], parsed['money_out'], parsed['diff_in'], parsed['diff_out'], parsed['checked'], 'imported', '', dt.datetime.now()])
    db.execute('UPDATE statements SET open_bal = ?, close_bal = ?, importer = ? WHERE id = ?', [parsed.get('open_bal'), parsed.get('close_bal'), importer, sid])
    # Overlap: another statement of the same account, same amount, dates within 2 days, inside that statement's period (±3 days),
    # matched one-to-one. Only statements whose periods overlap by more than two days are compared, so next month's statement
    # (sharing one boundary day) does not swallow a repeated amount such as a transit fare.
    pool = {}
    # TRY_CAST: a file that failed to read is kept as a row with empty dates, and DuckDB may test this condition on it
    # before the join drops it (a plain cast would then stop every later import).
    for r in rows('SELECT l.id, l.date, l.amount, s.start, s."end" FROM lines l JOIN statements s ON s.id = l.statement '
                  "WHERE l.status <> 'duplicate' AND l.account = ? AND l.statement <> ? AND s.status = 'imported' "
                  "AND date_diff('day', greatest(TRY_CAST(s.start AS DATE), ?::DATE), least(TRY_CAST(s.\"end\" AS DATE), ?::DATE)) >= 2",
                  [parsed['account'], sid, parsed['start'], parsed['end']]):
        pool.setdefault(round(r['amount'], 2), []).append(r)
    used = set()
    s = settings()
    rules = my_rules(s)
    taken = {rent_month(r['date']) for r in rows("SELECT date, kind, description FROM lines WHERE area = 'home' AND status <> 'duplicate'") if is_cash(r)}
    mem = memory()
    ov = overrides()
    out = {'lines': 0, 'overlap': 0, 'auto': 0}
    for l in sorted(parsed['lines'], key=lambda x: x['date']):
        line = {'id': uid(), 'statement': sid, 'account': parsed['account'], 'acct_type': parsed['acct_type'], 'date': l['date'],
                'description': l['description'][:200], 'merchant': merchant_of(l['description']), 'amount': l['amount']}
        line['kind'] = kind_of(line['description'], line['amount'], parsed['acct_type'])
        hit = next((p for p in pool.get(round(line['amount'], 2), []) if p['id'] not in used and gap(p['date'], line['date']) <= DUP_DAYS
                    and (p['start'] <= line['date'] or gap(p['start'], line['date']) <= DUP_SLACK)
                    and (line['date'] <= p['end'] or gap(p['end'], line['date']) <= DUP_SLACK)), None)
        status = 'duplicate' if hit else 'new'
        if hit:
            used.add(hit['id'])
            out['overlap'] += 1
        area = guess_area(line, rules, taken, mem, ov) if status == 'new' else None
        if area == IGNORE:  # 내가 '지출에서 빼기'로 정한 가게 (내 돈 이동 등)
            status, area = 'ignored', None
        if status == 'new' and line['kind'] in TRANSFER_KINDS:
            # 내 계좌 간 이체와 카드 대금은 뺀다. 단 집세 금액이면 계좌 이체로 보여도 집세다.
            if area == 'home':
                line['kind'] = 'bill_payment'
            else:
                status, area = 'ignored', None
        db.execute('INSERT INTO lines (id, statement, account, acct_type, date, description, merchant, amount, kind, area, status, tx_id, post_date) '
                   'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   [line['id'], sid, line['account'], line['acct_type'], line['date'], line['description'], line['merchant'], line['amount'],
                    line['kind'], area or ('income' if line['amount'] > 0 else 'other'), status, '', l.get('post_date')])
        out['lines'] += 1
        if area:
            write_tx(line, area, s, rules)
            out['auto'] += 1
    return sid, out


def summary(st, extra=None):
    return dict({'account': st['account'], 'start': st['start'], 'end': st['end'], 'money_in': st['money_in'], 'money_out': st['money_out'],
                 'diff_in': st['diff_in'], 'diff_out': st['diff_out'], 'checked': bool(st['checked']), 'csv': st['kind'] == 'csv'}, **(extra or {}))


def read_file(path):
    # → (importer, parsed, error). Only reads the file; nothing is written to the database here.
    text = importers.read_text(path)
    if path.lower().endswith('.pdf') and not text.strip():
        return None, None, ('err_no_pdftotext' if not importers.pdftotext() else 'err_not_statement')
    imp = importers.find(path, text)
    if not imp:
        return None, None, 'err_unknown_format'
    try:
        return imp, imp.parse(path, text), None
    except Exception as e:  # a file that fails stays visible in the Statements tab with the reason
        msg = str(e)
        return imp, None, msg if re.fullmatch(r'err_\w+', msg) else ('err_parse: %s: %s' % (type(e).__name__, msg))[:200]


def store(path, md5, imp, parsed, err, sid=None):
    # Returns [(statement id, result)] for bank files (one per account) and [] for investment and plan files.
    if err:
        sid = sid or uid()
        db.execute('DELETE FROM statements WHERE id = ?', [sid])
        db.execute('INSERT INTO statements (' + ST_COLS + ') VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   [sid, rel(path), md5, os.path.splitext(path)[1][1:].lower(), '', '', '', '', 0, 0, None, None, False, 'error', err[:200],
                    dt.datetime.now()])
        db.execute('UPDATE statements SET importer = ? WHERE id = ?', [imp.NAME if imp else '', sid])
        return [(sid, None)]
    if imp.KIND == 'brokerage':
        ingest_invest(path, parsed, md5)
        return []
    if imp.KIND == 'benefits':
        ingest_plan(path, parsed, md5)
        return []
    return [add_statement(p, path, md5, sid if len(parsed) == 1 else None, imp.NAME) for p in sorted(parsed, key=lambda p: p['start'] or '')]


def known_files():
    return {r['md5'] for r in rows('SELECT md5 FROM statements UNION ALL SELECT md5 FROM inv_files UNION ALL SELECT md5 FROM plan_files')}


def ingest_file(path, sid=None):
    # One file (an upload, or a statement read again). A file already read (same content fingerprint) is skipped.
    md5 = md5_of(open(path, 'rb').read())
    if not sid and md5 in known_files():
        return []
    return store(path, md5, *read_file(path), sid=sid)


FX_FALLBACK = 1.37  # USD/CAD used only when no rate is known at all (no fx_rate in the file and no downloaded rates yet)


def nearest_fx(date):
    r = rows('SELECT rate FROM fx ORDER BY abs(date_diff(\'day\', date::DATE, ?::DATE)) LIMIT 1', [date])
    if r:
        return r[0]['rate']
    r = rows('SELECT fx FROM inv_activity WHERE fx IS NOT NULL ORDER BY abs(date_diff(\'day\', date::DATE, ?::DATE)) LIMIT 1', [date])
    return r[0]['fx'] if r else None


def ingest_invest(path, accounts, md5):
    # Brokerage files. Activity files downloaded on different days overlap, so identical rows are counted and skipped.
    for a in accounts:
        name = a['account']
        db.execute('INSERT OR REPLACE INTO inv_accounts VALUES (?, ?)', [name, a.get('type') or 'nonreg'])
        key = lambda r: (r['date'], r['kind'], r['symbol'] or '', round(r['value'] or 0, 2), round(r['quantity'] or 0, 6))
        have = {}
        for r in rows('SELECT date, kind, symbol, value, quantity FROM inv_activity WHERE account = ?', [name]):
            have[key(r)] = have.get(key(r), 0) + 1
        for r in a.get('activity') or []:
            if have.get(key(r), 0) > 0:
                have[key(r)] -= 1
                continue
            db.execute('INSERT INTO inv_activity VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       [uid(), name, name, r['date'], r.get('activity') or r['kind'], r['kind'], r.get('symbol') or '', r.get('quantity'), r.get('price'),
                        r['value'], r.get('currency') or 'CAD', r.get('fx'), r.get('description') or ''])
        for h in a.get('holdings') or []:
            given = h['fx'].get('USD')
            rate = given or nearest_fx(h['date']) or FX_FALLBACK
            cad = lambda v, c: (v or 0.0) * (rate if c == 'USD' else 1.0)
            pos = [dict(p, market_value=p['market_value'] or 0.0) for p in h['positions']]
            with_book = [p for p in pos if p.get('book_cost') is not None]
            total = sum(cad(p['market_value'], p['currency']) for p in pos) + sum(cad(v, c) for c, v in h['cash'].items())
            book = sum(cad(p['book_cost'], p['currency']) for p in with_book)
            unreal = sum(cad(p['market_value'], p['currency']) - cad(p['book_cost'], p['currency']) for p in with_book)
            db.execute('DELETE FROM inv_snapshots WHERE account = ? AND date = ?', [name, h['date']])
            db.execute('INSERT INTO inv_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                       [uid(), name, name, h['date'], r2(total), r2(book) if with_book else None, r2(unreal) if with_book else None, h.get('trailing12'),
                        given, json.dumps(h['cash']), json.dumps(pos)])
    db.execute('INSERT INTO inv_files VALUES (?,?,?,?,?)', [md5, rel(path), 'invest', ','.join(a['account'] for a in accounts)[:200], dt.datetime.now()])


def ingest_plan(path, periods, md5):
    # Company benefits periods (pension, employee savings plans). The same period read again (a newer copy of the statement) replaces the old one.
    for p in periods:
        db.execute('INSERT OR REPLACE INTO plan_periods VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                   [p['start'], p['end'], p['open'], p['mine'], p['employer'], p['div'], p['gain'], p['close'],
                    json.dumps(p.get('plans') or {}, ensure_ascii=False), bool(p.get('checked', True)), rel(path)])
    db.execute('INSERT INTO plan_files VALUES (?,?,?)', [md5, rel(path), dt.datetime.now()])


QUARTER_END = {'01-01': '03-31', '04-01': '06-30', '07-01': '09-30', '10-01': '12-31'}


def plan_data():
    # Company plans by period: value, my contributions, employer contributions, dividends, gains. Labels: 2025-Q1 for a
    # calendar quarter, 2025-03 for a month, 2025-01~2025-12 otherwise.
    ps = rows('SELECT * FROM plan_periods ORDER BY "end", start')
    if not ps:
        return None
    out = []
    for r in ps:
        a, b = r['start'], r['end']
        if a[:4] == b[:4] and QUARTER_END.get(a[5:]) == b[5:]:
            label = '%s-Q%d' % (a[:4], (int(a[5:7]) - 1) // 3 + 1)
        else:
            label = b[:7] if a[:7] == b[:7] else a[:7] + '~' + b[:7]
        out.append({'q': label, 'start': a, 'end': b, 'open': r2(r['open']), 'close': r2(r['close']), 'mine': r2(r['mine']), 'employer': r2(r['employer']),
                    'div': r2(r['div']), 'gain': r2(r['gain']), 'plans': json.loads(r['plans'] or '{}'), 'ror': {}, 'checked': r['checked']})
    gaps = [q['q'] for p, q in zip(out, out[1:]) if abs(q['open'] - p['close']) > 0.02]  # this period should start where the last one ended
    return {'quarters': out, 'gaps': gaps, 'unchecked': sum(1 for q in out if not q['checked'])}


def scan():
    # Read new files under statements/. Investment and plan files first, then bank statements oldest first
    # (the statement read first is the reference when a later one overlaps it).
    known = known_files()
    todo = []
    for base, _, files in os.walk(STATEMENTS):
        for f in sorted(files):
            if f.lower().endswith(('.pdf', '.csv')):
                p = os.path.join(base, f)
                md5 = md5_of(open(p, 'rb').read())
                if md5 not in known:
                    known.add(md5)
                    todo.append((p, md5) + read_file(p))
    order = lambda t: (0, '') if t[2] and t[2].KIND != 'bank' else (1, min(((s['start'] or '9') for s in t[3]), default='9') if t[3] else '9')
    for p, md5, imp, parsed, err in sorted(todo, key=order):
        store(p, md5, imp, parsed, err)
    return len(todo)


# ---------------------------------------------------------------- 화면이 부르는 함수 (Apps Script와 같은 이름, 같은 모양)
def accounts():
    m = {}
    for r in rows("SELECT account, any_value(acct_type) AS type, max(date) AS last, count(*) AS n FROM lines GROUP BY account"):
        m[r['account']] = {'account': r['account'], 'last': r['last'], 'lines': r['n'], 'type': r['type']}
    for r in rows("""SELECT account, max("end") AS e FROM statements WHERE status = 'imported' GROUP BY account"""):
        if r['account'] in m and r['e'] > m[r['account']]['last']:
            m[r['account']]['last'] = r['e']
    year_ago = (dt.date.today() - dt.timedelta(days=365)).isoformat()
    recent = (dt.date.today() - dt.timedelta(days=120)).isoformat()
    kind = lambda a: 'card' if a['type'] == 'card' else 'bank'
    live = {kind(a) for a in m.values() if a['last'] >= recent}
    # 1년 안이라도, 같은 종류의 다른 계좌가 쓰이고 있으면 120일 넘게 조용한 계좌(바뀐 옛 카드 번호 등)는 뺀다
    return sorted([a for a in m.values() if a['last'] >= year_ago and (a['last'] >= recent or kind(a) not in live)],
                  key=lambda a: a['account'])


def queue_count():
    a = rows("SELECT count(*) AS n FROM statements WHERE status IN ('processing', 'error')")[0]['n']
    b = rows("SELECT count(*) AS n FROM lines WHERE status = 'new'")[0]['n']
    return a + b


def home():
    s = settings()
    month = dt.date.today().strftime('%Y-%m')
    t = rows("SELECT type, sum(total) AS v, count(*) AS n FROM transactions WHERE substr(date, 1, 7) = ? AND currency = 'CAD' GROUP BY type", [month])
    inc = r2(sum(r['v'] for r in t if r['type'] == 'income'))
    exp = r2(sum(r['v'] for r in t if r['type'] == 'expense'))
    goal = float(s.get('monthly_savings_goal') or 0)
    recent = rows('SELECT id, date, type, merchant, total, currency, payment FROM transactions ORDER BY date DESC, created_at DESC LIMIT 5')
    sav = r2(inc - exp)
    return {'income': inc, 'expense': exp, 'tax': 0, 'count': sum(r['n'] for r in t), 'otherCurrencyCount': 0, 'savings': sav,
            'savingsRate': sav / inc if inc > 0 else None, 'goal': goal, 'goalProgress': sav / goal if goal > 0 else None, 'month': month, 'recent': recent}


def getBootstrap():
    scan()
    s = settings()
    return {'settings': s, 'categories': [{'id': c[0], 'name_ko': c[1], 'name_en': c[2], 'type': c[3], 'active': True} for c in CATEGORIES],
            'queueCount': queue_count(), 'stale': 0, 'accounts': accounts(), 'home': home()}


def getHome():
    return dict(home(), queueCount=queue_count(), accounts=accounts())


def getLedger():
    areas = {}
    for r in rows('SELECT tx_id, area, sum(amount) AS v FROM items GROUP BY tx_id, area'):
        areas.setdefault(r['tx_id'], {})[r['area'] or 'other'] = r['v']
    out = []
    for t in rows("SELECT id, date, type, merchant, total, payment FROM transactions WHERE currency = 'CAD' ORDER BY date"):
        c, total = {}, 0.0
        for k, v in areas.get(t['id'], {}).items():
            v = r2(v)
            if v:
                c[k] = v
                total += v
        rest = r2(t['total'] - total)
        if rest:
            c['_tax' if c else ('income' if t['type'] == 'income' else 'other')] = rest
        out.append({'i': t['id'], 'd': t['date'], 't': 'i' if t['type'] == 'income' else 'e', 'm': t['merchant'] or '', 'a': t['total'], 'p': t['payment'] or '', 'c': c})
    threading.Thread(target=refresh_market, daemon=True).start()  # 주가가 한 시간 넘게 지났으면 뒤에서 새로 받는다 (다음에 열 때 반영)
    inv = invest_data()
    return {'txs': out, 'accounts': accounts(), 'other': 0, 'invest': inv, 'wealth': wealth_data(), 'plans': plan_data(), 'insights': insights_data(inv) if inv else None}


MARKET_TTL = 3600  # 주가와 환율은 한 시간에 한 번만 새로 받는다
BENCH = {'SPY': 'USD', 'XIC': 'CAD'}  # 비교 기준: S&P 500 ETF(미국), TSX 전체 ETF(캐나다)
_market_busy = threading.Lock()
DB_LOCK = threading.RLock()  # 화면 요청과 뒤의 주가 쓰기가 DB에 동시에 쓰지 않게


def refresh_market(force=False):
    # 종목 일별 종가와 지금 가격, USD/CAD 환율을 받아 DB에 넣는다. 화면을 기다리게 하지 않으려고 뒤 스레드에서 부른다.
    if not _market_busy.acquire(blocking=False):
        return
    try:
        cur = db.cursor()
        q = lambda sql, p=None: [dict(zip([d[0] for d in c.description], r)) for c in [cur.execute(sql, p or [])] for r in c.fetchall()]
        last = q("SELECT value FROM settings WHERE key = 'market_fetched'")
        if not force and last and (dt.datetime.now() - dt.datetime.fromisoformat(last[0]['value'])).total_seconds() < MARKET_TTL:
            return
        start = q('SELECT min(date) AS d FROM inv_activity')[0]['d']
        if not start:
            return
        syms = {r['symbol']: r['currency'] for r in q("SELECT DISTINCT symbol, currency FROM inv_activity WHERE kind IN ('buy', 'sell') AND symbol <> ''")}
        syms.update(BENCH)  # 비교 기준 (S&P 500, TSX)
        for s in q('SELECT positions FROM inv_snapshots'):
            for p in json.loads(s['positions']):
                syms.setdefault(p['symbol'], p['currency'])
        today = dt.date.today().isoformat()
        # 인터넷에서 받는 동안은 잠그지 않고, DB에 쓸 때만 화면 요청과 같은 잠금을 잡는다 (동시에 쓰다 충돌하지 않게).
        got = {}
        for sym, ccy in syms.items():
            closes, live, _ = portfolio.fetch_prices(sym, ccy, start)
            if live is not None:
                closes[today] = live
            got[sym] = closes
        fxs = portfolio.fetch_fx(start)
        with DB_LOCK:
            cur.execute('BEGIN')
            try:
                for sym, closes in got.items():
                    for d, c in closes.items():
                        cur.execute('INSERT OR REPLACE INTO prices VALUES (?, ?, ?)', [sym, d, c])
                for d, r in fxs.items():
                    cur.execute('INSERT OR REPLACE INTO fx VALUES (?, ?)', [d, r])
                cur.execute("INSERT OR REPLACE INTO settings VALUES ('market_fetched', ?)", [dt.datetime.now().isoformat(timespec='seconds')])
                cur.execute('COMMIT')
            except Exception:
                cur.execute('ROLLBACK')
                raise
    except Exception as e:
        print('market refresh failed:', type(e).__name__, flush=True)
    finally:
        _market_busy.release()


def market_data():
    prices = {}
    for r in rows('SELECT symbol, date, close FROM prices'):
        prices.setdefault(r['symbol'], {})[r['date']] = r['close']
    fx = {r['date']: r['rate'] for r in rows('SELECT date, rate FROM fx')}
    for a in rows('SELECT date, fx FROM inv_activity WHERE fx IS NOT NULL'):
        fx.setdefault(a['date'], a['fx'])  # 은행 환율이 없는 날은 환전 줄의 환율
    fetched = rows("SELECT value FROM settings WHERE key = 'market_fetched'")
    return prices, fx, fetched[0]['value'] if fetched else None


INV_IN = ('deposit', 'reward', 'transfer_in')       # 밖에서 투자 계좌로 들어온 돈
INV_OUT = ('withdrawal', 'transfer_out')            # 투자 계좌에서 밖으로 나간 돈
INV_INCOME = ('dividend', 'interest', 'rebate', 'tax', 'fee')  # 투자가 벌어 온 현금 (원천징수, 수수료는 −)


def invest_data():
    # 투자 계좌 요약. 금액은 모두 CAD: USD 줄은 그날에 가장 가까운 환율(환전 줄, Holdings의 환율)로 바꾼다.
    acts = [dict(a, broker='') for a in rows('SELECT * FROM inv_activity ORDER BY date')]
    snaps = rows('SELECT * FROM inv_snapshots ORDER BY date')
    types = {r['account']: r['type'] for r in rows('SELECT account, type FROM inv_accounts')}
    if not acts and not snaps:
        return None
    # USD/CAD by date: downloaded rates, then the rates written in the files (fx rows, holdings). Nearest date wins.
    known_fx = {r['date']: r['rate'] for r in rows('SELECT date, rate FROM fx')}
    known_fx.update({a['date']: a['fx'] for a in acts if a['fx']})
    known_fx.update({s['date']: s['fx_usd'] for s in snaps if s['fx_usd']})
    rdates = sorted(known_fx)

    def near_fx(d):
        i = bisect.bisect_left(rdates, d)
        js = [j for j in (i - 1, i) if 0 <= j < len(rdates)]
        return known_fx[rdates[min(js, key=lambda j: gap(rdates[j], d))]] if js else FX_FALLBACK

    def cad(a):
        return a['value'] * near_fx(a['date']) if a['currency'] == 'USD' else a['value']

    # 체킹에서 나간 돈과 투자 계좌 입금을 금액과 날짜(3일 안)로 짝지어 "투자로 옮김"을 확정한다.
    bank = rows("SELECT id, date, amount FROM lines WHERE acct_type IN ('chequing', 'savings') AND status = 'ignored' AND amount < 0")
    used, matched = set(), 0
    for a in acts:
        if a['kind'] != 'deposit' or a['currency'] != 'CAD':
            continue
        hit = next((b for b in bank if b['id'] not in used and abs(b['amount'] + a['value']) < 0.005 and gap(b['date'], a['date']) <= 3), None)
        if hit:
            used.add(hit['id'])
            matched += 1
            db.execute('UPDATE lines SET merchant = ? WHERE id = ?', ['→ ' + a['label'], hit['id']])
    today = dt.date.today()
    year_ago = (today - dt.timedelta(days=365)).isoformat()
    accounts, months, flows, income = [], {}, [], []
    for number in sorted({a['account'] for a in acts} | {s['account'] for s in snaps}):
        own = [a for a in acts if a['account'] == number]
        ss = [s for s in snaps if s['account'] == number]
        label = (own or ss)[0]['label']
        first, last = (ss[0], ss[-1]) if ss else (None, None)
        net_in = lambda a_, b_: sum(cad(a) * (1 if a['kind'] in INV_IN else -1) for a in own if a['kind'] in INV_IN + INV_OUT and a_ < a['date'] <= b_)
        accounts.append({
            'label': label, 'type': types.get(number, 'nonreg'), 'since': own[0]['date'] if own else None,
            'value': r2(last['total_cad']) if last else None, 'book': r2(last['book_cad']) if last and last['book_cad'] is not None else None,
            'unrealized': r2(last['unrealized_cad']) if last and last['unrealized_cad'] is not None else None,
            'trailing12': last['trailing12'] if last else None, 'asof': last['date'] if last else None,
            'first': first['date'] if first else None, 'firstValue': r2(first['total_cad']) if first else None,
            # 두 날짜의 평가액 차이에서 그 사이 넣은 돈을 빼면 투자로 번 돈
            'gainSince': r2(last['total_cad'] - first['total_cad'] - net_in(first['date'], last['date'])) if first and last and first is not last else None,
            'in12': r2(sum(cad(a) for a in own if a['kind'] in INV_IN and a['date'] > year_ago)),
            'income12': r2(sum(cad(a) for a in own if a['kind'] in INV_INCOME and a['date'] > year_ago)),
            'positions': json.loads(last['positions']) if last else [],
        })
        for a in own:
            if a['kind'] in INV_IN + INV_OUT + INV_INCOME:
                m = months.setdefault(a['date'][:7], {'m': a['date'][:7], 'in': 0.0, 'income': 0.0})
                v = cad(a)
                if a['kind'] in INV_INCOME:
                    m['income'] += v
                    income.append({'d': a['date'], 'a': r2(v), 'acct': label})
                else:
                    m['in'] += v if a['kind'] in INV_IN else -v
                    flows.append({'d': a['date'], 'a': r2(v if a['kind'] in INV_IN else -v)})
    snap_total = {}
    for s in snaps:  # 날짜별 전체 평가액, 미실현 손익, 장부가 (그날 받은 계좌들의 합. 같은 날 모든 계좌를 받아야 맞다)
        t = snap_total.setdefault(s['date'], {'d': s['date'], 'v': 0.0, 'u': 0.0, 'b': 0.0, 'n': 0})
        t['v'] += s['total_cad']
        t['u'] += s['unrealized_cad'] or 0.0
        t['b'] += s['book_cad'] or 0.0
        t['n'] += 1
    # 투자 수익 사건 (누적 그래프용): 배당·이자·리베이트는 받은 날, 평가 손익은 Holdings 날짜에 반영한다.
    #   첫 Holdings: 그날의 미실현 손익(평가액 − 장부가). 다음 Holdings부터: 평가액 변화 − 그 사이 넣은 돈 − 그 사이 이미 센 배당.
    #   모든 계좌를 같은 날 받은 Holdings만 쓴다 (일부 계좌만 있으면 합계가 틀린다).
    gain = [dict(x, k='income') for x in income]
    full = [v for v in sorted(snap_total.values(), key=lambda x: x['d']) if v['n'] == max(t['n'] for t in snap_total.values())]
    between = lambda lst, a_, b_: sum(x['a'] for x in lst if a_ < x['d'] <= b_)
    for i, s in enumerate(full):
        if i == 0:
            gain.append({'d': s['d'], 'a': r2(s['u']), 'k': 'snap'})
        else:
            p = full[i - 1]
            gain.append({'d': s['d'], 'a': r2(s['v'] - p['v'] - between(flows, p['d'], s['d']) - between(income, p['d'], s['d'])), 'k': 'snap'})
    last = full[-1] if full else None
    trail_w = sum(a['value'] for a in accounts if a['trailing12'] is not None and a['value'])
    # 주가가 있으면: 날마다 평가액으로 투자 수익을 다시 센다 (그날 평가액 변화 − 그날 넣은 돈). 배당은 현금으로 평가액에 이미 들어 있다.
    prices, fx, fetched = market_data()
    # Accounts with activity but no holdings file start from zero the day before their first row (full history assumed).
    anchors = list(snaps)
    for number in {a['account'] for a in acts} - {s['account'] for s in snaps}:
        d0 = (day(min(a['date'] for a in acts if a['account'] == number)) - dt.timedelta(days=1)).isoformat()
        anchors.append({'account': number, 'label': number, 'date': d0, 'cash': '{}', 'positions': '[]'})
    pf = portfolio.build(acts, anchors, prices, fx, dt.date.today().isoformat()) if prices else None
    if pf:
        flow_by_day = {}
        for f in flows:
            flow_by_day[f['d']] = flow_by_day.get(f['d'], 0.0) + f['a']
        vals = pf['value']
        gain = [{'d': b['d'], 'a': r2(b['v'] - a['v'] - flow_by_day.get(b['d'], 0.0)), 'k': 'day'} for a, b in zip(vals, vals[1:])]
        latest = {r['symbol']: r for r in rows('SELECT p.symbol, p.close, p.date FROM prices p JOIN (SELECT symbol, max(date) AS d FROM prices GROUP BY symbol) m '
                                                 'ON p.symbol = m.symbol AND p.date = m.d')}
        for h in pf['holdings']:
            px = latest.get(h['symbol'])
            h['price'] = px['close'] if px else None
            h['value'] = r2(h['qty'] * px['close'] * (pf['fx'] if h['currency'] == 'USD' else 1.0)) if px else None
            h['unrealized'] = r2(h['value'] - h['book']) if h['value'] is not None and h['book'] is not None else None
        for a in accounts:  # 계좌별 지금 평가액 = 종목 + 현금
            hs = [h for h in pf['holdings'] if h['account'] == a['label']]
            cs = [c for c in pf['cash'] if c['account'] == a['label']]
            a['live'] = r2(sum(h['value'] or 0 for h in hs) + sum(c['cad'] for c in cs))
            # 카드가 보여줄 값을 지금 가격 기준으로 바꾼다 (Holdings 날짜의 값은 snapValue로 남긴다)
            known = [h for h in hs if h['unrealized'] is not None]
            a.update({'snapValue': a['value'], 'value': a['live'], 'asof': (fetched or '')[:10] or a['asof'],
                      'book': r2(sum(h['book'] for h in known)) if known else a['book'],
                      'unrealized': r2(sum(h['unrealized'] for h in known)) if known else a['unrealized'],
                      'positions': [{'symbol': h['symbol'], 'name': h['name'], 'currency': h['currency'], 'quantity': h['qty'],
                                     'market_value': h['value'], 'unrealized': h['unrealized']} for h in hs]})
        pf['fetched'] = fetched
        # 시간가중 수익률 지수(100에서 시작): 그날 평가액 변화에서 그날 넣은 돈을 빼고 곱해 간다. 넣고 뺀 돈의 크기·시점에 영향받지 않아 지수와 비교할 수 있다.
        idx, twr, prev = 100.0, [], None
        for v in vals:
            if prev and prev > 0:
                idx *= (v['v'] - flow_by_day.get(v['d'], 0.0)) / prev
            twr.append({'d': v['d'], 'v': round(idx, 3)})
            prev = v['v']
        pf['twr'] = twr
        days_all = [v['d'] for v in vals]
        fx_c = portfolio.carry(fx, days_all, fallback=fx[min(fx)] if fx else 1.37)
        pf['bench'] = {}
        for sym, ccy in BENCH.items():
            c = portfolio.carry(prices.get(sym, {}), days_all)
            series = [{'d': d, 'v': round(c[d] * (fx_c[d] if ccy == 'USD' else 1.0), 3)} for d in days_all if c[d]]
            if series:  # no prices yet (offline, or the demo): leave the benchmark out instead of drawing an empty line
                pf['bench'][sym] = series
        # 종목 상세: 가격 기록과 내 매매
        held = {h['symbol'] for h in pf['holdings']} | {r['symbol'] for r in pf['realized']}
        pf['prices'] = {s: sorted([[d, round(c, 3)] for d, c in prices.get(s, {}).items()]) for s in held if s in prices}
        pf['trades'] = [{'d': a['date'], 'symbol': a['symbol'], 'qty': a['quantity'], 'price': a['price'], 'currency': a['currency'],
                         'account': a['label'], 'broker': a.get('broker', '')}
                        for a in acts if a['kind'] in ('buy', 'sell') and a['symbol']]
        book_all = sum(a['book'] or 0 for a in accounts)
        if book_all:
            last = dict(last or {}, u=sum(a['unrealized'] or 0 for a in accounts), b=book_all, v=sum(a['value'] or 0 for a in accounts))
    return {'accounts': accounts, 'portfolio': pf, 'months': [dict(m, **{'in': r2(m['in']), 'income': r2(m['income'])}) for m in sorted(months.values(), key=lambda x: x['m'])],
            'flows': flows, 'income': income, 'gain': sorted(gain, key=lambda x: x['d']),
            'rate': {  # returns: unrealized vs book cost, 12-month dividend yield, broker-reported 12-month return (value-weighted)
                'unrealized': r2(last['u'] / last['b'] * 100) if last and last['b'] else None,
                'yield12': r2(sum(a['income12'] for a in accounts) / last['v'] * 100) if last and last['v'] else None,
                'broker12': r2(sum(a['trailing12'] * a['value'] for a in accounts if a['trailing12'] is not None and a['value']) / trail_w) if trail_w else None},
            'snapshots': [dict(v, v=r2(v['v']), u=r2(v['u']), b=r2(v['b'])) for v in sorted(snap_total.values(), key=lambda x: x['d'])],
            'matched': matched, 'activityFrom': acts[0]['date'] if acts else None,
            'fxHist': [{'d': d, 'v': round(fx[d], 4)} for d in sorted(fx) if d >= (today - dt.timedelta(days=800)).isoformat()]}


def insights_data(inv):
    # 기회 분석의 재료 (사실만 센다. 판단과 가정 금리 등은 화면에서 내가 넣는다).
    year = str(dt.date.today().year)
    acts = rows('SELECT * FROM inv_activity')
    types = {r['account']: r['type'] for r in rows('SELECT account, type FROM inv_accounts')}
    prices, fx, _ = market_data()
    rate = lambda d: fx[min(fx, key=lambda k: abs((dt.date.fromisoformat(k) - dt.date.fromisoformat(d)).days))] if fx else 1.37
    cad = lambda a: a['value'] * (rate(a['date']) if a['currency'] == 'USD' else 1.0)
    out = {'fees': [], 'contrib': {}, 'dividends': {}, 'fx': {}}
    # 카드 연회비, 카드 이자, 은행 수수료 (명세서 줄)
    for r in rows("SELECT date, description, amount, acct_type, kind FROM lines WHERE status <> 'duplicate' AND "
                  "(description ILIKE '%ANNUAL FEE%' OR (acct_type = 'card' AND kind = 'interest' AND amount < 0) OR kind = 'fee' "
                  " OR description ILIKE '%service charge%' OR description ILIKE '%monthly fee%')"):
        out['fees'].append({'d': r['date'], 'what': 'card_fee' if 'ANNUAL FEE' in r['description'].upper() else 'card_interest' if r['acct_type'] == 'card' else 'bank_fee',
                            'a': r2(-r['amount'])})
    for a in acts:
        y = a['date'][:4]
        acct = a['label']
        reg = types.get(a['account'], 'nonreg').upper() if types.get(a['account']) in ('tfsa', 'fhsa', 'rrsp') else acct
        if a['kind'] == 'fee':
            out['fees'].append({'d': a['date'], 'what': 'invest_fee', 'a': r2(-cad(a))})
        if a['kind'] == 'tax':
            out['fees'].append({'d': a['date'], 'what': 'withholding', 'a': r2(-cad(a)), 'account': acct})
        if a['kind'] in ('deposit', 'withdrawal'):
            c = out['contrib'].setdefault(reg, {})  # registered accounts by type (two TFSAs share one room)
            c[y] = r2(c.get(y, 0.0) + cad(a))  # withdrawals are already negative
        if a['kind'] == 'dividend':
            dv = out['dividends'].setdefault(acct, {'usd': 0.0, 'cad': 0.0, 'n': 0})
            if a['date'] > str(dt.date.today() - dt.timedelta(days=365)):
                dv['usd' if a['currency'] == 'USD' else 'cad'] += a['value']
                dv['n'] += 1
        if a['kind'] == 'fx' and a['currency'] == 'CAD' and a['value'] < 0:
            out['fx'][y] = r2(out['fx'].get(y, 0.0) - a['value'])  # CAD를 USD로 바꾼 금액
    out['year'] = year
    return out


def wealth_data():
    # Daily cash in bank accounts and amount owed on cards, rebuilt from each account's latest closing balance:
    #   bank: balance(d) = close + Σlines(..d) − Σlines(..close date).   card: owed(d) = close − (Σlines(..d) − Σlines(..close date))
    #   (card purchases are −, so they raise what is owed). Check: the rebuilt value must match every statement's closing balance;
    #   if not, a line is missing. Accounts are summed per bucket: 'chequing' (chequing + savings) and 'card'.
    out = {}
    today = dt.date.today().isoformat()
    per = []
    for acct in rows("SELECT DISTINCT account, acct_type FROM statements WHERE status = 'imported' AND close_bal IS NOT NULL"):
        sts = rows("""SELECT "end", close_bal FROM statements WHERE account = ? AND status = 'imported' AND close_bal IS NOT NULL ORDER BY "end" """,
                   [acct['account']])
        # cards by posting date when known (the balance follows it), otherwise the transaction date
        ls = rows("SELECT coalesce(post_date, date) AS date, sum(amount) AS a FROM lines WHERE account = ? AND status <> 'duplicate' "
                  "GROUP BY 1 ORDER BY 1", [acct['account']])
        if not sts or not ls:
            continue
        first = min(ls[0]['date'], sts[0]['end'])
        by = {r['date']: r['a'] for r in ls}
        run, cum = 0.0, {}
        for d in portfolio.days(first, today):
            run += by.get(d, 0.0)
            cum[d] = run
        anchor = sts[-1]
        sign = 1 if acct['acct_type'] != 'card' else -1
        bal = lambda d, anchor=anchor, cum=cum, sign=sign: anchor['close_bal'] + sign * (cum[d] - cum[anchor['end']])
        worst = max((abs(bal(s['end']) - s['close_bal']) for s in sts if s['end'] in cum), default=0.0)
        per.append({'bucket': 'card' if acct['acct_type'] == 'card' else 'chequing', 'first': first, 'bal': bal, 'asof': anchor['end'], 'check': worst})
    for bucket in ('chequing', 'card'):
        ms = [m for m in per if m['bucket'] == bucket]
        if not ms:
            continue
        start = min(m['first'] for m in ms)
        series = [{'d': d, 'v': r2(sum(m['bal'](d) for m in ms if d >= m['first']))} for d in portfolio.days(start, today)]
        out[bucket] = {'series': series, 'asof': min(m['asof'] for m in ms), 'check': r2(max(m['check'] for m in ms)), 'accounts': len(ms)}
    return out


def title(st):
    return (st['account'] + ' ' + st['start'] + ' ~ ' + st['end'] + (' (CSV)' if st['kind'] == 'csv' else '')) if st['account'] else os.path.basename(st['file'])


def listBank():
    view = 'SELECT id, date, account, description, merchant, amount, kind, area FROM lines WHERE status = ? ORDER BY date DESC'
    sts = rows('SELECT * FROM statements ORDER BY added')
    counts = {}
    for r in rows('SELECT statement, status, count(*) AS n FROM lines GROUP BY statement, status'):
        counts.setdefault(r['statement'], {})[r['status']] = r['n']
    st_view = lambda st: {'id': st['id'], 'title': title(st), 'status': st['status'], 'error': st['error'], 'summary': summary(st),
                          'counts': {'matched': 0, 'imported': counts.get(st['id'], {}).get('imported', 0), 'new': counts.get(st['id'], {}).get('new', 0),
                                     'ignored': counts.get(st['id'], {}).get('ignored', 0)}}
    problems = [{'id': st['id'], 'title': title(st), 'status': st['status'], 'error': st['error'], 'url': '/file/' + st['id'],
                 'summary': {'diff_in': st['diff_in'], 'diff_out': st['diff_out'], 'start': st['start']}}
                for st in sorted(sts, key=lambda x: x['start'] or '')
                if st['status'] in ('processing', 'error') or (st['status'] == 'imported' and not st['checked'])]
    cov = {}
    for st in sorted([x for x in sts if x['status'] == 'imported'], key=lambda x: x['start']):
        # per account: two cards from two banks each need their own months
        c = cov.setdefault(st['account'], {'account': st['account'], 'type': st['acct_type'], 'first': st['start'], 'last': st['end'], 'count': 0,
                                           'unchecked': 0, 'gaps': []})
        if st['start'] > c['last'] and gap(c['last'], st['start']) > 5:
            c['gaps'].append({'from': c['last'], 'to': st['start']})
        c['last'] = max(c['last'], st['end'])
        c['count'] += 1
        c['unchecked'] += 0 if st['checked'] else 1
    return {'lines': rows(view, ['new']), 'ignored': rows(view + ' LIMIT 100', ['ignored']),
            'statements': [st_view(st) for st in reversed(sts[-6:])], 'problems': problems, 'overlaps': [],
            'coverage': sorted(cov.values(), key=lambda c: (c['type'], c['account']))}


def importBankLines(choices):
    if not isinstance(choices, list) or not choices:
        raise ValueError('err_items')
    s = settings()
    rules = my_rules(s)
    valid = {c[0]: c[3] for c in CATEGORIES}
    n = 0
    for ch in choices:
        l = rows("SELECT * FROM lines WHERE id = ? AND status IN ('new', 'ignored')", [ch.get('id')])
        if not l:
            raise ValueError('err_not_found')
        area = ch.get('area')
        if area not in valid or (l[0]['amount'] < 0 and valid[area] == 'income'):
            raise ValueError('err_area')
        write_tx(l[0], area, s, rules)
        n += 1
    return n


def ignoreBankLines(ids):
    for i in ids or []:
        db.execute("UPDATE lines SET status = 'ignored' WHERE id = ? AND status = 'new'", [i])


def getTransaction(i):
    t = rows('SELECT * FROM transactions WHERE id = ?', [i])
    if not t:
        raise ValueError('err_not_found')
    t = t[0]
    t['created_at'] = str(t['created_at'])
    t['receipt_url'] = ''
    t['items'] = rows('SELECT name, qty, amount, area FROM items WHERE tx_id = ?', [i])
    return t


def saveTransaction(d):
    old = rows('SELECT * FROM transactions WHERE id = ?', [d.get('id')]) if d.get('id') else []
    if d.get('id') and not old:
        raise ValueError('err_not_found')
    if not str(d.get('merchant') or '').strip() or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(d.get('date') or '')):
        raise ValueError('err_items')
    valid = {c[0] for c in CATEGORIES}
    items = d.get('items') or []
    if not items or any(it.get('area') not in valid for it in items):
        raise ValueError('err_area')
    tid = d.get('id') or uid()
    created = old[0]['created_at'] if old else dt.datetime.now()
    before = ','.join(sorted({r['area'] for r in rows('SELECT area FROM items WHERE tx_id = ?', [tid])}))
    drop_tx([tid])
    db.execute('INSERT INTO transactions (id, date, type, merchant, total, tax, currency, payment, source, status, note, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
               [tid, d['date'], d.get('type') or 'expense', str(d['merchant']).strip()[:200], float(d.get('total') or 0), float(d.get('tax') or 0),
                d.get('currency') or 'CAD', d.get('payment') or '', old[0]['source'] if old else 'manual', 'verified', d.get('note') or '', created])
    for it in items:
        db.execute('INSERT INTO items VALUES (?,?,?,?,?,?,?,?)', [uid(), tid, d['date'], d.get('type') or 'expense', str(it.get('name') or d['merchant'])[:200],
                                                                float(it.get('qty') or 1), float(it.get('amount') or 0), it['area']])
    db.execute('UPDATE transactions SET manual = true WHERE id = ?', [tid])
    after = ','.join(sorted({it['area'] for it in items}))
    if before != after:
        db.execute('INSERT INTO category_log VALUES (?,?,?,?,?,?)', [dt.datetime.now(), tid, str(d['merchant'])[:100], before, after, 'edit'])
    return tid


def overrides():
    return {r['key']: r['area'] for r in rows('SELECT key, area FROM overrides')}


def keep_overrides():
    # 내가 정한 가게 규칙도 DB 밖 파일에 둔다 (DB를 다시 만들어도 되살린다. 저장소에는 안 올라감).
    data = {r['key']: {'name': r['name'], 'area': r['area']} for r in rows('SELECT key, name, area FROM overrides')}
    with open(os.path.join(DATA, 'overrides.json'), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def recat_groups():
    # 거래를 가게(이름 열쇠)별로 묶는다: 건수, 합계, 마지막 날짜, 지금 카테고리 분포, 직접 정한 건수, 가게 규칙.
    ov = {r['key']: r for r in rows('SELECT key, area FROM overrides')}
    g = {}
    for r in rows("""SELECT t.id, t.merchant, t.total, t.date, t.type, coalesce(t.manual, false) AS manual, string_agg(DISTINCT i.area, ',') AS areas
                     FROM transactions t JOIN items i ON i.tx_id = t.id GROUP BY ALL"""):
        k = name_key(r['merchant'])
        x = g.setdefault(k, {'key': k, 'name': r['merchant'], 'n': 0, 'sum': 0.0, 'last': '', 'areas': {}, 'manual': 0, 'ids': [], 'type': r['type']})
        x['n'] += 1
        x['sum'] += r['total'] if r['type'] == 'expense' else -r['total']
        x['last'] = max(x['last'], r['date'])
        if r['date'] == x['last']:
            x['name'] = r['merchant']
        for a in r['areas'].split(','):
            x['areas'][a] = x['areas'].get(a, 0) + 1
        x['manual'] += 1 if r['manual'] else 0
        x['ids'].append((r['id'], ',' in r['areas'], r['areas']))
    for k, x in g.items():
        x['rule'] = ov[k]['area'] if k in ov else None
    return g


def recatList(view='other', q=''):
    g = recat_groups()
    q = name_key(q or '')
    out = []
    for x in g.values():
        if view == 'other' and 'other' not in x['areas']:
            continue
        if view == 'manual' and not (x['manual'] or x['rule']):
            continue
        if q and q not in x['key']:
            continue
        out.append({k: v for k, v in x.items() if k != 'ids'})
    out.sort(key=lambda x: -abs(x['sum']))
    log = rows('SELECT ts, merchant, old, new, how FROM category_log ORDER BY ts DESC LIMIT 40')
    return {'groups': out[:300], 'total': len(out), 'log': log, 'rules': len(overrides())}


def set_tx_area(tx_id, area, how):
    # 거래 하나의 카테고리를 바꾼다 (품목이 하나이거나 모두 같은 카테고리일 때만. 나눈 거래(집세 + 현금 등)는 그대로 둔다).
    items = rows('SELECT id, area FROM items WHERE tx_id = ?', [tx_id])
    old = {i['area'] for i in items}
    if len(old) != 1 or old == {area}:
        return False
    t = rows('SELECT merchant, type FROM transactions WHERE id = ?', [tx_id])[0]
    if (area == 'income') != (t['type'] == 'income'):
        return False  # 수입 ↔ 지출은 여기서 바꾸지 않는다 (금액 부호가 달라짐)
    db.execute('UPDATE items SET area = ? WHERE tx_id = ?', [area, tx_id])
    db.execute('UPDATE transactions SET manual = true WHERE id = ?', [tx_id])
    db.execute("UPDATE lines SET area = ? WHERE tx_id = ?", [area, tx_id])
    db.execute('INSERT INTO category_log VALUES (?,?,?,?,?,?)', [dt.datetime.now(), tx_id, t['merchant'][:100], old.pop(), area, how])
    return True


def recatApply(changes, how='manual'):
    # changes: [{key, area}] — 그 가게의 거래를 모두 그 카테고리로 바꾸고, 앞으로 오는 같은 가게 줄도 그렇게 (가게 규칙).
    #   area '__ignore': 지출에서 빼기 (내 돈 이동 등). 그 거래를 지우고 명세서 줄은 '뺀 줄'로.
    valid = {c[0] for c in CATEGORIES} | {IGNORE}
    g = recat_groups()
    done = 0
    for ch in changes or []:
        k, area = ch.get('key'), ch.get('area')
        if area not in valid or k not in g:
            continue
        db.execute('INSERT OR REPLACE INTO overrides VALUES (?, ?, ?, ?)', [k, g[k]['name'][:100], area, dt.datetime.now()])
        for tid, split, now in g[k]['ids']:
            if ch.get('only') and now != ch['only']:
                continue  # 묶음 적용: 지금 그 카테고리인 거래만 (이미 다른 데로 정한 건 두기)
            if area == IGNORE:
                db.execute('INSERT INTO category_log VALUES (?,?,?,?,?,?)', [dt.datetime.now(), tid, g[k]['name'][:100], ','.join(g[k]['areas']), IGNORE, how])
                drop_tx([tid])
                db.execute("UPDATE lines SET status = 'ignored', tx_id = '' WHERE tx_id = ?", [tid])
                done += 1
            elif not split and set_tx_area(tid, area, how):
                done += 1
    keep_overrides()
    return done


def recatForget(key):
    # 가게 규칙만 지운다 (이미 바꾼 거래는 그대로).
    db.execute('DELETE FROM overrides WHERE key = ?', [key])
    keep_overrides()


def deleteTransaction(i):
    drop_tx([i])
    db.execute("UPDATE lines SET status = 'new', tx_id = '' WHERE tx_id = ?", [i])


def saveSettings(d):
    for k in ('language', 'monthly_savings_goal', 'payment_methods', 'ai_note', 'rent_cash', 'rent_current', 'rent_amount', 'friend_etransfer_max', 'rent_from',
              'goal_target', 'goal_return', 'idle_rate', 'idle_buffer', 'fx_spread', 'room_TFSA', 'room_FHSA', 'room_RRSP',
              'deposits', 'remind_monthly', 'backup_dir', 'llm_model'):
        if k in (d or {}):
            db.execute('INSERT OR REPLACE INTO settings VALUES (?, ?)', [k, str(d[k]).strip()[:2000]])
    keep_settings()


SETTINGS_FILE = lambda: os.path.join(DATA, 'settings.json')


def keep_settings():
    # 내 설정(집세 규칙, 가정 값 등)을 DB 밖 파일에도 둔다. DB를 처음부터 다시 만들어도 이 파일에서 되살린다 (저장소에는 안 올라감).
    s = {k: v for k, v in settings().items() if k != 'market_fetched'}
    with open(SETTINGS_FILE(), 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


def statementLines(sid):
    return rows('SELECT date, merchant, amount, kind, status FROM lines WHERE statement = ? ORDER BY date', [sid])


def clear_statement(sid):
    drop_tx([r['tx_id'] for r in rows("SELECT tx_id FROM lines WHERE statement = ? AND status = 'imported'", [sid])])
    db.execute('DELETE FROM lines WHERE statement = ?', [sid])


def rereadStatement(sid):
    st = rows('SELECT * FROM statements WHERE id = ?', [sid])
    if not st:
        raise ValueError('err_not_found')
    clear_statement(sid)
    db.execute("UPDATE statements SET status = 'processing', error = '' WHERE id = ?", [sid])
    return sid


def processQueue(sid):
    st = rows('SELECT * FROM statements WHERE id = ?', [sid])
    if not st:
        return {'error': 'err_statement_dup', 'statement': None, 'bank': True}
    st = st[0]
    if st['status'] == 'processing':
        ingest_file(os.path.join(ROOT, st['file']), sid)
        st = rows('SELECT * FROM statements WHERE id = ?', [sid])[0]
    if st['status'] == 'error':
        return {'error': st['error'], 'statement': None, 'bank': True}
    n = rows('SELECT count(*) AS n, count(*) FILTER (WHERE status = \'duplicate\') AS d FROM lines WHERE statement = ?', [sid])[0]
    return {'error': None, 'bank': True, 'statement': summary(st, {'lines': n['n'], 'matched': 0, 'overlap': n['d']})}


def extractQueue(sid):
    rereadStatement(sid)
    return processQueue(sid)


def rejectQueue(sid):
    clear_statement(sid)
    db.execute("UPDATE statements SET status = 'rejected' WHERE id = ?", [sid])


def save_upload(data, ext):
    folder = os.path.join(STATEMENTS, 'uploads')
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f') + ext)
    open(path, 'wb').write(data)
    return path


def uploadStatement(b64):
    data = base64.b64decode(b64)
    dup = rows('SELECT id FROM statements WHERE md5 = ? LIMIT 1', [md5_of(data)])
    if dup:
        return 'dup:' + dup[0]['id']
    done = ingest_file(save_upload(data, '.pdf'))
    return done[0][0]


def importStatementCsv(text):
    # A CSV uploaded from the screen: bank lines, investment rows or plan periods (whichever importer recognizes it).
    data = text.encode('utf-8')
    out = {'lines': 0, 'matched': 0, 'overlap': 0, 'duplicates': 0, 'usd': 0, 'other': 0}
    if md5_of(data) in known_files():
        return out
    path = save_upload(data, '.csv')
    imp, parsed, err = read_file(path)
    if err:
        os.remove(path)
        raise ValueError(err if re.fullmatch(r'err_\w+', err) else 'err_csv_format')
    done = store(path, md5_of(data), imp, parsed, None)
    if imp.KIND != 'bank':
        out['other'] = 1
        return out
    out.update(lines=sum(r['lines'] for _, r in done if r), overlap=sum(r['overlap'] for _, r in done if r), usd=sum(p.get('skipped', 0) for p in parsed[:1]))
    return out


def processPending():
    return 0


def dedupBank():
    return 0  # 겹친 줄은 넣을 때 바로 duplicate로 둔다


def linkBankLine(*_):
    raise ValueError('err_not_found')


# ---------------------------------------------------------------- 홈 설정 아래: 백업·알림 점검, 월초 알림
def opsStatus():
    folder = os.path.join(DATA, 'backup')
    daily = lambda d: sorted(f for f in os.listdir(d) if re.fullmatch(r'ledger-\d{8}\.duckdb', f)) if d and os.path.isdir(d) else []
    files = daily(folder)
    s = settings()
    out_dir = s.get('backup_dir') or ''
    there = daily(out_dir)
    return {'count': len(files), 'latest': files[-1][7:15] if files else None, 'dir': out_dir, 'dirOk': bool(out_dir) and os.path.isdir(out_dir),
            'dirLatest': there[-1][7:15] if there else None,
            'remind': s.get('remind_monthly') == '1', 'remindLast': s.get('remind_last') or None, 'slack': auth.enabled(DATA)}


REMIND_TEXT = ":page_facing_up: Ledger: a new month. Download last month's statements into the statements folder (bank, cards, investments)."


def remind_loop():
    # 월초(1~3일)에 한 번, 명세서 받을 때라고 Slack에 한 줄. 금액이나 상호는 보내지 않는다. 설정에서 켜야 보낸다.
    while True:
        try:
            today = dt.date.today()
            with DB_LOCK:  # 뒤 스레드라 따로 커서를 쓴다 (주가 받기와 같은 방식)
                cur = db.cursor()
                s = dict(cur.execute("SELECT key, value FROM settings WHERE key IN ('remind_monthly', 'remind_last')").fetchall())
            month = today.strftime('%Y-%m')
            if s.get('remind_monthly') == '1' and today.day <= 3 and s.get('remind_last') != month and auth.enabled(DATA):
                url = open(auth.webhook_path(DATA), encoding='utf-8').read().strip()
                auth.post_slack(url, REMIND_TEXT)
                with DB_LOCK:
                    cur.execute('INSERT OR REPLACE INTO settings VALUES (?, ?)', ['remind_last', month])
        except Exception as e:  # 네트워크가 없으면 다음 시간에 다시
            print('remind:', type(e).__name__, flush=True)
        time.sleep(3600)


# ---------------------------------------------------------------- 개요: 로컬 LLM 도우미 (llm.py)
#   모델이 부를 수 있는 것은 아래 읽기 전용 조회뿐이다. 답을 기다리는 동안 화면이 멈추지 않게 뒤 스레드에서 돌리고, 화면은 llmJob으로 묻는다.
AREA_OF = dict({c[0]: c[0] for c in CATEGORIES}, **{c[1]: c[0] for c in CATEGORIES}, **{c[2].lower(): c[0] for c in CATEGORIES})
AREA_KO = {c[0]: c[1] for c in CATEGORIES}


def llm_day(v, end=False):
    v = str(v or '').strip()[:10]
    if re.fullmatch(r'\d{4}-\d{2}', v):
        return v + ('-31' if end else '-01')
    if re.fullmatch(r'\d{4}', v):
        return v + ('-12-31' if end else '-01-01')
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', v):
        raise ValueError('날짜는 YYYY-MM-DD')
    return v


def llm_tool(name, a):
    s, e = (llm_day(a.get('start')), llm_day(a.get('end'), True)) if 'start' in a else (None, None)
    cat = AREA_OF.get(str(a.get('category') or '').strip().lower()) if a.get('category') else None
    base = ("FROM items i JOIN transactions t ON t.id = i.tx_id WHERE t.type = 'expense' AND t.currency = 'CAD' "
            "AND t.date BETWEEN ? AND ?" + (' AND i.area = ?' if cat else ''))
    p = [s, e] + ([cat] if cat else [])
    if name == 'spending':
        key = {'category': 'i.area', 'merchant': 't.merchant', 'month': 'substr(t.date, 1, 7)'}.get(a.get('by'), 'i.area')
        rs = rows('SELECT %s AS k, sum(i.amount) AS v, count(DISTINCT t.id) AS n %s GROUP BY 1 ORDER BY %s' % (key, base, '1' if a.get('by') == 'month' else '2 DESC'), p)
        tot = rows('SELECT sum(i.amount) AS v, count(DISTINCT t.id) AS n ' + base, p)[0]
        return {'start': s, 'end': e, 'category': cat, 'total': r2(tot['v'] or 0), 'count': tot['n'],
                'rows': [{'name': AREA_KO.get(r['k'], r['k']) if key == 'i.area' else r['k'], 'amount': r2(r['v']), 'count': r['n']} for r in rs[:15 if a.get('by') != 'month' else 36]]}
    if name == 'income':
        key = 'substr(date, 1, 7)' if a.get('by') != 'source' else 'merchant'
        rs = rows("SELECT %s AS k, sum(total) AS v, count(*) AS n FROM transactions WHERE type = 'income' AND currency = 'CAD' AND date BETWEEN ? AND ? "
                  "GROUP BY 1 ORDER BY %s" % (key, '1' if key != 'merchant' else '2 DESC'), [s, e])
        return {'start': s, 'end': e, 'total': r2(sum(r['v'] for r in rs)), 'rows': [{'name': r['k'], 'amount': r2(r['v']), 'count': r['n']} for r in rs[:36]]}
    if name == 'transactions':
        q, p2 = 'SELECT t.date, t.merchant, sum(i.amount) AS v, list(DISTINCT i.area) AS areas ' + base, list(p)
        if a.get('text'):
            q += ' AND t.merchant ILIKE ?'
            p2.append('%' + str(a['text'])[:40] + '%')
        q += ' GROUP BY t.id, t.date, t.merchant'
        if a.get('min_amount'):
            q += ' HAVING sum(i.amount) >= ?'
            p2.append(float(a['min_amount']))
        q += ' ORDER BY ' + ('t.date DESC' if a.get('sort') == 'date' else 'v DESC') + ' LIMIT %d' % max(1, min(int(a.get('limit') or 10), 20))
        return {'start': s, 'end': e, 'rows': [{'date': r['date'], 'merchant': r['merchant'], 'amount': r2(r['v']),
                                                'category': ', '.join(AREA_KO.get(x, x) for x in r['areas'] or [])} for r in rows(q, p2)]}
    if name == 'compare_spending':
        def by(st, en):
            return {r['k']: r2(r['v']) for r in rows("SELECT i.area AS k, sum(i.amount) AS v FROM items i JOIN transactions t ON t.id = i.tx_id "
                                                    "WHERE t.type = 'expense' AND t.currency = 'CAD' AND t.date BETWEEN ? AND ? GROUP BY 1", [st, en])}
        pa = (llm_day(a.get('a_start')), llm_day(a.get('a_end'), True))
        pb = (llm_day(a.get('b_start')), llm_day(a.get('b_end'), True))
        x, y = by(*pa), by(*pb)
        # 말로도 적어 준다 (모델이 부호를 헷갈리지 않게): 'b가 a보다 $X 많음/적음'
        word = lambda d: ('같음' if not d else '%s~%s 지출이 %s~%s보다 $%s %s' % (pb[0], pb[1], pa[0], pa[1], '{:,.2f}'.format(abs(d)), '많음' if d > 0 else '적음'))
        out = []
        for k in set(x) | set(y):
            d = r2(y.get(k, 0.0) - x.get(k, 0.0))
            out.append({'category': AREA_KO.get(k, k), 'a': x.get(k, 0.0), 'b': y.get(k, 0.0), 'diff_b_minus_a': d, 'change': word(d)})
        da, db = (dt.date.fromisoformat(pa[1][:8] + '28') - dt.date.fromisoformat(pa[0])).days, (dt.date.fromisoformat(pb[1][:8] + '28') - dt.date.fromisoformat(pb[0])).days
        tb = r2(sum(y.values()) - sum(x.values()))
        return {'a': {'start': pa[0], 'end': pa[1]}, 'b': {'start': pb[0], 'end': pb[1]}, 'total_a': r2(sum(x.values())), 'total_b': r2(sum(y.values())),
                'total_change': word(tb), 'note': '두 기간 길이가 많이 다름: 그대로 비교하면 안 됨' if abs(da - db) > 20 else '',
                'rows': sorted(out, key=lambda r: -abs(r['diff_b_minus_a']))}
    if name == 'investments':
        inv = invest_data()
        if not inv:
            return {'accounts': []}
        accts = [{'account': x['label'], 'value': x.get('live') or x.get('value'), 'book': x.get('book'), 'unrealized': x.get('unrealized')} for x in inv['accounts']]
        hs = sorted([h for h in inv['portfolio']['holdings'] if h.get('value')], key=lambda h: -h['value'])[:10] if inv.get('portfolio') else []
        return {'total': r2(sum(x['value'] or 0 for x in accts)), 'accounts': accts,
                'top_holdings': [{'symbol': h['symbol'], 'account': h['account'], 'value': h['value'], 'unrealized': h.get('unrealized')} for h in hs]}
    if name == 'net_worth':
        # 화면의 순자산과 같은 재료: 은행 현금 + 투자 계좌 + 회사 복리후생(마지막 명세서 끝 값) − 카드 갚을 돈
        w = {k: v['series'][-1]['v'] for k, v in wealth_data().items() if v.get('series')}
        inv = invest_data()
        invest = r2(sum((x.get('live') or x.get('value') or 0) for x in inv['accounts'])) if inv else 0.0
        sl = plan_data()
        plan = sl['quarters'][-1]['close'] if sl else 0.0
        parts = {'chequing': w.get('chequing', 0.0), 'investments': invest, 'company_benefits': plan, 'card_owed': -w.get('card', 0.0)}
        avg = rows("SELECT sum(i.amount) / 3 AS v FROM items i JOIN transactions t ON t.id = i.tx_id WHERE t.type = 'expense' AND t.currency = 'CAD' "
                   "AND t.date >= ? AND t.date < ?", [(dt.date.today().replace(day=1) - dt.timedelta(days=85)).replace(day=1).isoformat(), dt.date.today().replace(day=1).isoformat()])[0]['v']
        return {'asof': dt.date.today().isoformat(), 'net_worth': r2(sum(parts.values())), 'parts': parts, 'company_benefits_value_date': sl['quarters'][-1]['end'] if sl else None,
                'avg_monthly_spending_last_3_full_months': r2(avg or 0),
                'rent_new': settings().get('rent_amount'), 'rent_new_from': settings().get('rent_from')}
    if name == 'cash_balances':
        w = wealth_data()
        return {k: {'balance': v['series'][-1]['v'], 'date': v['series'][-1]['d']} for k, v in w.items() if v.get('series')}
    raise ValueError('없는 도구: ' + str(name)[:40])


LLM_JOBS = {}


def llmStatus():
    import llm
    s = settings()
    try:
        models = llm.local_models()
    except Exception:
        return {'running': False, 'models': [], 'model': s.get('llm_model') or llm.DEFAULT_MODEL}
    return {'running': True, 'models': models, 'model': s.get('llm_model') or llm.DEFAULT_MODEL}


def askLLM(question, history=None):
    import llm
    model = settings().get('llm_model') or llm.DEFAULT_MODEL
    llm.check_model(model)
    jid = uid()
    LLM_JOBS[jid] = {'done': False, 'started': time.time()}

    def tool(name, args):
        with DB_LOCK:
            return llm_tool(name, args)

    def work():
        try:
            out = llm.ask(question, history, tool, model, dt.date.today().isoformat())
            LLM_JOBS[jid] = dict(out, done=True, started=LLM_JOBS[jid]['started'], secs=round(time.time() - LLM_JOBS[jid]['started'], 1), model=model)
        except Exception as e:  # 오류 종류만 (질문, 금액은 남기지 않는다)
            LLM_JOBS[jid] = {'done': True, 'started': time.time(), 'error': type(e).__name__ + ': ' + str(e)[:120]}
    for k in [k for k, v in LLM_JOBS.items() if time.time() - v.get('started', time.time()) > 900]:
        LLM_JOBS.pop(k, None)
    threading.Thread(target=work, daemon=True).start()
    return jid


def llmJob(jid):
    j = LLM_JOBS.get(jid)
    if not j:
        return {'done': True, 'error': 'gone'}
    if j['done']:
        LLM_JOBS.pop(jid, None)
    return j


API = {f.__name__: f for f in (llmStatus, askLLM, llmJob, opsStatus,recatList, recatApply, recatForget, getBootstrap, getHome, getLedger, listBank, importBankLines, ignoreBankLines, getTransaction, saveTransaction,
                              deleteTransaction, saveSettings, statementLines, rereadStatement, processQueue, extractQueue, rejectQueue,
                              uploadStatement, importStatementCsv, processPending, dedupBank, linkBankLine)}


# ---------------------------------------------------------------- 웹 서버 (이 컴퓨터에서만: 127.0.0.1)
SHIM = """<script>
// Apps Script의 google.script.run 대신 로컬 서버(/api/이름)를 부른다. 화면 코드는 그대로 둔다.
(function () {
  function make(ok, bad) {
    return new Proxy({}, { get: function (_, name) {
      if (name === 'withSuccessHandler') return function (f) { return make(f, bad); };
      if (name === 'withFailureHandler') return function (f) { return make(ok, f); };
      return function () {
        var args = Array.prototype.slice.call(arguments);
        fetch('/api/' + name, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(args) })
          .then(function (r) { return r.json(); })
          .then(function (j) { if (!j.ok && j.error === 'err_auth') { location.reload(); return; } if (!j.ok) throw new Error(j.error); if (ok) ok(j.value); })
          .catch(function (e) { if (bad) bad(e); });
      };
    } });
  }
  window.google = { script: { run: make(null, null), url: null } };
})();
</script>
"""


# Favicon: web/icon.png if you add one, otherwise the pig emoji.
ICON = ('<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22%3E'
        '%3Ctext y=%22.9em%22 font-size=%2290%22%3E%F0%9F%90%B7%3C/text%3E%3C/svg%3E">')


def page():
    html = open(INDEX, encoding='utf-8').read()
    head = ('<meta name="viewport" content="width=device-width, initial-scale=1"><title>Ledger Piggy</title>' + ICON)
    return html.replace('<script>', head + SHIM + '<script>', 1)


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def local_host(self):
        # 주소창 이름이 localhost/127.0.0.1일 때만 받는다. 악성 웹페이지가 자기 도메인을 127.0.0.1로 돌려 이 앱을 부르는 것(DNS 리바인딩)을 막는다.
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0].strip('[]').lower()
        return host in ('localhost', '127.0.0.1', '::1')

    def do_GET(self):
        if not self.local_host():
            return self.send(403, b'forbidden', 'text/plain')
        if self.path in ('/icon.png', '/favicon.ico'):  # optional app icon: put your own web/icon.png
            p = os.path.join(ROOT, 'web', 'icon.png')
            if os.path.exists(p):
                return self.send(200, open(p, 'rb').read(), 'image/png')
        if self.path == '/ping':
            return self.send(200, b'ledger', 'text/plain')
        if self.path == '/quit':  # 끄기는 로그인한 사람만 (2단계 확인이 꺼져 있으면 누구나)
            if not self.authed():
                return self.send(403, b'login required', 'text/plain')
            self.send(200, 'Ledger를 껐습니다.'.encode('utf-8'), 'text/plain; charset=utf-8')
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if self.path in ('/', '/index.html') or self.path.startswith('/?'):
            if not self.authed():
                return self.send(200, auth.LOGIN_PAGE.encode('utf-8'), 'text/html; charset=utf-8')
            html = page()
            if auth.enabled(DATA):
                html = html.replace('<script>', auth.IDLE_SCRIPT + '<script>', 1)
            return self.send(200, html.encode('utf-8'), 'text/html; charset=utf-8')
        if not self.authed():
            return self.send(403, b'login required', 'text/plain')
        if self.path.startswith('/file/'):
            st = rows('SELECT file FROM statements WHERE id = ?', [self.path[6:]])
            if st:
                p = os.path.join(ROOT, st[0]['file'])
                return self.send(200, open(p, 'rb').read(), 'application/pdf' if p.lower().endswith('.pdf') else 'text/plain; charset=utf-8')
        self.send(404, b'not found', 'text/plain')

    def authed(self):
        return not auth.enabled(DATA) or auth.valid(self.headers.get('Cookie'))

    def do_POST(self):
        if not self.local_host():
            return self.send(403, b'forbidden', 'text/plain')
        if self.path.startswith('/auth/'):
            return self.auth_post(self.path[6:])
        if not self.authed():
            return self.send(200, b'{"ok": false, "error": "err_auth"}', 'application/json')
        name = self.path[5:] if self.path.startswith('/api/') else ''
        fn = API.get(name)
        if not fn:
            return self.send(404, b'{}', 'application/json')
        try:
            args = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'[]')
            with DB_LOCK:
                db.execute('BEGIN')
                try:
                    value = fn(*args)
                    db.execute('COMMIT')
                except Exception:
                    db.execute('ROLLBACK')
                    raise
            body = {'ok': True, 'value': value}
        except Exception as e:
            body = {'ok': False, 'error': str(e) if re.fullmatch(r'err_\w+', str(e)) else 'err_server: ' + str(e)[:200]}
        self.send(200, json.dumps(body, default=str, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8')

    def auth_post(self, what):
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        out, cookie = {'status': 'off'}, None
        if what == 'send' and auth.enabled(DATA):
            try:
                out['status'] = auth.send_code(DATA)
            except Exception:
                out['status'] = 'fail'
        elif what == 'verify' and auth.enabled(DATA):
            token, status = auth.verify((json.loads(body or b'{}') or {}).get('code', ''))
            out['status'] = status
            if token:
                cookie = 'ledger_session=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=%d' % (token, auth.SESSION_TTL)
        elif what == 'touch':  # 화면에서 손을 움직이는 동안 잠기지 않게
            out['status'] = 'ok' if self.authed() else 'expired'
        elif what == 'logout':
            auth.logout(self.headers.get('Cookie'))
            out['status'] = 'ok'
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass  # 요청 로그에 금액, 상호가 섞이지 않게 남기지 않는다


def backup():
    # 하루 한 번, 켜기 전에 DB를 복사해 둔다 (최근 14개만). 열려 있는 동안 복사하면 깨질 수 있어서 연결 전에 한다.
    src = os.path.join(DATA, 'ledger.duckdb')
    folder = os.path.join(DATA, 'backup')
    if not os.path.exists(src):
        return
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, 'ledger-%s.duckdb' % dt.date.today().strftime('%Y%m%d'))
    if not os.path.exists(dst):
        try:
            import shutil
            shutil.copy2(src, dst)
        except OSError:
            return
    for old in sorted(f for f in os.listdir(folder) if f.startswith('ledger-'))[:-14]:
        os.remove(os.path.join(folder, old))
    # 다른 곳(USB·외장 디스크)에도: 설정의 backup_dir가 꽂혀 있으면 오늘 백업을 거기에 복사 (거기도 14개만)
    try:
        out = json.load(open(SETTINGS_FILE(), encoding='utf-8')).get('backup_dir') if os.path.exists(SETTINGS_FILE()) else None
        if out and os.path.isdir(out) and not os.path.exists(os.path.join(out, os.path.basename(dst))):
            import shutil
            shutil.copy2(dst, os.path.join(out, os.path.basename(dst)))
            for old in sorted(f for f in os.listdir(out) if f.startswith('ledger-'))[:-14]:
                os.remove(os.path.join(out, old))
    except (OSError, ValueError):
        pass


def running():
    try:
        return urllib.request.urlopen('http://127.0.0.1:%d/ping' % PORT, timeout=1).read() == b'ledger'
    except Exception:
        return False


def open_window():
    # Edge 앱 창(주소창 없음)으로 열어 프로그램처럼 보이게 한다. Edge가 없으면 기본 브라우저.
    url = 'http://localhost:%d' % PORT
    for p in (r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe', r'C:\Program Files\Microsoft\Edge\Application\msedge.exe'):
        if os.path.exists(p):
            subprocess.Popen([p, '--app=' + url])
            return
    webbrowser.open(url)


def main():
    # --open: 바로가기(Ledger.lnk)가 부른다. 이미 켜져 있으면 창만 열고, 아니면 서버를 켠 뒤 창을 연다 (pythonw라 콘솔 창이 없다).
    if '--open' in sys.argv and running():
        open_window()
        return
    os.makedirs(DATA, exist_ok=True)
    os.makedirs(STATEMENTS, exist_ok=True)  # put your downloaded statements here (subfolders are fine)
    backup()
    if sys.stdout is None:  # pythonw: 오류만 파일에 남긴다 (금액, 상호는 쓰지 않는다)
        sys.stdout = sys.stderr = open(os.path.join(DATA, 'server.log'), 'a', encoding='utf-8')
    connect()
    server = HTTPServer(('127.0.0.1', PORT), Handler)
    threading.Thread(target=remind_loop, daemon=True).start()
    if '--open' in sys.argv:
        open_window()  # 새 명세서는 화면이 열릴 때(getBootstrap) 읽는다
    else:
        print('statements read:', scan())
    print('Ledger: http://localhost:%d  (stop: http://localhost:%d/quit)' % (PORT, PORT), flush=True)  # 콘솔 인코딩 문제로 영어만
    server.serve_forever()


if __name__ == '__main__':
    main()
