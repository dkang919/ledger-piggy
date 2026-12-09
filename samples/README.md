# Samples

Small files in every format, all made up (`python tools/make_samples.py` writes them again).
Formats: [docs/IMPORT_FORMATS.md](../docs/IMPORT_FORMATS.md).

| File | Format | Read by |
|---|---|---|
| `bank-standard.csv` | bank and card CSV: two accounts, balances, `# period:` line | `ledger/importers/bank_csv.py` |
| `invest-activity.csv` | investment activity: deposits, buys, currency exchange, dividends, withholding tax | `ledger/importers/invest_csv.py` |
| `invest-holdings.csv` | investment holdings on one day, with cash | `ledger/importers/invest_csv.py` |
| `plan-quarterly.csv` | company plan: two plans, two quarters | `ledger/importers/plan_csv.py` |
| `maple/maple-export.csv` | a made-up bank's own CSV export | `ledger/importers/example_maple_csv.py` |
| `maple/maple-chequing-2025-03.pdf` | a made-up bank's PDF statement | `ledger/importers/example_maple_pdf.py` |

The TFSA deposit in `invest-activity.csv` matches the `ONLINE TRANSFER TO TFSA` line in `bank-standard.csv`,
so the app links the two. The Maple CSV and PDF are the same month of the same account: read both and every
line is counted once.
