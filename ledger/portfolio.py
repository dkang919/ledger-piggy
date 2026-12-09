# 투자 계좌의 날마다 평가액, 지금 평가액, 판 종목의 실현 손익.
#   보유 수량: 가장 최근 Holdings(기준점)의 수량에서 Activity의 매수(+)/매도(−) 수량을 앞뒤로 더하고 빼서 날마다 다시 만든다.
#   현금: 기준점의 현금(통화별)에서 Activity 금액(들어오면 +, 나가면 −)을 같은 방식으로.
#   가격: Yahoo Finance 일별 종가와 지금 가격 (키 없음, 비공식). 환율: 캐나다 은행(Bank of Canada) USD/CAD (공식, 키 없음).
#   밖으로 보내는 것은 종목 기호와 날짜뿐이다 (계좌, 금액, 수량은 보내지 않는다).
#   가격을 못 받는 종목(은행 펀드 등)은 Activity/Holdings의 마지막 거래 가격을 쓴다.
#   실현 손익: 평균 단가법. 기준점의 장부가에서 거꾸로 거슬러 시작 시점 장부가를 구하고, 앞으로 가며 팔 때마다 (판 돈 − 수량 × 평균 단가).
import datetime as dt
import json
import urllib.request

UA = {'User-Agent': 'Mozilla/5.0 (ledger)'}


def _get(url, timeout=12):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read())


YAHOO_SUFFIX = ('.TO', '.V', '.NE', '.CN', '.L', '.PA', '.DE', '.AS', '.SW', '.AX', '.HK', '.T', '.KS', '.KQ', '.SS', '.SZ', '.NS', '.BO')


def yahoo_symbol(symbol, currency):
    # Canadian exports usually write TSX symbols without a suffix; Yahoo wants XYZ.TO. A symbol that already ends with an
    # exchange suffix (XYZ.V, VUSA.L, 005930.KS) is used as is. BRK.B → BRK-B.
    s = symbol.upper()
    if s.endswith(YAHOO_SUFFIX):
        return s
    return s.replace('.', '-') + ('.TO' if currency == 'CAD' else '')


def fetch_prices(symbol, currency, start):
    # 돌려주는 값: ({날짜: 종가}, 지금 가격, 지금 가격 시각) — 실패하면 ({}, None, None)
    p1 = int(dt.datetime.fromisoformat(start).timestamp()) - 86400 * 7
    url = 'https://query1.finance.yahoo.com/v8/finance/chart/%s?period1=%d&period2=%d&interval=1d' % (
        urllib.request.quote(yahoo_symbol(symbol, currency)), p1, int(dt.datetime.now().timestamp()) + 86400)
    try:
        r = _get(url)['chart']['result'][0]
    except Exception:
        return {}, None, None
    closes = (r.get('indicators', {}).get('quote') or [{}])[0].get('close') or []
    out = {}
    for t, c in zip(r.get('timestamp') or [], closes):
        if c is not None:
            out[dt.datetime.utcfromtimestamp(t).date().isoformat()] = float(c)
    m = r.get('meta', {})
    live = m.get('regularMarketPrice')
    when = dt.datetime.utcfromtimestamp(m['regularMarketTime']).isoformat() if m.get('regularMarketTime') else None
    return out, live, when


def fetch_fx(start):
    try:
        j = _get('https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json?start_date=' + start)
        return {o['d']: float(o['FXUSDCAD']['v']) for o in j.get('observations', []) if o.get('FXUSDCAD', {}).get('v')}
    except Exception:
        return {}


def days(a, b):
    d, end = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    while d <= end:
        yield d.isoformat()
        d += dt.timedelta(days=1)


def carry(series, all_days, fallback=None):
    # 주말·휴일처럼 값이 없는 날은 바로 앞 날의 값을 쓴다.
    out, last = {}, fallback
    keys = sorted(series)
    i = 0
    for d in all_days:
        while i < len(keys) and keys[i] <= d:
            last = series[keys[i]]
            i += 1
        out[d] = last
    return out


