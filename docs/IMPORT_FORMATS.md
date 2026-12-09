# Import formats

Ledger Piggy reads files in three categories:

| Category | What it covers | Standard format | Importer `KIND` |
|---|---|---|---|
| **Bank** | chequing, savings and credit card transactions | [bank CSV](#bank-csv) | `bank` |
| **Brokerage** | investment accounts: activity (deposits, trades, dividends…) and holdings | [brokerage CSV](#brokerage-csv) | `brokerage` |
| **Company benefits** | pension and employee savings plans through your employer | [company benefits CSV](#company-benefits-csv) | `benefits` |

Put files anywhere under `statements/` or upload them in the **Statements** tab. Subfolders are fine,
for example one per category: `statements/bank/`, `statements/brokerage/`, `statements/benefits/`.
They are read the next time the app opens. Each file is read once (it is recognised by its content), so
it is safe to leave old files where they are and to download overlapping ranges.

Your bank's own export will rarely match these columns exactly. You have two options:

1. **Convert it**: open it in a spreadsheet, rename and reorder the columns to the ones below, save as CSV.
2. **Write an importer** for that bank's format (a small Python file): see [WRITING_IMPORTERS.md](WRITING_IMPORTERS.md).
   An importer can also read PDF statements.

Made-up examples of every format are in [`samples/`](../samples).

## Rules shared by all CSV files

- UTF-8 text, first row is the header. Column names are not case sensitive and spaces become `_`
  (`Account Type` = `account_type`). Extra columns are ignored.
- Dates are `YYYY-MM-DD`.
- Amounts may be written `1234.56`, `1,234.56`, `$1,234.56` or `(12.00)` (= −12.00).
- Lines starting with `#` are comments.
- Money is in Canadian dollars unless a `currency` column says otherwise (see each format).

## Bank CSV

Chequing, savings and credit card accounts.

| Column | Required | Meaning |
|---|---|---|
| `date` | yes | the transaction date |
| `description` | yes | as printed on the statement (`GREENLEAF GROCER #102`) |
| `amount` | yes | **+ money in, − money out**, for cards too: a purchase is −, a payment to the card is + |
| `account` | yes | a name for the account, e.g. `Everyday Chequing`. Keep it the same in every file |
| `account_type` | no | `chequing`, `savings` or `card`. If missing it is guessed from the name (`visa`, `master`, `amex`, `credit`, `card` → card) |
| `balance` | no | the balance **after** this line. For a card: the amount owed (a purchase raises it) |
| `post_date` | no | the posting date (cards) |
| `currency` | no | `CAD` if missing. Other currencies are skipped for now and counted in the upload message |

An optional comment line says which days the file covers:

```
# period: 2025-03-01 2025-03-31
```

Without it, a file covers its first to its last line. With it, the **Statement coverage** card can tell
a real gap (a missing month) from a quiet week with no purchases.

Example ([`samples/bank-standard.csv`](../samples/bank-standard.csv), one file, two accounts):

```
# period: 2025-03-01 2025-03-31
date,description,amount,account,account_type,balance
2025-03-01,PRE-AUTHORIZED PAYMENT OAKWOOD RENT,-1650.00,Everyday Chequing,chequing,2350.00
2025-03-03,ONLINE TRANSFER TO TFSA,-500.00,Everyday Chequing,chequing,1850.00
2025-03-14,DEMO CORP PAYROLL,2250.00,Everyday Chequing,chequing,4100.00
2025-03-20,CASHBACK VISA PAYMENT,-612.40,Everyday Chequing,chequing,3487.60
...
2025-03-02,GREENLEAF GROCER #102,-64.12,Cashback Visa,card,676.52
2025-03-05,BLUE DOOR CAFE,-12.80,Cashback Visa,card,689.32
2025-03-09,CITY TRANSIT FARE,-3.35,Cashback Visa,card,692.67
2025-03-20,PAYMENT - THANK YOU,612.40,Cashback Visa,card,80.27
...
```

The card starts the month owing 612.40 (the balance before the first line). The chequing line
`CASHBACK VISA PAYMENT` and the card line `PAYMENT - THANK YOU` are the same money moving, so neither
is spending.

**Checks.** With a `balance` column, every line must move the balance by exactly its amount. A missing or
doubled line breaks that chain and the statement is flagged in the Statements tab. (An importer for a
PDF statement checks the lines against the totals printed on it instead.) Many banks export newest
first; that is fine, the order is fixed when the file is read.

**What happens to the lines**

- Each line gets a *kind* from its description: purchase, refund, payroll, interest, fee, cash withdrawal,
  e-Transfer, bill payment, **transfer between your own accounts**, **card payment**.
  Transfers and card payments are left out of spending, so moving money is never counted twice.
- Each spending line gets a *category*: your own merchant rules first (Categories tab), then what you chose
  for that merchant before, then built-in keywords (`ledger/rules.py`, easy to extend). Lines nobody can
  place wait in **Statements → lines to review**. Money coming in that is not payroll or interest
  (a deposit, an e-Transfer received) always waits for you: only you know whether it is income or your
  own money moving.
- The same transaction in two files (overlapping downloads, or the same month as CSV and PDF) is counted
  once. Within one account name, a line is marked as a duplicate when the other file has a line with the
  same amount, at most 2 days apart, inside that file's period; lines are matched one to one. Files whose
  periods share only a boundary day are not compared, so the same bus fare on the first day of next
  month's statement is kept.

## Brokerage CSV

Investment accounts (TFSA, RRSP, FHSA, non-registered…). Two kinds of file, told apart by their columns. You can keep several accounts in one file.

### Activity: what happened

| Column | Required | Meaning |
|---|---|---|
| `date` | yes | |
| `account` | yes | a name for the account, e.g. `My TFSA`. Same name in every file = same account |
| `type` | yes | one of the types below |
| `amount` | yes | the cash change in the account. The sign is taken from the type, so a buy may be written `500` or `-500` |
| `account_type` | no | `tfsa`, `rrsp`, `fhsa`, `resp`, `rrif`, `lira`, `nonreg` or `other` (`taxable`, `margin`, `cash`, `personal`, `individual` = `nonreg`). If missing, guessed from the name, else `nonreg` |
| `symbol` | for trades | the ticker as your broker writes it. TSX symbols without a suffix are looked up as `XYZ.TO`; a symbol with an exchange suffix (`XYZ.V`, `ABC.L`) is used as is |
| `quantity` | for trades | number of shares |
| `price` | no | per share; computed from amount ÷ quantity when missing |
| `currency` | no | `CAD` (default) or `USD` |
| `fx_rate` | no | USD→CAD rate of that row (a currency exchange, or a USD row your broker converted) |
| `description` | no | free text |

| `type` | Cash | Counts as |
|---|---|---|
| `deposit`, `transfer_in`, `reward` | + | money you put in (contributions to TFSA/RRSP/FHSA are summed per account type) |
| `withdrawal`, `transfer_out` | − | money you took out |
| `buy` / `sell` | − / + | a trade (needs `symbol` and `quantity`) |
| `dividend`, `interest`, `rebate` | + | income from investing |
| `fee`, `tax` | − | costs (`tax` = withholding tax on foreign dividends) |
| `fx` | as written | a currency exchange: one row in each currency, e.g. `-1400 CAD` and `+979.02 USD`, both with `fx_rate` |
| `internal`, `other` | as written | moves inside the account that are neither income nor money you put in |

A deposit in CAD that matches a bank line leaving your chequing or savings (same amount, within 3 days)
is linked to it: the bank line is shown as `→ My TFSA` and is not counted as spending.

**One account, several brokers.** If you move an account in kind from one broker to another, keep the
same `account` name in both brokers' files: the history continues as one account. If you would rather
see them separately, use two names and record the move as `transfer_out` / `transfer_in`.

### Holdings: what you own on a day (optional, recommended)

| Column | Required | Meaning |
|---|---|---|
| `date` | yes | the day the holdings were taken |
| `account` | yes | as in the activity file |
| `symbol` | yes | `CASH` for cash (one row per currency, amount in `market_value`) |
| `quantity` | yes | |
| `market_value` | yes | in the security's currency |
| `name`, `currency`, `book_cost`, `account_type`, `fx_rate` | no | `book_cost` in the security's currency; `fx_rate` = USD→CAD that day |

Holdings are checkpoints. Without them the app rebuilds your positions from the activity alone, which
is fine if the activity goes back to the account's first day. With them, values and book cost come
from your broker, and two holdings files on different days show what investing earned in between.

Examples: [`samples/brokerage-activity.csv`](../samples/brokerage-activity.csv), [`samples/brokerage-holdings.csv`](../samples/brokerage-holdings.csv).

Prices: the app downloads daily closes for the symbols you hold and USD/CAD from the Bank of Canada,
once an hour at most (see [PRIVACY.md](PRIVACY.md)). Symbols it cannot find (bank mutual funds, for
example) use the last trade or holdings price.

## Company benefits CSV

Pension and employee savings plans through your employer (group RRSP, DPSP, defined contribution
pension…): statements that show a value and what went in during a period.

| Column | Required | Meaning |
|---|---|---|
| `start`, `end` | yes | the statement period (quarter, month or year; periods must not overlap) |
| `opening_value`, `closing_value` | yes | |
| `plan` | no | a name, when one employer has several plans (they are added up and shown as a breakdown) |
| `my_contributions` | no | taken from your pay before it reaches the bank |
| `employer_contributions` | no | |
| `dividends`, `gains` | no | investment income and gains (+) or losses (−) |

**Check:** `opening + my + employer + dividends + gains = closing`, to 2 cents, on every row.
A period read again (a corrected statement) replaces the earlier one.

Example ([`samples/benefits-quarterly.csv`](../samples/benefits-quarterly.csv)):

```
start,end,plan,opening_value,my_contributions,employer_contributions,dividends,gains,closing_value
2025-01-01,2025-03-31,Savings plan,12000.00,1350.00,675.00,48.00,283.27,14356.27
2025-01-01,2025-03-31,Pension plan,8000.00,0.00,900.00,32.00,221.52,9153.52
```

Net worth uses each period's closing value until the next statement. Your contributions count toward
total savings (they never pass through your bank account); the employer's part, dividends and gains
count as investment gain.

## Limits (version 1)

- Canada first: CAD is the base currency, account types are Canadian, FX is the Bank of Canada's USD/CAD.
- Investments may be in CAD and USD. Bank lines in other currencies are skipped.
- One person's money. There is no notion of joint accounts or shares of an account.
