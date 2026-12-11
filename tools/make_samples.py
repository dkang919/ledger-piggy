# Write the small sample files in samples/ (all made up). They show each import format and are used by the tests.
#   python tools/make_samples.py
# The balances and totals are computed here, so every sample adds up to the cent.
import csv
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), 'samples')


def write_csv(name, header, rows, comment=None):
    path = os.path.join(SAMPLES, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        if comment:
            f.write(comment + '\n')
        w = csv.writer(f, lineterminator='\n')
        w.writerow(header)
        w.writerows(rows)
    return path


def bank():
    # Standard bank CSV: two accounts in one file, with the balance after each line and the period it covers.
    out = []
    bal = 4000.00
    for d, desc, a in [('2025-03-01', 'PRE-AUTHORIZED PAYMENT OAKWOOD RENT', -1650.00), ('2025-03-03', 'ONLINE TRANSFER TO TFSA', -500.00),
                       ('2025-03-14', 'DEMO CORP PAYROLL', 2250.00), ('2025-03-20', 'CASHBACK VISA PAYMENT', -612.40),
                       ('2025-03-24', 'E-TRANSFER SENT ALEX K', -25.00), ('2025-03-28', 'DEMO CORP PAYROLL', 2250.00)]:
        bal = round(bal + a, 2)
        out.append([d, desc, '%.2f' % a, 'Everyday Chequing', 'chequing', '%.2f' % bal])
    owed = 612.40  # a card's balance is what you owe: a purchase (−) raises it, a payment (+) lowers it
    for d, desc, a in [('2025-03-02', 'GREENLEAF GROCER #102', -64.12), ('2025-03-05', 'BLUE DOOR CAFE', -12.80),
                       ('2025-03-09', 'CITY TRANSIT FARE', -3.35), ('2025-03-20', 'PAYMENT - THANK YOU', 612.40),
                       ('2025-03-22', 'STREAMFLIX STREAMING', -16.99), ('2025-03-27', 'NORTHWIND CLOTHING', -48.00)]:
        owed = round(owed - a, 2)
        out.append([d, desc, '%.2f' % a, 'Cashback Visa', 'card', '%.2f' % owed])
    write_csv('bank-standard.csv', ['date', 'description', 'amount', 'account', 'account_type', 'balance'], out,
              '# period: 2025-03-01 2025-03-31')


def invest():
    # Standard brokerage CSV: activity (what happened) and holdings (what you own on a day).
    fx = 1.4300
    usd = round(1400.00 / fx, 2)
    act = [['2025-03-03', 'My TFSA', 'tfsa', 'deposit', '', '', '', '500.00', 'CAD', '', 'Contribution'],
           ['2025-03-03', 'My TFSA', 'tfsa', 'buy', 'GLOBAL1', '15', '32.10', '481.50', 'CAD', '', 'Buy Demo Global Equity Fund'],
           ['2025-03-10', 'My Investing', 'nonreg', 'deposit', '', '', '', '2000.00', 'CAD', '', 'Transfer from bank'],
           ['2025-03-10', 'My Investing', 'nonreg', 'fx', '', '', '', '-1400.00', 'CAD', '%.4f' % fx, 'Currency exchange CAD to USD'],
           ['2025-03-10', 'My Investing', 'nonreg', 'fx', '', '', '', '%.2f' % usd, 'USD', '%.4f' % fx, 'Currency exchange CAD to USD'],
           ['2025-03-11', 'My Investing', 'nonreg', 'buy', 'USIDX1', '3', '251.20', '753.60', 'USD', '', 'Buy Demo US Index Fund'],
           ['2025-03-26', 'My Investing', 'nonreg', 'dividend', 'USIDX1', '', '', '2.64', 'USD', '', 'Dividend'],
           ['2025-03-26', 'My Investing', 'nonreg', 'tax', 'USIDX1', '', '', '0.40', 'USD', '', 'US withholding tax'],
           ['2025-03-28', 'My TFSA', 'tfsa', 'dividend', 'GLOBAL1', '', '', '2.18', 'CAD', '', 'Distribution']]
    write_csv('brokerage-activity.csv', ['date', 'account', 'account_type', 'type', 'symbol', 'quantity', 'price', 'amount', 'currency', 'fx_rate',
                                      'description'], act)
    fx31 = 1.4380
    tfsa_cash = round(500.00 - 481.50 + 2.18, 2)
    usd_cash = round(usd - 753.60 + 2.64 - 0.40, 2)
    hold = [['2025-03-31', 'My TFSA', 'tfsa', 'GLOBAL1', 'Demo Global Equity Fund', '15', 'CAD', '489.00', '481.50', ''],
            ['2025-03-31', 'My TFSA', 'tfsa', 'CASH', 'Cash', '', 'CAD', '%.2f' % tfsa_cash, '', ''],
            ['2025-03-31', 'My Investing', 'nonreg', 'USIDX1', 'Demo US Index Fund', '3', 'USD', '760.50', '753.60', '%.4f' % fx31],
            ['2025-03-31', 'My Investing', 'nonreg', 'CASH', 'Cash', '', 'CAD', '600.00', '', ''],
            ['2025-03-31', 'My Investing', 'nonreg', 'CASH', 'Cash', '', 'USD', '%.2f' % usd_cash, '', '%.4f' % fx31]]
    write_csv('brokerage-holdings.csv', ['date', 'account', 'account_type', 'symbol', 'name', 'quantity', 'currency', 'market_value', 'book_cost',
                                      'fx_rate'], hold)


def plan():
    # Standard company benefits CSV: one row per plan per period; opening + parts = closing.
    rows, value = [], {'Savings plan': 12000.00, 'Pension plan': 8000.00}
    for (a, b), parts in [(('2025-01-01', '2025-03-31'), {'Savings plan': (1350.00, 675.00, 48.00, 283.27), 'Pension plan': (0.00, 900.00, 32.00, 221.52)}),
                          (('2025-04-01', '2025-06-30'), {'Savings plan': (1350.00, 675.00, 57.43, -120.10), 'Pension plan': (0.00, 900.00, 36.61, -80.00)})]:
        for name, (mine, emp, div, gain) in parts.items():
            o = value[name]
            c = round(o + mine + emp + div + gain, 2)
            rows.append([a, b, name] + ['%.2f' % x for x in (o, mine, emp, div, gain, c)])
            value[name] = c
    write_csv('benefits-quarterly.csv', ['start', 'end', 'plan', 'opening_value', 'my_contributions', 'employer_contributions', 'dividends', 'gains',
                                     'closing_value'], rows)


MAPLE = [('03-02', 'GROCERY MART #12', -45.20), ('03-03', 'ONLINE TRANSFER TO TFSA', -500.00), ('03-14', 'DEMO CORP PAYROLL', 2150.00),
         ('03-15', 'CITY HYDRO', -78.35), ('03-20', 'MAPLE VISA PAYMENT', -727.20), ('03-28', 'DEMO CORP PAYROLL', 2150.00),
         ('03-31', 'PRE-AUTHORIZED PAYMENT OAKWOOD RENT', -1600.00)]
MAPLE_OPEN = 2000.00


def maple_csv():
    # The made-up "Maple Bank" export read by ledger/importers/example_maple_csv.py: its own columns, MM/DD/YYYY, newest first.
    bal, rows = MAPLE_OPEN, []
    for md, desc, a in MAPLE:
        bal = round(bal + a, 2)
        rows.append(['Maple Chequing 1234', '%s/%s/2025' % (md[:2], md[3:]), desc, '%.2f' % -a if a < 0 else '', '%.2f' % a if a > 0 else '',
                     '{:,.2f}'.format(bal)])
    rows.reverse()
    path = os.path.join(SAMPLES, 'maple', 'maple-export.csv')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, quoting=csv.QUOTE_ALL, lineterminator='\n')
        w.writerow(['Account', 'Transaction Date', 'Details', 'Debit', 'Credit', 'Balance'])
        w.writerows(rows)


