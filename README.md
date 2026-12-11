# Ledger Piggy 🐷 (가계부 꿀꿀이)

A personal finance app that runs on your own computer. It reads the statements you download from your
bank, your brokerage and your company benefits, checks them against their own totals, and shows where
your money goes and how your net worth moves. No account, no cloud, no subscription.

[한국어 README](README.ko.md)

![Analysis overview](docs/screenshots/02-overview.png)

**Try it without installing anything:** open the web demo at <https://dkang919.github.io/ledger-piggy/>
(made-up data; changes are not saved). The same page is in [`docs/demo/`](docs/demo/index.html) and also
works when opened straight from your disk.

## What it does

- **Reads statements in three categories**: **Bank** (chequing, savings, credit cards), **Brokerage**
  (activity and holdings) and **Company benefits** (pension and employee savings plans), as CSV, and PDFs
  through small importers. Each statement is checked: its lines must add up to the printed totals,
  or the balances must chain. A missing line is flagged, not silently ignored.
- **Categorizes**: built-in keywords for common Canadian merchants, then it learns from your choices.
  Transfers between your own accounts, card payments and money moved to investments never count as spending.
- **Analysis**: spending trends and month-end forecast, a 90-day cash forecast, fixed costs and subscriptions,
  unusual charges, investments (time- and money-weighted returns, currency exposure, dividends, withholding tax,
  realized gains), net worth by day, company benefits, a rent scenario and "how many months of cash".
- **Korean and English.**
- **Optional**: the **Ask Piggy** tab, where a local AI model answers questions in plain language
  ([LOCAL_AI.md](docs/LOCAL_AI.md)); a Slack login code; a monthly reminder to download statements.

| Cash flow | Investing | Phone |
|---|---|---|
| ![Cash flow](docs/screenshots/03-cashflow.png) | ![Investing](docs/screenshots/04-investing.png) | ![Phone](docs/screenshots/08-phone.png) |

## Quick start

You need Python 3.10 or newer.

```
python -m pip install -r requirements.txt
python ledger/app.py
```

Open <http://localhost:8787>. The app reads every new file under `statements/` each time it opens.
Stop it with Ctrl+C. The screen language is in Home → Settings.

To see it working before using your own files, copy the samples in (then open the app again):

```
mkdir statements
cp samples/*.csv statements/          # Windows: copy samples\*.csv statements\
```

Or run the full made-up demo (two years of data) on <http://127.0.0.1:8791>:

```
python tools/make_demo.py
python tools/make_demo.py --serve
```

## Your own statements

1. Download statements from your bank, brokerage and company benefits provider (CSV where possible, PDF otherwise).
2. If they are not in the [standard formats](docs/IMPORT_FORMATS.md), either rename the columns in a spreadsheet,
   or add an importer for your bank: [WRITING_IMPORTERS.md](docs/WRITING_IMPORTERS.md). Two complete examples
   (a CSV export and a PDF statement of a made-up bank) are included.
3. Put the files in `statements/` (or upload them in the Statements tab) and open the app.
4. Check **Statements → lines to review** and the **Categorize** tab once; after that, most lines are placed for you.

PDF statements need `pdftotext` from poppler: included with Git for Windows, `brew install poppler` on macOS,
`apt install poppler-utils` on Linux.

On Windows, a shortcut to `pythonw.exe ledger\app.py --open` starts the app without a console and opens it in
an Edge app window.

## Privacy

Your files and the database stay in `statements/` and `data/`, which are never committed. The server listens
on 127.0.0.1 only. The only outside requests are price and exchange-rate downloads (ticker symbols and dates,
no amounts). Details: [PRIVACY.md](docs/PRIVACY.md).

## Layout

```
ledger/            the app: server (app.py), rules, portfolio math, local AI, optional login
ledger/importers/  one file per statement format (add yours here)
web/index.html     the whole screen (HTML + CSS + JavaScript, no build step)
samples/           small made-up files in every format
tools/             make_samples.py, make_demo.py, build_static.py (the web demo)
tests/             python tests/test_ledger.py
docs/              formats, importers, architecture, privacy, local AI; demo/ and screenshots/
```

How the pieces fit: [ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Limits

- Canada first: CAD as the base currency, TFSA / RRSP / FHSA and other Canadian account types, Bank of Canada USD/CAD.
  Investments may be in CAD or USD; bank lines in other currencies are skipped for now.
- One person's money; no joint or shared accounts.
- It shows facts and simple "what if" numbers you set yourself. It is not investment or tax advice.

## Contributing

Importers for more banks and brokers are the most useful contribution. Please include a **made-up** sample
(never a real statement) and a few checks in `tests/test_ledger.py`. Run `python tests/test_ledger.py` before
sending a change.

## License

[MIT](LICENSE)