def build(acts, snaps, prices, fx, today):
    # acts: inv_activity 줄들, snaps: inv_snapshots 줄들 (positions, cash는 JSON 글자), prices: {기호: {날짜: 종가}}, fx: {날짜: USD/CAD}
    # 돌려주는 값: { value: [{d, v}] 날마다 전체 평가액(CAD), holdings: 지금 보유, realized: 판 기록, cash: 계좌별 현금 }
    if not acts or not snaps:
        return None
    start = min(a['date'] for a in acts)
    all_days = list(days(start, today))
    fx_d = carry(fx, all_days, fallback=fx[min(fx)] if fx else 1.37)
    accounts = sorted({s['account'] for s in snaps})
    total = {d: 0.0 for d in all_days}
    holdings, realized, cash_now = [], [], []
    last_price = {}
    for a in sorted(acts, key=lambda x: x['date']):
        if a['kind'] in ('buy', 'sell') and a['price']:
            last_price[a['symbol']] = a['price']
    for acc in accounts:
        anchor = max((s for s in snaps if s['account'] == acc), key=lambda s: s['date'])
        own = sorted([a for a in acts if a['account'] == acc], key=lambda a: (a['date'], a['kind'] == 'sell'))  # 같은 날은 산 것 먼저
        label = anchor['label']
        pos = {p['symbol']: p for p in json.loads(anchor['positions'])}
        cash = {k: v for k, v in json.loads(anchor['cash']).items()}
        cur_of = {p['symbol']: p['currency'] for p in pos.values()}
        for a in own:
            if a['kind'] in ('buy', 'sell'):
                cur_of.setdefault(a['symbol'], a['currency'])
        # 날마다 수량, 현금: 기준점 값 − (그날 뒤 ~ 기준점) 변화 + (기준점 뒤 ~ 그날) 변화 = 기준점 값 + Σ(그날까지) − Σ(기준점까지)
        def cum(key_fn):
            run, out, i = {}, {}, 0
            for d in all_days:
                while i < len(own) and own[i]['date'] <= d:
                    k, v = key_fn(own[i])
                    if k:
                        run[k] = run.get(k, 0.0) + v
                    i += 1
                out[d] = dict(run)
            return out
        q_cum = cum(lambda a: (a['symbol'], a['quantity'] or 0.0) if a['kind'] in ('buy', 'sell') else (None, 0))
        # 다른 회사로 옮긴 돈(broker_out)은 받는 쪽 기록이 없어서 양쪽 모두 셈에서 뺀다 (같은 사슬 안의 이동)
        c_cum = cum(lambda a: (a['currency'], a['value'] or 0.0) if a['kind'] != 'broker_out' else (None, 0))
        ad = anchor['date'] if anchor['date'] in q_cum else all_days[-1]
        q_at_anchor, c_at_anchor = q_cum[ad], c_cum[ad]
        symbols = set(cur_of)
        px_d = {s: carry(prices.get(s, {}), all_days) for s in symbols}  # 주말·휴일은 바로 앞 종가
        for d in all_days:
            v = 0.0
            for s in symbols:
                q = (pos[s]['quantity'] if s in pos else 0.0) + q_cum[d].get(s, 0.0) - q_at_anchor.get(s, 0.0)
                if abs(q) < 1e-9:
                    continue
                px = px_d[s][d]
                if px is None:
                    px = last_price.get(s) or (pos[s]['market_value'] / pos[s]['quantity'] if s in pos and pos[s]['quantity'] else 0.0)
                v += q * px * (fx_d[d] if cur_of[s] == 'USD' else 1.0)
            for c in set(cash) | set(c_cum[d]):
                amt = cash.get(c, 0.0) + c_cum[d].get(c, 0.0) - c_at_anchor.get(c, 0.0)
                v += amt * (fx_d[d] if c == 'USD' else 1.0)
            total[d] += v
        # 실현 손익 (평균 단가, 앞으로). 기록 시작 때 이미 있던 종목은 원가를 모른다 (다 팔면 그 뒤부터는 다시 안다).
        #   지금 보유의 장부가는 기준점 Holdings의 장부가에서 그 뒤 매매만 더하고 뺀 값을 먼저 쓴다 (증권사가 준 값이 가장 정확).
        for s in symbols:
            # 같은 종목을 CAD 쪽 계좌에서 사고판 줄(소수점 거래 등)은 종목 통화로 바꿔서 원가를 한 통화로 센다
            trades = [dict(a, value=(a['value'] or 0.0) / fx_d.get(a['date'], 1.37) if a['currency'] != cur_of[s] and cur_of[s] == 'USD'
                           else (a['value'] or 0.0) * fx_d.get(a['date'], 1.37) if a['currency'] != cur_of[s] else a['value'])
                      for a in own if a['symbol'] == s and a['kind'] in ('buy', 'sell')]
            q = (pos[s]['quantity'] if s in pos else 0.0) - q_at_anchor.get(s, 0.0)  # 기록 시작 전 수량
            book = 0.0 if abs(q) < 1e-3 else None
            q = max(q, 0.0)
            a_q, a_book = (pos[s]['quantity'], pos[s]['book_cost']) if s in pos else (0.0, 0.0)
            # 기준점에도 남아 있는 종목: 기준점 장부가에서 거꾸로 가며 그 전 매도의 원가를 구해 둔다 (앞으로 계산이 원가를 모를 때 쓴다)
            back = {}
            if s in pos:
                bq, bb = pos[s]['quantity'], pos[s]['book_cost']
                for a in reversed([t for t in trades if t['date'] <= ad]):
                    qty, val = a['quantity'] or 0.0, a['value'] or 0.0
                    if qty > 0:
                        bq, bb = bq - qty, bb + val
                    else:
                        if bq <= 1e-3:
                            break  # 다 판 뒤라 그 앞은 모른다
                        back[id(a)] = -qty * bb / bq
                        bq, bb = bq - qty, bb + (-qty) * bb / bq
            for a in trades:
                qty, val = a['quantity'] or 0.0, a['value'] or 0.0
                rate = fx_d.get(a['date'], 1.37) if cur_of[s] == 'USD' else 1.0
                after_anchor = a['date'] > ad
                if qty > 0:
                    q += qty
                    book = None if book is None else book - val
                    if after_anchor:
                        a_q, a_book = a_q + qty, (a_book or 0.0) - val
                else:
                    sold = -qty
                    cost = None if book is None or q <= 1e-3 else sold * book / q
                    if cost is None and id(a) in back:
                        cost = back[id(a)]
                    if after_anchor and a_q > 1e-9 and a_book is not None:
                        cost = sold * a_book / a_q  # 기준점 뒤 매도는 증권사 장부가 기준
                        a_book -= cost
                        a_q -= sold
                    realized.append({'d': a['date'], 'account': label, 'broker': a.get('broker', ''), 'symbol': s, 'qty': sold, 'proceeds': round(val * rate, 2),
                                     'cost': None if cost is None else round(cost * rate, 2),
                                     'gain': None if cost is None else round((val - cost) * rate, 2)})
                    if book is not None and q > 1e-3:
                        book -= sold * book / q
                    q -= sold
                    if q < 1e-3:
                        q, book = 0.0, 0.0
            if q > 1e-3:
                use = a_book if s in pos or a_q > 1e-9 else book
                holdings.append({'account': label, 'symbol': s, 'name': pos[s]['name'] if s in pos else s, 'qty': q, 'currency': cur_of[s],
                                 'book': None if use is None else round(use * (fx_d[all_days[-1]] if cur_of[s] == 'USD' else 1.0), 2),
                                 'bookCheck': None if book is None or s not in pos else round(book - pos[s]['book_cost'], 2)})
        last_cash = {c: cash.get(c, 0.0) + c_cum[all_days[-1]].get(c, 0.0) - c_at_anchor.get(c, 0.0) for c in set(cash) | set(c_cum[all_days[-1]])}
        cash_now.append({'account': label, 'cash': {c: round(v, 2) for c, v in last_cash.items() if abs(v) > 0.005},
                         'cad': round(sum(v * (fx_d[all_days[-1]] if c == 'USD' else 1.0) for c, v in last_cash.items()), 2)})
    return {'value': [{'d': d, 'v': round(total[d], 2)} for d in all_days], 'holdings': holdings, 'realized': realized, 'cash': cash_now,
            'fx': fx_d[all_days[-1]], 'start': start}
