# Rules for statement lines (pure functions, no database): line kind, merchant name, built-in keywords, my rules (rent, e-Transfer).
# Used by app.py. Merchant memory (learning from your past choices) reads the database, so it lives in app.py.
import re

# ---------------------------------------------------------------- line kind, merchant, category
def kind_of(text, amount, acct_type):
    s = text.lower()
    card = acct_type == 'card'
    if re.search(r'payment - thank you|paiement - merci', s):
        return 'payment_to_card'
    if not card and 'payment' in s and re.search(r'\b(visa|mastercard|amex|credit card)\b', s):
        return 'payment_to_card'
    # Without \b, the "e transfer" inside "online transfer" (between my own accounts) would look like an Interac e-Transfer.
    if re.search(r'\be-?transfer|\be transfer', s):
        return 'e_transfer_in' if amount > 0 else 'e_transfer_out'
    # Money moving between my own accounts: transfers, scheduled transfers, money sent to or from a brokerage
    if 'transfer' in s or re.search(r'^investment\b|ws investments|wealthsimple|questrade|qtrade|interactive brokers|disnat|direct investing|webbroker', s):
        return 'transfer'
    if 'refund' in s or 'reversal' in s:
        return 'refund' if amount > 0 else 'purchase'
    if re.search(r'payroll|salary', s):
        return 'payroll'
    if 'interest' in s:
        return 'interest'
    if re.search(r'\bfee\b|service charge', s):
        return 'fee'
    if re.search(r'\batm\b|withdrawal|cash advance', s):
        return 'cash'
    if re.search(r'payment|pre-?authorized', s):
        return 'bill_payment'
    if 'deposit' in s:
        return 'deposit' if amount > 0 else 'other'
    if card or 'purchase' in s:
        return 'purchase' if amount < 0 else 'refund'
    return 'other'


GENERIC = re.compile(r'^(contactless interac (purchase|refund)|interac purchase( refund)?|visa debit (purchase|refund)|c-idp purchase|misc payment|'
                     r'bill payment|e-transfer( -)? (sent|autodeposit|request fulfilled)|online banking (transfer|payment)|pre-?authorized( payment)?|'
                     r'insurance|investment|atm withdrawal|cash withdrawal|deposit|withdrawal|purchase|payment|transfer)\s*(-\s*[a-z0-9]+)?\s*', re.I)
PROV = re.compile(r'\s+(ON|BC|AB|QC|NS|NB|MB|SK|PE|NL|YT|NT|NU|CA|USA?)$')
# City names that card statements append to the merchant ("SHOP TORONTO ON"). Add yours if they stick to merchant names.
CITIES = ('TORONTO', 'MONTREAL', 'VANCOUVER', 'CALGARY', 'EDMONTON', 'OTTAWA', 'WINNIPEG', 'QUEBEC', 'HAMILTON', 'KITCHENER', 'WATERLOO',
          'LONDON', 'HALIFAX', 'VICTORIA', 'SASKATOON', 'REGINA', 'MISSISSAUGA', 'BRAMPTON', 'SURREY', 'BURNABY', 'RICHMOND', 'MARKHAM',
          'VAUGHAN', 'OAKVILLE', 'GATINEAU', 'LAVAL', 'INTERNET')
# Short names that stay in capitals when an ALL-CAPS description becomes Title Case (ATM WITHDRAWAL -> ATM Withdrawal, not Atm).
ACRONYMS = {'ABM', 'AMC', 'ATM', 'BBQ', 'BP', 'CAD', 'CN', 'CRA', 'CVS', 'DQ', 'ETF', 'FHSA', 'GST', 'HBC', 'HST', 'IGA', 'IKEA', 'KFC',
            'LCBO', 'PC', 'PST', 'QST', 'RRSP', 'SAQ', 'TFSA', 'TTC', 'UPS', 'USD'}


def merchant_of(desc):
    if ' · ' in desc:
        d1, d2 = desc.split(' · ', 1)
        raw = d2 if GENERIC.match(d1) and d2 else d1
    else:
        raw = GENERIC.sub('', desc).strip() or desc
    raw = re.sub(r'\s+-\s+\d+$', '', raw)
    raw = re.sub(r'#\s?\d+', '', raw)
    raw = re.sub(r'\s+[A-Z0-9]{6}$', '', raw) if re.match(r'e-transfer', desc, re.I) else raw  # e-Transfer reference code
    raw = PROV.sub('', raw.strip())
    for c in CITIES:
        if raw.upper().endswith(' ' + c):
            raw = raw[:-len(c) - 1]
            break
    raw = re.sub(r'\s{2,}', ' ', raw).strip(' -*')
    if raw and raw == raw.upper():
        raw = re.sub(r'\b[a-z]', lambda m: m.group(0).upper(), raw.lower())
        raw = re.sub(r'\b[A-Za-z]+\b', lambda m: m.group(0).upper() if m.group(0).upper() in ACRONYMS else m.group(0), raw)  # ATM Withdrawal, not Atm Withdrawal
    return (raw or desc)[:100]


def name_key(name):
    s = str(name or '').lower()
    s = re.sub(r'#\s*\d+', '', s)
    s = re.sub(r'\d{3,}', '', s)
    return re.sub(r'[^\w]|_', '', s)


