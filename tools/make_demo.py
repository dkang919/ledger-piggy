# Build a demo ledger from made-up data. Every merchant, person, account, fund, price and exchange rate here is invented.
#   python tools/make_demo.py               → demo/statements/ (files in the standard formats) read into demo/data/ledger.duckdb
#   python tools/make_demo.py --serve       → that demo at http://127.0.0.1:8791 (no login, no price downloads)
#   options: --lang en|ko (screen language, default en), --months N (default 24), --seed N
# The files go through the same importers as your own statements, so the demo is also a worked example of
# docs/IMPORT_FORMATS.md. Fund prices and USD/CAD rates are generated here as well: nothing is downloaded and
# no real ticker appears (funds are GLOBAL1, USIDX1, BOND1).
import argparse
import csv
import datetime as dt
import math
import os
import random
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEMO = os.path.join(ROOT, 'demo')
PORT = 8791


def load_app():
    # The app reads its folders from the environment when it is imported, so set them first
    # (and again on the module, in case it was imported already, as in the tests).
    data, statements = os.path.join(DEMO, 'data'), os.path.join(DEMO, 'statements')
    os.environ['LEDGER_DATA'], os.environ['LEDGER_STATEMENTS'] = data, statements
    sys.path.insert(0, os.path.join(ROOT, 'ledger'))
    import app
    app.DATA, app.STATEMENTS = data, statements
    app.refresh_market = lambda *a, **k: None  # no downloads: demo prices are made up below
    app.auth.enabled = lambda *a, **k: False   # no login for the demo
    return app


# ---------------------------------------------------------------- made-up world
CHEQUING, SAVINGS, CARD = 'Maple Chequing', 'Maple Savings', 'Maple Visa'
TFSA, RRSP, NONREG = 'Demo TFSA', 'Demo RRSP', 'Demo Investing'
FUNDS = {  # symbol: (name, currency, start price, daily drift, daily volatility)
    'GLOBAL1': ('Demo Global Equity Fund', 'CAD', 30.0, 0.00040, 0.009),
    'USIDX1': ('Demo US Index Fund', 'USD', 250.0, 0.00045, 0.010),
    'BOND1': ('Demo Bond Fund', 'CAD', 20.0, 0.00005, 0.002),
}
GROCERY = ['GREENLEAF GROCER #102', 'SUNRISE SUPERMARKET', 'HARBOUR FOODMART']
EAT_OUT = ['BLUE DOOR CAFE', 'GOLDEN NOODLE HOUSE', 'CORNER PIZZA KITCHEN', 'MORNING COFFEE BAR', 'HANA SUSHI BAR']
SHOPPING = ['NORTHWIND CLOTHING', 'PIXEL ONLINE STORE']
FRIENDS = ['ALEX K', 'JAMIE L', 'SAM R']


class World:
    def __init__(self, months, seed):
        self.rnd = random.Random(seed)
        self.today = dt.date.today()
        first = self.today.replace(day=1)
        self.months = []
        d = first
        for _ in range(months):
            d = (d - dt.timedelta(days=1)).replace(day=1)
            self.months.append(d)
        self.months.reverse()
        self.cutoff = (self.today - dt.timedelta(days=1)).isoformat()  # data runs to yesterday, like a download made today
        if self.today.day > 1:
            self.months.append(first)  # this month so far
        self.start = self.months[0]
        self.market()

    # ---- prices and USD/CAD, weekdays only
    def market(self):
        rnd = self.rnd
        px = {s: f[2] for s, f in FUNDS.items()}
        self.prices = {s: {} for s in FUNDS}
        self.fx = {}
        rate = 1.36
        d = self.start
        while d <= self.today:
            shock = rnd.gauss(0, 1)
            for s, (_, _, _, drift, vol) in FUNDS.items():
                px[s] *= 1 + drift + vol * (0.7 * shock + 0.7 * rnd.gauss(0, 1)) * (0.2 if s == 'BOND1' else 1)
            rate = min(1.44, max(1.32, rate + rnd.gauss(0, 0.0025)))
            if d.weekday() < 5:
                for s in FUNDS:
                    self.prices[s][d.isoformat()] = round(px[s], 2)
                self.fx[d.isoformat()] = round(rate, 4)
            d += dt.timedelta(days=1)
        self.last_day = max(self.fx)

    def price(self, sym, d):
        tab = self.prices[sym]
        return tab[max(k for k in tab if k <= d)]

    def rate(self, d):
        return self.fx[max(k for k in self.fx if k <= d)]


