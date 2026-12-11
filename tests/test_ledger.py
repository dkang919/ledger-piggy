# Tests with made-up data only. Run: python tests/test_ledger.py   (exit code 1 if anything fails)
# Needs duckdb. The PDF test needs pdftotext (poppler) and is skipped without it.
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SAMPLES = os.path.join(ROOT, 'samples')
sys.path.insert(0, os.path.join(ROOT, 'ledger'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import app  # noqa: E402
import importers  # noqa: E402

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
app.refresh_market = lambda *a, **k: None  # tests never download prices
fails, count = [], 0


def check(name, ok):
    global count
    count += 1
    if not ok:
        fails.append(name)
    print(('ok   ' if ok else 'FAIL ') + name)


def fresh():
    # An empty ledger in a temporary folder.
    d = tempfile.mkdtemp()
    app.DATA, app.STATEMENTS = os.path.join(d, 'data'), os.path.join(d, 'statements')
    os.makedirs(app.STATEMENTS)
    app.connect()
    return d


def parse(path):
    text = importers.read_text(path)
    m = importers.find(path, text)
    return m, (m.parse(path, text) if m else None)


def put(name, text):
    p = os.path.join(app.STATEMENTS, name)
    open(p, 'w', encoding='utf-8').write(text)
    return p


print('# rules: line kind, merchant name, category')
check('card payment is a transfer', app.kind_of('PAYMENT - THANK YOU', 500, 'card') == 'payment_to_card')
check('paying the card from chequing is a transfer', app.kind_of('CASHBACK VISA PAYMENT', -612.4, 'chequing') == 'payment_to_card')
check('payroll', app.kind_of('DEMO CORP PAYROLL', 2250, 'chequing') == 'payroll')
check('online transfer is my own money, not an e-Transfer', app.kind_of('ONLINE TRANSFER TO TFSA', -500, 'chequing') == 'transfer')
check('e-Transfer stays an e-Transfer', app.kind_of('E-TRANSFER SENT ALEX K', -25, 'chequing') == 'e_transfer_out')
check('money to a brokerage is a transfer', app.kind_of('Investment QTRADE', -1000, 'chequing') == 'transfer')
check('branch number dropped from merchant', app.merchant_of('GREENLEAF GROCER #102') == 'Greenleaf Grocer')
check('province and city dropped', app.merchant_of('BLUE DOOR CAFE TORONTO ON') == 'Blue Door Cafe')
check('pre-authorized prefix dropped', app.merchant_of('PRE-AUTHORIZED PAYMENT CITY HYDRO') == 'City Hydro')
check('short names stay in capitals', app.merchant_of('ATM WITHDRAWAL') == 'ATM Withdrawal' and app.merchant_of('LCBO #217') == 'LCBO')
area = lambda desc, amount=-10.0, kind='purchase': app.guess_area({'kind': kind, 'amount': amount, 'description': desc, 'merchant': app.merchant_of(desc),
                                                                   'date': '2025-03-02'}, app.my_rules({}), set(), {})
check('grocer → food', area('GREENLEAF GROCER #102') == 'food')
check('transit → transport', area('CITY TRANSIT FARE') == 'transport')
check('rent → home', area('PRE-AUTHORIZED PAYMENT OAKWOOD RENT', -1650, 'bill_payment') == 'home')
check('streaming → leisure', area('STREAMFLIX STREAMING') == 'leisure')
check('bank fee → other (not left for review)', area('MONTHLY FEE', -4.95, 'fee') == 'other')
check('money coming in waits for you', area('FED GOVT DEPOSIT', 640, 'deposit') is None)
check('payroll → income', area('DEMO CORP PAYROLL', 2250, 'payroll') == 'income')

print('# importers: the samples')
m, r = parse(os.path.join(SAMPLES, 'bank-standard.csv'))
check('standard bank CSV detected', m and m.NAME == 'Standard bank CSV')
by = {s['account']: s for s in r or []}
check('one statement per account', set(by) == {'Everyday Chequing', 'Cashback Visa'})
check('period line used', by['Everyday Chequing']['start'] == '2025-03-01' and by['Everyday Chequing']['end'] == '2025-03-31')
check('balances chain → checked', all(s['checked'] for s in by.values()))
check('chequing opening/closing balance', by['Everyday Chequing']['open_bal'] == 4000.0 and by['Everyday Chequing']['close_bal'] == 5712.6)
check('card balance is what is owed', by['Cashback Visa']['open_bal'] == 612.4 and by['Cashback Visa']['close_bal'] == 145.26)

m, r = parse(os.path.join(SAMPLES, 'brokerage-activity.csv'))
check('brokerage activity detected', m and m.NAME == 'Standard brokerage CSV')
acts = {a['account']: a for a in r or []}
check('account types from the file', acts['My TFSA']['type'] == 'tfsa' and acts['My Investing']['type'] == 'nonreg')
buy = next(x for x in acts['My TFSA']['activity'] if x['kind'] == 'buy')
check('a buy takes cash out (sign from the type)', buy['value'] == -481.5 and buy['quantity'] == 15)
tax = next(x for x in acts['My Investing']['activity'] if x['kind'] == 'tax')
check('withholding tax is negative', tax['value'] == -0.4 and tax['currency'] == 'USD')
fx = [x for x in acts['My Investing']['activity'] if x['kind'] == 'fx']
check('fx rows keep their sign and rate', sorted(x['value'] for x in fx) == [-1400.0, 979.02] and all(x['fx'] == 1.43 for x in fx))

m, r = parse(os.path.join(SAMPLES, 'brokerage-holdings.csv'))
h = {a['account']: a['holdings'][0] for a in r or []}
check('holdings detected', m and m.KIND == 'brokerage' and set(h) == {'My TFSA', 'My Investing'})
check('cash rows become cash', h['My Investing']['cash'] == {'CAD': 600.0, 'USD': 227.66} and h['My Investing']['fx']['USD'] == 1.438)

m, r = parse(os.path.join(SAMPLES, 'benefits-quarterly.csv'))
check('company benefits detected', m and m.KIND == 'benefits' and len(r) == 2)
q1 = next(p for p in r if p['start'] == '2025-01-01')
check('plans in one period are added up', q1['open'] == 20000.0 and q1['employer'] == 1575.0 and q1['plans'] == {'Savings plan': 14356.27, 'Pension plan': 9153.52})
check('benefits rows add up → checked', all(p['checked'] for p in r))

m, r = parse(os.path.join(SAMPLES, 'maple', 'maple-export.csv'))
check('example bank importer wins over the generic one', m and m.NAME == 'Maple Bank CSV (example)')
check('Maple CSV: newest-first export, balances chain', r[0]['checked'] and r[0]['open_bal'] == 2000.0 and r[0]['close_bal'] == 3349.25)

if importers.pdftotext():
    m, r = parse(os.path.join(SAMPLES, 'maple', 'maple-chequing-2025-03.pdf'))
    s = r[0] if r else {}
    check('Maple PDF read by the example importer', m and m.NAME == 'Maple Bank PDF (example)')
    check('PDF lines add up to the printed totals', s.get('checked') and s.get('diff_in') == 0 and s.get('diff_out') == 0 and len(s.get('lines', [])) == 7)
else:
    print('skip PDF tests (pdftotext not installed)')

print('# importers: what must not happen')
d = tempfile.mkdtemp()
p = os.path.join(d, 'bank-with-type.csv')
open(p, 'w').write('date,description,amount,account,type\n2025-03-02,SHOP,-5.00,Chequing,debit\n')
m, _ = parse(p)
check('a bank CSV with its own "type" column is not taken for investments', m and m.KIND == 'bank')
p = os.path.join(d, 'broken.csv')
open(p, 'w').write('date,description,amount,account,balance\n2025-03-01,A,-10.00,Chequing,90.00\n2025-03-02,B,-10.00,Chequing,70.00\n')
_, r = parse(p)
check('a missing line breaks the balance chain → flagged', r and not r[0]['checked'])
p = os.path.join(d, 'wrong-date.csv')
open(p, 'w').write('date,description,amount,account\n03/02/2025,A,-10.00,Chequing\n')
_, _, err = app.read_file(p)
check('dates that are not YYYY-MM-DD are refused', err == 'err_csv_format')
p = os.path.join(d, 'other.csv')
open(p, 'w').write('when,what,how much\n2025-03-02,A,-10\n')
_, _, err = app.read_file(p)
check('unknown format is reported, not guessed', err == 'err_unknown_format')
real = importers.pdftotext, importers.pdf_text
importers.pdftotext, importers.pdf_text = (lambda: None), (lambda path: '')
_, _, err = app.read_file(os.path.join(SAMPLES, 'maple', 'maple-chequing-2025-03.pdf'))
importers.pdftotext, importers.pdf_text = real
check('PDF without pdftotext says so', err == 'err_no_pdftotext')
shutil.rmtree(d, ignore_errors=True)

print('# the whole app on the samples')
tmp = fresh()
for f in ('bank-standard.csv', 'brokerage-activity.csv', 'brokerage-holdings.csv', 'benefits-quarterly.csv', os.path.join('maple', 'maple-export.csv')):
    os.makedirs(os.path.dirname(os.path.join(app.STATEMENTS, f)), exist_ok=True)
    shutil.copy(os.path.join(SAMPLES, f), os.path.join(app.STATEMENTS, f))
check('scan reads every file', app.scan() == 5)
check('reading again skips known files', app.scan() == 0)
sts = app.rows("SELECT account, status, checked FROM statements")
check('three bank statements, all checked', len(sts) == 3 and all(s['status'] == 'imported' and s['checked'] for s in sts))
lines = {l['description']: l for l in app.rows('SELECT * FROM lines WHERE account = ?', ['Everyday Chequing'])}
check('own-account transfers are left out of spending', lines['ONLINE TRANSFER TO TFSA']['status'] == 'ignored')
check('rent recognised and recorded', lines['PRE-AUTHORIZED PAYMENT OAKWOOD RENT']['area'] == 'home' and lines['PRE-AUTHORIZED PAYMENT OAKWOOD RENT']['status'] == 'imported')
check('no prices downloaded yet → no portfolio chart, but accounts still listed', app.invest_data()['portfolio'] is None and len(app.invest_data()['accounts']) == 2)
for d, g, u in (('2025-03-03', 32.10, 250.00), ('2025-03-11', 32.40, 251.20), ('2025-03-31', 32.60, 253.50)):  # made-up prices, as if downloaded
    app.db.execute('INSERT INTO prices VALUES (?, ?, ?), (?, ?, ?)', ['GLOBAL1', d, g, 'USIDX1', d, u])
    app.db.execute('INSERT INTO fx VALUES (?, ?)', [d, 1.43])
L = app.getLedger()
check('ledger has transactions', len(L['txs']) >= 8)
inv = L['invest']
check('two investment accounts with their types', sorted((a['label'], a['type']) for a in inv['accounts']) == [('My Investing', 'nonreg'), ('My TFSA', 'tfsa')])
check('bank transfer matched to the TFSA deposit', inv['matched'] == 1)
check('matched line renamed to the account', app.rows("SELECT merchant FROM lines WHERE description = 'ONLINE TRANSFER TO TFSA'")[0]['merchant'] == '→ My TFSA')
check('TFSA contribution counted by type', L['insights']['contrib'].get('TFSA', {}).get('2025') == 500.0)
check('withholding listed as a fee', any(f['what'] == 'withholding' for f in L['insights']['fees']))
check('no benchmark line without prices', inv['portfolio']['bench'] == {})
P = L['plans']
check('benefits periods labelled as quarters', [q['q'] for q in P['quarters']] == ['2025-Q1', '2025-Q2'] and not P['gaps'] and P['unchecked'] == 0)
W = L['wealth']
check('net worth buckets', 'chequing' in W and 'card' in W)
cov = {c['account']: c for c in app.listBank()['coverage']}
check('coverage per account', set(cov) == {'Everyday Chequing', 'Cashback Visa', 'Maple Chequing 1234'} and not any(c['gaps'] for c in cov.values()))

if importers.pdftotext():
    shutil.copy(os.path.join(SAMPLES, 'maple', 'maple-chequing-2025-03.pdf'), os.path.join(app.STATEMENTS, 'maple'))
    app.scan()
    dup = app.rows("SELECT count(*) AS n FROM lines WHERE account = 'Maple Chequing 1234' AND status = 'duplicate'")[0]['n']
    check('the same month as PDF and CSV: lines counted once', dup == 7)

put('benefits-again.csv', open(os.path.join(SAMPLES, 'benefits-quarterly.csv'), encoding='utf-8').read().replace('283.27,14356.27', '283.27,14356.27\n# again'))
app.scan()
check('a benefits period read again replaces, not doubles', len(app.plan_data()['quarters']) == 2)
r = app.importStatementCsv('# a newer download\n' + open(os.path.join(SAMPLES, 'brokerage-activity.csv'), encoding='utf-8').read())
check('upload of a brokerage CSV reports it (not "no new lines")', r.get('other') == 1 and r.get('lines') == 0)
check('rows already read are not added twice', app.rows('SELECT count(*) AS n FROM inv_activity')[0]['n'] == 9)
app.saveSettings({'rent_current': '1650', 'not_a_setting': 'x'})
s = app.settings()
check('settings: known keys saved, unknown ignored', s.get('rent_current') == '1650' and 'not_a_setting' not in s)
app.db.close()
shutil.rmtree(tmp, ignore_errors=True)

print('# demo and static page')
import make_demo  # noqa: E402
import build_static  # noqa: E402
tmp = tempfile.mkdtemp()
make_demo.DEMO = tmp
try:
    make_demo.build('en', 6, 28)
    ok = True
except SystemExit as e:
    ok = False
    print(e)
check('demo builds and every demo statement checks out', ok)
data = build_static.snapshot(build_static.load_app(os.path.join(tmp, 'data')))
html = build_static.page(data)
start = html.index('var D = ') + len('var D = ')
payload = html[start:html.index(';\n  var q = ')].replace('<\\/', '</')
check('static page carries the ledger as valid JSON', json.loads(payload)['boot']['settings']['language'] == 'en')
syms = set(re.findall(r'"symbol":\s*"([^"]*)"', payload))
check('static page names made-up funds only', syms <= {'GLOBAL1', 'USIDX1', 'BOND1', 'CASH', ''})
if not syms <= {'GLOBAL1', 'USIDX1', 'BOND1', 'CASH', ''}:
    print('     symbols:', sorted(syms))
check('demo data uses made-up funds only', {h['symbol'] for h in data['ledger']['invest']['portfolio']['holdings']} <= {'GLOBAL1', 'USIDX1', 'BOND1'})
shutil.rmtree(tmp, ignore_errors=True)

print('\n%d checks, %d failed' % (count, len(fails)))
if fails:
    print('failed:', *fails, sep='\n  ')
    sys.exit(1)
