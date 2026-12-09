# Samples

Small files in every format, all made up (`python tools/make_samples.py` writes them again).
Formats: [docs/IMPORT_FORMATS.md](../docs/IMPORT_FORMATS.md).

| File | Category | What is in it | Read by |
|---|---|---|---|
| `bank-standard.csv` | Bank | two accounts (chequing and a card), balances, `# period:` line | `ledger/importers/bank_csv.py` |
| `brokerage-activity.csv` | Brokerage | deposits, buys, currency exchange, dividends, withholding tax | `ledger/importers/brokerage_csv.py` |
| `brokerage-holdings.csv` | Brokerage | holdings on one day, with cash | `ledger/importers/brokerage_csv.py` |
| `benefits-quarterly.csv` | Company benefits | two plans (savings and pension), two quarters | `ledger/importers/benefits_csv.py` |
| `maple/maple-export.csv` | Bank | a made-up bank's own CSV export | `ledger/importers/example_maple_csv.py` |
| `maple/maple-chequing-2025-03.pdf` | Bank | a made-up bank's PDF statement | `ledger/importers/example_maple_pdf.py` |

The TFSA deposit in `brokerage-activity.csv` matches the `ONLINE TRANSFER TO TFSA` line in `bank-standard.csv`,
so the app links the two. The Maple CSV and PDF are the same month of the same account: read both and every
line is counted once.