def day(m0, n):
    # The n-th day of the month (1-based), moved to the next weekday when it falls on a weekend.
    d = m0 + dt.timedelta(days=n - 1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d.isoformat()


def month_end(m0):
    return (m0.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)


# ---------------------------------------------------------------- bank and card statements (standard bank CSV)
def bank_files(w, folder):
    rnd = w.rnd
    cheq, sav, owed = 4200.0, 9000.0, 860.0
    for i, m0 in enumerate(w.months):
        m1 = min(month_end(m0), dt.date.fromisoformat(w.cutoff))
        frac = m1.day / month_end(m0).day  # this month so far: fewer lines
        season = 1 + 0.15 * math.sin((m0.month - 3) / 12 * 2 * math.pi)
        rd = lambda: (m0 + dt.timedelta(days=rnd.randint(0, m1.day - 1))).isoformat()  # purchases happen on any day, weekends too (bills and pay stay on weekdays)
        k = lambda lo, hi: round(rnd.randint(lo, hi) * frac)

        card = [(rd(), rnd.choice(GROCERY), -rnd.uniform(25, 110) * season) for _ in range(k(6, 9))]
        card += [(rd(), rnd.choice(EAT_OUT), -rnd.uniform(9, 55)) for _ in range(k(5, 9))]
        card += [(rd(), 'CITY TRANSIT FARE', -3.35) for _ in range(k(8, 14))]
        card += [(day(m0, 4), 'STREAMFLIX STREAMING', -16.99), (day(m0, 11), 'TUNEBOX STREAMING', -10.99), (day(m0, 2), 'IRONWORKS FITNESS', -45.0)]
        if rnd.random() < 0.4:
            card.append((rd(), 'GALAXY CINEMA', -rnd.uniform(15, 40)))
        if rnd.random() < 0.5:
            card.append((rd(), rnd.choice(SHOPPING), -rnd.uniform(20, 160)))
        if rnd.random() < 0.3:
            card.append((rd(), 'WELLCARE PHARMACY', -rnd.uniform(8, 45)))
        if m0.month in (7, 12):
            card += [(day(m0, 15), 'SKYLARK AIRLINE', -rnd.uniform(350, 700)), (day(m0, 16), 'HARBOURVIEW HOTEL', -rnd.uniform(200, 450))]
        if m0.month == 9:
            card.append((day(m0, 6), 'LEARNWELL ONLINE COURSE', -24.99))
        if m0.month in (1, 5, 10):
            card.append((rd(), 'PAGETURNER BOOKSTORE', -rnd.uniform(15, 50)))
        pay = round(owed, 2)  # pay last month's statement balance in full
        card.append((day(m0, 20), 'PAYMENT - THANK YOU', pay))

        salary = 2250.0 if i < 12 else 2340.0
        ch = [(day(m0, 1), 'PRE-AUTHORIZED PAYMENT OAKWOOD RENT', -1650.0), (day(m0, 3), 'ONLINE TRANSFER TO ' + TFSA.upper(), -500.0),
              (day(m0, 5), 'ONLINE TRANSFER TO SAVINGS', -300.0), (day(m0, 9), 'PRE-AUTHORIZED PAYMENT CITY HYDRO', -rnd.uniform(55, 95) * season),
              (day(m0, 12), 'PRE-AUTHORIZED PAYMENT NORTHSTAR INSURANCE', -42.5), (day(m0, 14), 'PRE-AUTHORIZED PAYMENT BRIGHTWAVE UTILITIES', -80.0),
              (day(m0, 15), 'DEMO CORP PAYROLL', salary), (day(m0, 16), 'ONLINE TRANSFER TO ' + RRSP.upper(), -300.0),
              (day(m0, 20), 'MAPLE VISA PAYMENT', -pay), (day(m0, 28), 'DEMO CORP PAYROLL', salary), (month_end(m0).isoformat(), 'MONTHLY FEE', -4.95)]
        if rnd.random() < 0.4:
            ch.append((rd(), 'E-TRANSFER SENT ' + rnd.choice(FRIENDS), -round(rnd.uniform(18, 45), 2)))
        if rnd.random() < 0.2:
            ch.append((rd(), 'E-TRANSFER AUTODEPOSIT ' + rnd.choice(FRIENDS), round(rnd.uniform(15, 40), 2)))
        if m0.month == 4:
            ch.append((day(m0, 22), 'FED GOVT DEPOSIT', 640.0))
        if m0.month == 11:
            ch.append((rd(), 'ATM WITHDRAWAL', -100.0))

        sv = [(day(m0, 5), 'ONLINE TRANSFER FROM CHEQUING', 300.0)]
        if i == 0:
            sv.append((day(m0, 7), 'ONLINE TRANSFER TO ' + NONREG.upper(), -5000.0))
        sv.append((month_end(m0).isoformat(), 'INTEREST EARNED', round(sav * 0.002, 2)))

        cheq = write_bank(folder, 'maple-chequing', m0, CHEQUING, 'chequing', ch, cheq, +1, m1)
        sav = write_bank(folder, 'maple-savings', m0, SAVINGS, 'savings', sv, sav, +1, m1)
        owed = write_bank(folder, 'maple-visa', m0, CARD, 'card', card, owed, -1, m1)


def write_bank(folder, stem, m0, account, acct_type, lines, bal, sign, until):
    # One month of one account, oldest first, with the balance after each line (card: amount owed, so a purchase raises it).
    lines = sorted(((d, desc, round(a, 2)) for d, desc, a in lines if d <= until.isoformat()), key=lambda x: x[0])
    path = os.path.join(folder, '%s-%s.csv' % (stem, m0.strftime('%Y-%m')))
    with open(path, 'w', newline='', encoding='utf-8') as f:
        f.write('# period: %s %s\r\n' % (m0.isoformat(), until.isoformat()))  # the days this file covers (csv writes \r\n too)
        out = csv.writer(f)
        out.writerow(['date', 'description', 'amount', 'account', 'account_type', 'balance'])
        for d, desc, a in lines:
            bal = round(bal + sign * a, 2)
            out.writerow([d, desc, '%.2f' % a, account, acct_type, '%.2f' % bal])
    return bal


# ---------------------------------------------------------------- brokerage (standard brokerage CSV: activity + holdings)
class Book:
    def __init__(self, w):
        self.w = w
        self.rows = []

    def add(self, d, account, acct_type, typ, amount, currency='CAD', symbol='', qty=None, price=None, fx=None, desc=''):
        if d > self.w.cutoff:
            return
        self.rows.append({'date': d, 'account': account, 'account_type': acct_type, 'type': typ, 'symbol': symbol,
                          'quantity': qty, 'price': price, 'amount': round(amount, 2), 'currency': currency, 'fx_rate': fx, 'description': desc})

    def state(self, account, until):
        # Cash by currency, shares and average book cost (in the fund's currency) from the rows up to a date.
        cash, qty, book = {}, {}, {}
        for r in sorted((r for r in self.rows if r['account'] == account and r['date'] <= until), key=lambda r: r['date']):
            t, a, c, s = r['type'], r['amount'], r['currency'], r['symbol']
            if t == 'buy':
                cash[c] = cash.get(c, 0) - abs(a)
                qty[s] = qty.get(s, 0) + r['quantity']
                book[s] = book.get(s, 0) + abs(a)
            elif t == 'sell':
                cash[c] = cash.get(c, 0) + abs(a)
                avg = book[s] / qty[s]
                qty[s] -= r['quantity']
                book[s] -= avg * r['quantity']
            elif t in ('fx', 'internal', 'other'):
                cash[c] = cash.get(c, 0) + a
            elif t in ('withdrawal', 'transfer_out', 'fee', 'tax'):
                cash[c] = cash.get(c, 0) - abs(a)
            else:
                cash[c] = cash.get(c, 0) + abs(a)
        return cash, qty, book

    def buy(self, d, account, acct_type, sym, budget):
        name, ccy = FUNDS[sym][0], FUNDS[sym][1]
        px = self.w.price(sym, d)
        n = math.floor(budget / px)
        if n > 0:
            self.add(d, account, acct_type, 'buy', n * px, ccy, sym, n, px, desc='BUY ' + name.upper())
        return n


def invest_files(w, folder):
    rnd, book = w.rnd, Book(w)
    for i, m0 in enumerate(w.months):
        # TFSA: 500 from chequing every month, all into the global equity fund; distributions each quarter.
        d = day(m0, 3)
        book.add(d, TFSA, 'tfsa', 'deposit', 500.0, desc='CONTRIBUTION')
        cash, _, _ = book.state(TFSA, d)
        book.buy(d, TFSA, 'tfsa', 'GLOBAL1', cash.get('CAD', 0))
        if m0.month in (3, 6, 9, 12):
            _, q, _ = book.state(TFSA, day(m0, 24))
            dv = round(q.get('GLOBAL1', 0) * w.price('GLOBAL1', day(m0, 24)) * 0.0045, 2)
            if dv:
                book.add(day(m0, 24), TFSA, 'tfsa', 'dividend', dv, 'CAD', 'GLOBAL1', desc='DISTRIBUTION GLOBAL1')
                cash, _, _ = book.state(TFSA, day(m0, 25))
                book.buy(day(m0, 25), TFSA, 'tfsa', 'GLOBAL1', cash.get('CAD', 0))

        # RRSP: 300 every month; each quarter the CAD cash is changed to USD and goes into the US index fund.
        d = day(m0, 16)
        book.add(d, RRSP, 'rrsp', 'deposit', 300.0, desc='CONTRIBUTION')
        if m0.month in (3, 6, 9, 12):
            cash, _, _ = book.state(RRSP, d)
            cad, r = round(cash.get('CAD', 0), 2), w.rate(d)
            if cad > 0:
                usd = round(cad / r, 2)
                book.add(d, RRSP, 'rrsp', 'fx', -cad, 'CAD', fx=r, desc='CURRENCY EXCHANGE CAD TO USD')
                book.add(d, RRSP, 'rrsp', 'fx', usd, 'USD', fx=r, desc='CURRENCY EXCHANGE CAD TO USD')
            cash, _, _ = book.state(RRSP, d)
            book.buy(d, RRSP, 'rrsp', 'USIDX1', cash.get('USD', 0))
            _, q, _ = book.state(RRSP, day(m0, 26))
            dv = round(q.get('USIDX1', 0) * w.price('USIDX1', day(m0, 26)) * 0.0035, 2)
            if dv:
                book.add(day(m0, 26), RRSP, 'rrsp', 'dividend', dv, 'USD', 'USIDX1', desc='DIVIDEND USIDX1')

        # Non-registered: one 5,000 move from savings at the start, a bond fund paying monthly, a little US fund later
        # (15% US withholding shows up here), and one sale to show realized gains.
        if i == 0:
            d = day(m0, 7)
            book.add(d, NONREG, 'nonreg', 'deposit', 5000.0, desc='TRANSFER FROM BANK')
            book.buy(d, NONREG, 'nonreg', 'BOND1', 4900)
            book.add(d, NONREG, 'nonreg', 'fee', 4.95, desc='TRADE COMMISSION')
        if i == 6:
            d = day(m0, 10)
            r = w.rate(d)
            book.add(d, NONREG, 'nonreg', 'fx', -60.0, 'CAD', fx=r, desc='CURRENCY EXCHANGE CAD TO USD')
            book.add(d, NONREG, 'nonreg', 'fx', round(60.0 / r, 2), 'USD', fx=r, desc='CURRENCY EXCHANGE CAD TO USD')
            _, q, _ = book.state(NONREG, d)
            n = math.floor(q.get('BOND1', 0) * 0.3)
            px = w.price('BOND1', d)
            book.add(d, NONREG, 'nonreg', 'sell', n * px, 'CAD', 'BOND1', n, px, desc='SELL DEMO BOND FUND')
            book.add(d, NONREG, 'nonreg', 'fee', 4.95, desc='TRADE COMMISSION')
            cash, _, _ = book.state(NONREG, d)
            cad = round(cash.get('CAD', 0) - 50, 2)
            usd = round(cad / r, 2)
            book.add(d, NONREG, 'nonreg', 'fx', -cad, 'CAD', fx=r, desc='CURRENCY EXCHANGE CAD TO USD')
            book.add(d, NONREG, 'nonreg', 'fx', usd, 'USD', fx=r, desc='CURRENCY EXCHANGE CAD TO USD')
            cash, _, _ = book.state(NONREG, d)
            book.buy(d, NONREG, 'nonreg', 'USIDX1', cash.get('USD', 0))
            book.add(d, NONREG, 'nonreg', 'fee', 4.95, desc='TRADE COMMISSION')
        _, q, _ = book.state(NONREG, day(m0, 27))
        if q.get('BOND1'):
            book.add(day(m0, 27), NONREG, 'nonreg', 'dividend', round(q['BOND1'] * w.price('BOND1', day(m0, 27)) * 0.003, 2), 'CAD', 'BOND1',
                     desc='DISTRIBUTION BOND1')
        if q.get('USIDX1') and m0.month in (3, 6, 9, 12):
            dv = round(q['USIDX1'] * w.price('USIDX1', day(m0, 26)) * 0.0035, 2)
            book.add(day(m0, 26), NONREG, 'nonreg', 'dividend', dv, 'USD', 'USIDX1', desc='DIVIDEND USIDX1')
            book.add(day(m0, 26), NONREG, 'nonreg', 'tax', round(dv * 0.15, 2), 'USD', 'USIDX1', desc='US WITHHOLDING TAX')

    cols = ['date', 'account', 'account_type', 'type', 'symbol', 'quantity', 'price', 'amount', 'currency', 'fx_rate', 'description']
    with open(os.path.join(folder, 'demo-brokerage-activity.csv'), 'w', newline='', encoding='utf-8') as f:
        out = csv.DictWriter(f, cols)
        out.writeheader()
        for r in sorted(book.rows, key=lambda r: (r['date'], r['account'])):
            out.writerow({k: ('' if r[k] is None else r[k]) for k in cols})

    # Holdings on two days (about six months ago and the latest market day): the app checks its rebuilt values against these.
    mid = w.months[len(w.months) - 6]
    for d in (max(k for k in w.fx if k <= month_end(mid).isoformat()), w.last_day):
        with open(os.path.join(folder, 'demo-brokerage-holdings-%s.csv' % d), 'w', newline='', encoding='utf-8') as f:
            out = csv.writer(f)
            out.writerow(['date', 'account', 'account_type', 'symbol', 'name', 'quantity', 'currency', 'market_value', 'book_cost', 'fx_rate'])
            for account, typ in ((TFSA, 'tfsa'), (RRSP, 'rrsp'), (NONREG, 'nonreg')):
                cash, qty, cost = book.state(account, d)
                for s, n in sorted(qty.items()):
                    if n > 1e-9:
                        name, ccy = FUNDS[s][0], FUNDS[s][1]
                        out.writerow([d, account, typ, s, name, n, ccy, '%.2f' % (n * w.price(s, d)), '%.2f' % cost[s], w.rate(d) if ccy == 'USD' else ''])
                for c, v in sorted(cash.items()):
                    if abs(v) >= 0.005:
                        out.writerow([d, account, typ, 'CASH', 'Cash', '', c, '%.2f' % v, '', w.rate(d) if c == 'USD' else ''])
    return book


# ---------------------------------------------------------------- company benefits (standard benefits CSV)
def plan_file(w, folder):
    rnd = w.rnd
    quarters, d = [], w.start
    while d.month not in (1, 4, 7, 10) or d.day != 1:
        d += dt.timedelta(days=1)
    while True:
        end = (d.replace(day=1) + dt.timedelta(days=95)).replace(day=1) - dt.timedelta(days=1)
        if end >= w.today:
            break
        quarters.append((d, end))
        d = end + dt.timedelta(days=1)
    if not quarters:  # too short a demo for a whole quarter
        return
    value = {'Savings plan': 12000.0, 'Pension plan': 8000.0}
    with open(os.path.join(folder, 'demo-company-benefits.csv'), 'w', newline='', encoding='utf-8') as f:
        out = csv.writer(f)
        out.writerow(['start', 'end', 'plan', 'opening_value', 'my_contributions', 'employer_contributions', 'dividends', 'gains', 'closing_value'])
        for a, b in quarters:
            mood = rnd.gauss(0.015, 0.03)
            for plan, (mine, emp) in (('Savings plan', (1350.0, 675.0)), ('Pension plan', (0.0, 900.0))):
                o = value[plan]
                div = round(o * 0.004, 2)
                gain = round(o * (mood + rnd.gauss(0, 0.004)), 2)
                c = round(o + mine + emp + div + gain, 2)
                out.writerow([a.isoformat(), b.isoformat(), plan, '%.2f' % o, '%.2f' % mine, '%.2f' % emp, '%.2f' % div, '%.2f' % gain, '%.2f' % c])
                value[plan] = c


# ---------------------------------------------------------------- build
SETTINGS = {
    'monthly_savings_goal': '1200', 'payment_methods': 'Debit,Credit,Cash', 'friend_etransfer_max': '60',
    'rent_current': '1650', 'rent_amount': '1850', 'rent_from': '2027-03-01', 'deposits': '1650 {start} 2027-02-28 last month rent',
    'goal_target': '250000', 'goal_return': '5', 'idle_rate': '3', 'idle_buffer': '1', 'fx_spread': '1.5',
    'room_TFSA': '14000', 'room_FHSA': '8000', 'room_RRSP': '9500',
}


def build(lang, months, seed):
    if os.path.exists(DEMO):
        shutil.rmtree(DEMO)
    folders = {k: os.path.join(DEMO, 'statements', k) for k in ('bank', 'brokerage', 'benefits')}
    for p in folders.values():
        os.makedirs(p)
    w = World(months, seed)
    bank_files(w, folders['bank'])
    invest_files(w, folders['brokerage'])
    plan_file(w, folders['benefits'])

    app = load_app()
    app.connect()
    s = dict(SETTINGS, language=lang, deposits=SETTINGS['deposits'].format(start=w.start.isoformat()))
    app.saveSettings(s)  # before reading: some rules (small e-Transfers = shared meals) apply while lines come in
    app.db.executemany('INSERT OR REPLACE INTO prices VALUES (?, ?, ?)', [[sym, d, c] for sym, tab in w.prices.items() for d, c in tab.items()])
    app.db.executemany('INSERT OR REPLACE INTO fx VALUES (?, ?)', [[d, r] for d, r in w.fx.items()])
    app.db.execute("INSERT OR REPLACE INTO settings VALUES ('market_fetched', ?)", [dt.datetime.now().isoformat(timespec='seconds')])
    n = app.scan()
    bad = app.rows("SELECT file, error FROM statements WHERE status = 'error' OR NOT checked")
    app.db.close()
    db = os.path.join(DEMO, 'data', 'ledger.duckdb')
    try:
        db = os.path.relpath(db, ROOT)
    except ValueError:  # another drive on Windows: keep the full path
        pass
    print('demo: %d files read into %s' % (n, db))
    if bad:
        sys.exit('demo statements that did not check out: %s' % bad)


def serve():
    from http.server import HTTPServer
    app = load_app()
    app.connect()
    print('demo: http://127.0.0.1:%d' % PORT, flush=True)
    HTTPServer(('127.0.0.1', PORT), app.Handler).serve_forever()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--serve', action='store_true')
    ap.add_argument('--lang', default='en', choices=('en', 'ko'))
    ap.add_argument('--months', type=int, default=24)
    ap.add_argument('--seed', type=int, default=28)  # a made-up market that ends up, so the screens look like a typical year
    a = ap.parse_args()
    if a.serve:
        serve()
    else:
        build(a.lang, a.months, a.seed)
