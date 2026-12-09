# EXAMPLE importer for a PDF statement. "Maple Bank" is made up; the sample is samples/maple/maple-chequing-2025-03.pdf.
# PDFs are read as text with pdftotext (poppler) and parsed with regular expressions, no AI. The totals printed on the
# statement are passed to statement(), which flags it in the app if the lines do not add up (to the cent).
#
# What pdftotext -raw gives for the sample:
#   MAPLE BANK
#   Everyday Chequing Statement
#   Account number: ****1234
#   Statement period: March 1, 2025 to March 31, 2025
#   Opening balance $2,000.00
#   Date Description Amount Balance
#   Mar 02 GROCERY MART #12 -45.20 1,954.80
#   ...
#   Total deposits $4,300.00
#   Total withdrawals $2,950.75
#   Closing balance $3,349.25
import re

from . import num, statement

NAME = 'Maple Bank PDF (example)'
KIND = 'bank'
EXT = ('.pdf',)
PRIORITY = 20
MON = {m: i + 1 for i, m in enumerate('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split())}
LINE = re.compile(r'^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{1,2}) (.+?) (-?[\d,]+\.\d\d) (-?[\d,]+\.\d\d)$')


def detect(path, text):
    return 'MAPLE BANK' in text and 'Statement period:' in text


def _money(label, text):
    m = re.search(re.escape(label) + r' \$?(-?[\d,]+\.\d\d)', text)
    return num(m.group(1)) if m else None


def parse(path, text):
    p = re.search(r'Statement period: (\w+) (\d+), (\d{4}) to (\w+) (\d+), (\d{4})', text)
    start = '%s-%02d-%02d' % (p.group(3), MON[p.group(1)[:3]], int(p.group(2)))
    end = '%s-%02d-%02d' % (p.group(6), MON[p.group(4)[:3]], int(p.group(5)))
    end_year, end_month = int(p.group(6)), MON[p.group(4)[:3]]
    last4 = re.search(r'Account number: \*+(\d{4})', text)
    lines = []
    for raw in text.splitlines():
        m = LINE.match(raw.strip())
        if not m:
            continue
        month = MON[m.group(1)]
        year = end_year - 1 if month > end_month else end_year  # a December-to-January statement crosses the year
        lines.append({'date': '%d-%02d-%02d' % (year, month, int(m.group(2))), 'description': m.group(3), 'amount': num(m.group(4))})
    return [statement('Maple Chequing' + (' ' + last4.group(1) if last4 else ''), 'chequing', lines, start=start, end=end,
                      money_in=_money('Total deposits', text), money_out=_money('Total withdrawals', text),
                      open_bal=_money('Opening balance', text), close_bal=_money('Closing balance', text), kind='pdf')]