# Built-in keywords, used only the first time a merchant is seen (your own choices in the Categories tab always win).
# Big Canadian chains plus plain words. Edit freely; first match wins, so put specific words before general ones.
KEYWORDS = [
    ('food', r'SUPERMARKET|GROCER|FOODMART|LOBLAW|NO ?FRILLS|\bMETRO\b|SOBEYS|FOOD BASICS|FRESHCO|SAVE ON FOODS|SAFEWAY|\bIGA\b|WALMART SUPERCENTER|'
             r'COSTCO WHOLESALE|T&T|H ?MART|FARM BOY|LONGO|STARBUCKS|TIM HORTONS|MCDONALD|SUBWAY|A&W|UBER ?EATS|DOORDASH|SKIP THE|'
             r'RESTAURANT|BISTRO|DINER|RAMEN|SUSHI|PIZZA|CAFE|COFFEE|BAKERY|BBQ|KITCHEN|NOODLE|BURGER|CHICKEN|TACO|POKE|DONUT|LCBO|SAQ|BEER STORE'),
    ('transport', r'TRANSIT|PRESTO|TRANSLINK|COMPASS CARD|\bOPUS\b|UBER(?! ?EATS)|LYFT|TAXI|ZIPCAR|COMMUNAUTO|PETRO|ESSO|SHELL|CHEVRON|PIONEER|ULTRAMAR|COSTCO GAS|'
                  r'PARKING|IMPARK|GREEN P|\bTTC\b|GO TRANSIT|VIA RAIL|ENTERPRISE|BUDGET RENT|HERTZ|U-HAUL'),
    ('home', r'^Cheque\b|\bRENT\b|LANDLORD|HYDRO|ENBRIDGE|FORTIS|UTILIT|ROGERS|BELL CANADA|TELUS|FIDO|KOODO|VIRGIN PLUS|FREEDOM MOBILE|'
             r'INSURANCE|PHARMACY|SHOPPERS|REXALL|LONDON DRUGS|DOLLARAMA|IKEA|HOME DEPOT|CANADIAN TIRE|STAPLES|HAIR|BARBER|DRY CLEAN|GYM|FITNESS'),
    ('leisure', r'NETFLIX|SPOTIFY|STREAMING|CINEMA|CINEPLEX|THEATRE|DISNEY|CRAVE|YOUTUBE|STEAM|PLAYSTATION|XBOX|NINTENDO|TICKETMASTER|'
                r'AIR CANADA|WESTJET|PORTER|AIRLINE|AIRBNB|EXPEDIA|BOOKING\.COM|HOTEL|MUSEUM|CONCERT'),
    ('growth', r'BOOKSTORE|INDIGO|CHAPTERS|COURSERA|UDEMY|COURSE|TUITION|COLLEGE|UNIVERSITY|LIBRARY'),
    ('irregular', r'AMZN|AMAZON|ETSY|EBAY|BEST BUY|APPLE\.COM|CLOTHING|UNIQLO|ZARA|H&M|WINNERS|MARSHALLS|NIKE|ADIDAS|SPORT CHEK|ONLINE STORE'),
]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def my_rules(s):
    # My rules from Settings. A bad value (not a number, wrong number of fields) turns off only that rule, not categorizing as a whole.
    #   rent_cash 'AMOUNT FROM TO': the first big cash withdrawal each month in that period is rent (the rest of it is cash)
    #   rent_amount: a payment of exactly 1–3× this amount is rent, even when it looks like a transfer
    #   friend_etransfer_max: e-Transfers below this amount are shared meals (food); money back lowers food spending
    rc = (s.get('rent_cash') or '').split()
    ok = len(rc) == 3 and _num(rc[0]) > 0 and all(len(x) == 10 for x in rc[1:])
    return {'rent_cash': {'amount': _num(rc[0]), 'from': rc[1], 'to': rc[2]} if ok else None,
            'rent': _num(s.get('rent_amount')), 'friend_max': _num(s.get('friend_etransfer_max'))}


def is_cash(l):
    return l['kind'] == 'cash' or re.search(r'\batm\b|withdrawal', l['description'], re.I) is not None


def rent_month(date):
    y, m, d = map(int, date.split('-'))
    return y * 12 + m - (1 if d < 10 else 0)


def rule_area(line, rules, taken):
    amount, out = line['amount'], -line['amount']
    if rules['rent'] and out > 0 and line['kind'] not in ('payment_to_card', 'purchase') and not is_cash(line) \
            and any(abs(out - n * rules['rent']) < 0.005 for n in (1, 2, 3)):
        return 'home'
    rc = rules['rent_cash']
    if rc and out >= rc['amount'] * 0.95 and is_cash(line) and rc['from'] <= line['date'] <= rc['to'] and rent_month(line['date']) not in taken:
        taken.add(rent_month(line['date']))
        return 'home'
    if rules['friend_max'] and line['kind'].startswith('e_transfer_') and abs(amount) < rules['friend_max']:
        return 'food'
    return None


IGNORE = '__ignore'  # merchants I marked "not spending" (moving my own money, etc.)


def guess_area(line, rules, taken, mem, ov=None):
    if ov:  # my own merchant rules come first
        a = ov.get(name_key(line['merchant']))
        if a:
            return a
    a = rule_area(line, rules, taken)
    if a:
        return a
    if line['kind'] in ('payroll', 'interest') and line['amount'] > 0:
        return 'income'
    if line['amount'] > 0 and line['kind'] not in ('refund', 'e_transfer_in'):
        return None  # money coming in (deposits, transfers received): you decide whether it is income or your own money moving
    if is_cash(line) and line['amount'] < 0:
        return 'cash'
    a = mem.get(name_key(line['merchant']))
    if not a and line['kind'] in ('fee', 'interest') and line['amount'] < 0:
        return 'other'  # bank fees and card interest: spending, but no lifestyle category (change it in Categories if you like)
    if a:
        return a
    for area, pat in KEYWORDS:
        if re.search(pat, line['description'], re.I):
            return area
    return None