def maple_pdf():
    # A one-page PDF statement for ledger/importers/example_maple_pdf.py, written by hand (no PDF library needed).
    money = lambda v: '{:,.2f}'.format(v)
    bal, body = MAPLE_OPEN, []
    for md, desc, a in MAPLE:
        bal = round(bal + a, 2)
        body.append('Mar %s %s %s %s' % (md[3:], desc, ('-' if a < 0 else '') + money(abs(a)), money(bal)))
    dep = sum(a for _, _, a in MAPLE if a > 0)
    wd = -sum(a for _, _, a in MAPLE if a < 0)
    text = (['MAPLE BANK', 'Everyday Chequing Statement', 'Account number: ****1234', 'Statement period: March 1, 2025 to March 31, 2025',
             'Opening balance $' + money(MAPLE_OPEN), 'Date Description Amount Balance'] + body +
            ['Total deposits $' + money(dep), 'Total withdrawals $' + money(wd), 'Closing balance $' + money(bal),
             'This is a made-up sample statement for testing.'])
    esc = lambda s: s.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    stream = 'BT /F1 11 Tf 14 TL 56 740 Td ' + ' '.join('(%s) Tj T*' % esc(s) for s in text) + ' ET'
    objs = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
            '<< /Length %d >>\nstream\n%s\nendstream' % (len(stream), stream), '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out, offsets = b'%PDF-1.4\n', []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += ('%d 0 obj\n%s\nendobj\n' % (i, o)).encode('latin-1')
    xref = len(out)
    out += ('xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1)).encode('latin-1')
    out += b''.join(('%010d 00000 n \n' % o).encode('latin-1') for o in offsets)
    out += ('trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, xref)).encode('latin-1')
    open(os.path.join(SAMPLES, 'maple', 'maple-chequing-2025-03.pdf'), 'wb').write(out)


if __name__ == '__main__':
    bank()
    invest()
    plan()
    maple_csv()
    maple_pdf()
    try:
        where = os.path.relpath(SAMPLES)
    except ValueError:  # another drive on Windows: keep the full path
        where = SAMPLES
    print('samples written to', where)
