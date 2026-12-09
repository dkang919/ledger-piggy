# Writing an importer

An importer turns one bank's file (CSV or PDF) into the shapes the app stores. It is a single Python
file in `ledger/importers/`. The app finds it by itself: there is nothing to register.

Two complete, commented examples for a made-up bank are included. Copy one and change it:

| Example | Reads | Sample |
|---|---|---|
| [`example_maple_csv.py`](../ledger/importers/example_maple_csv.py) | a bank's own CSV (its column names, `MM/DD/YYYY`, newest first) | [`samples/maple/maple-export.csv`](../samples/maple/maple-export.csv) |
| [`example_maple_pdf.py`](../ledger/importers/example_maple_pdf.py) | a PDF statement, checked against its printed totals | [`samples/maple/maple-chequing-2025-03.pdf`](../samples/maple/maple-chequing-2025-03.pdf) |

The standard formats ([IMPORT_FORMATS.md](IMPORT_FORMATS.md)) are importers too, one per category:
`bank_csv.py` (Bank), `brokerage_csv.py` (Brokerage), `benefits_csv.py` (Company benefits).

## The contract

```python
NAME = 'Maple Bank CSV'      # shown in the Statements tab
KIND = 'bank'                # the category: 'bank', 'brokerage' or 'benefits'
EXT = ('.csv',)              # file types it can read
PRIORITY = 20                # lower is tried first; the standard formats are 80-90


def detect(path, text):      # → True if this file is yours. Be specific and quick: look at the header or a fixed phrase.
    ...


def parse(path, text):       # → a list of dicts (below). Raise ValueError('err_csv_format') if the file is not usable.
    ...
```

`text` is the decoded file for a CSV, and the output of `pdftotext -raw` (poppler) for a PDF. The app
tries importers in `PRIORITY` order and uses the first whose `detect()` returns True. A file nobody
recognises is listed in the Statements tab as "no importer recognizes this file".

Importers never touch the database. They only return data, which makes them easy to test.

### KIND = 'bank': a list of statements, one per account

Build each one with the helper `statement()`:

```python
from . import num, statement, guess_acct_type

statement(account, acct_type, lines,
          start=None, end=None,              # the statement period; default: first and last line
          money_in=None, money_out=None,     # totals printed on the statement, if any → checked to the cent
          open_bal=None, close_bal=None,     # balance before the first line / after the last (card: amount owed)
          kind='csv',                        # 'csv' or 'pdf' (shown in the list)
          checked=None)                      # force the check result (e.g. your own balance-chain test)
```

- `account`: a stable name (`Maple Chequing 1234`). Lines of the same account name are compared across
  files to find overlaps, and balances chain from one statement to the next.
- `acct_type`: `chequing`, `savings` or `card`.
- `lines`: `[{'date': 'YYYY-MM-DD', 'description': str, 'amount': float, 'post_date': optional}]` with
  **+ for money in, − for money out**, cards included (a purchase is negative).

How a statement is checked, best first:

1. Printed totals (`money_in`, `money_out`): the lines must add up to them. This catches a line the
   regular expression missed. PDF importers should always pass them.
2. A balance column: each line must move the balance by its amount (see the Maple CSV example).
3. Neither: the statement is trusted as is.

Give `open_bal` / `close_bal` when you can: net worth is rebuilt from them.

### KIND = 'brokerage': a list of accounts

```python
{'account': 'My TFSA', 'type': 'tfsa',       # tfsa rrsp fhsa resp rrif lira nonreg other
 'activity': [{'date': 'YYYY-MM-DD', 'kind': 'buy', 'activity': 'Buy',   # kind: one of the types in IMPORT_FORMATS.md
               'symbol': 'XYZ', 'quantity': 10, 'price': 25.0,
               'value': -250.0,                                          # signed cash change in the account
               'currency': 'CAD', 'fx': None, 'description': 'BUY XYZ'}],
 'holdings': [{'date': 'YYYY-MM-DD', 'cash': {'CAD': 12.5, 'USD': 3.0}, 'fx': {'CAD': 1.0, 'USD': 1.43},
               'positions': [{'symbol': 'XYZ', 'name': 'XYZ ETF', 'quantity': 10, 'currency': 'CAD',
                              'market_value': 260.0, 'book_cost': 250.0}]}]}
```

`brokerage_csv.py` shows how the signs and the quantity of buys and sells are normalised. Rows that were
already read (same date, kind, symbol, value and quantity) are skipped, so overlapping downloads are fine.

### KIND = 'benefits': a list of periods

```python
{'start': 'YYYY-MM-DD', 'end': 'YYYY-MM-DD', 'open': 0.0, 'close': 0.0,
 'mine': 0.0, 'employer': 0.0, 'div': 0.0, 'gain': 0.0,
 'plans': {'Savings plan': 14356.27},        # closing value per plan, for the breakdown
 'checked': True}                            # open + mine + employer + div + gain == close
```

## Walkthrough: a PDF statement

1. See what the importer will get:

   ```
   pdftotext -raw samples/maple/maple-chequing-2025-03.pdf -
   ```

   ```
   MAPLE BANK
   Statement period: March 1, 2025 to March 31, 2025
   Opening balance $2,000.00
   Mar 02 GROCERY MART #12 -45.20 1,954.80
   ...
   Total deposits $4,300.00
   Total withdrawals $2,950.75
   Closing balance $3,349.25
   ```

2. `detect()`: a phrase only this bank prints (`'MAPLE BANK' in text and 'Statement period:' in text`).
3. `parse()`: one regular expression for transaction lines, a few `re.search` calls for the period and
   the totals. Watch for statements that cross a year (a December–January statement has no year on its
   lines).
4. Pass the totals to `statement()`. If the check fails on a real statement, a line pattern is missing:
   look at the lines your expression did not match.

Real statements differ in the details: amounts in separate debit/credit columns, a sign only for
credits, descriptions over two lines. `pdftotext -layout` keeps columns aligned, which sometimes helps.

## Try it

Run your importer on one file without starting the app:

```
python -c "import sys; sys.path.insert(0, 'ledger'); import importers as I; p = 'samples/maple/maple-export.csv'; t = I.read_text(p); m = I.find(p, t); print(m.NAME); print(m.parse(p, t))"
```

Then add a made-up sample to `samples/yourbank/` and a few checks to `tests/test_ledger.py`, and run
`python tests/test_ledger.py`.

Never use a real statement as a sample: make one up (`tools/make_samples.py` shows how to write a small
PDF by hand), and check that no account number, name or address is left in it.
