# 가계부 안의 작은 도우미 (분석 → 개요의 '꿀꿀이에게 묻기'). 이 컴퓨터의 Ollama(127.0.0.1)에 있는 로컬 모델만 부른다.
#   계산은 앱이 한다: 모델은 질문을 읽고 아래 '도구'(읽기 전용 조회)를 골라 부르고, 돌아온 숫자를 설명만 한다.
#   Why: 작은 모델은 더하기·비율을 자주 틀린다. 그리고 -cloud 모델은 Ollama 회사 서버에서 돌아 데이터가 밖으로 나가므로 막는다.
#   질문, 답, 금액은 어디에도 기록하지 않는다.
import json
import urllib.request

OLLAMA = 'http://127.0.0.1:11434'  # 바꾸지 않는다: 이 컴퓨터 밖의 주소로 보내면 안 된다
DEFAULT_MODEL = 'gemma4:e4b'
ROUNDS = 5  # 도구를 부르고 다시 묻는 횟수 한도

CATS = 'food(식생활), home(주거/생활, 집세 포함), transport(이동), leisure(여가), growth(교육/자기계발), irregular(비정기 지출), cash(현금), other(기타)'

SYSTEM = """너는 '꿀꿀이'야. 사용자의 개인 가계부 앱 안에서 그 사람의 돈 기록에 대해 답하는 도우미다. 오늘은 {today}.
규칙:
- 숫자는 반드시 도구로 조회해서 나온 값만 쓴다. 기억이나 추측으로 숫자를 만들지 않는다.
- 비교나 차이는 compare_spending 도구의 change 문장을 그대로 따른다. 직접 더하거나 나누지 않는다. 합계는 도구가 준 total, net_worth를 쓴다.
- '작년이랑 비교'처럼 기간을 비교할 때는 길이가 같은 기간끼리 고른다 (올해 1~11월이면 작년 1~11월). a가 앞 기간, b가 뒤 기간.
- 도구 값으로 바로 답할 수 없는 계산(몇 달 버틸지 등)은 필요한 값을 보여 주고, 계산은 분석 → 계획의 '집세 시나리오'·'비상금' 카드를 보라고 안내한다.
- 도구로 알 수 없는 것은 모른다고 짧게 말한다.
- 무엇을 사고팔지, 세금을 어떻게 신고할지 같은 투자·세무 조언은 하지 않는다. 사실만 정리하고, 필요하면 전문가에게 확인하라고 한 줄 덧붙인다.
- 금액은 캐나다 달러, $1,234 모양으로 쓴다. 날짜 범위를 답에 밝힌다.
- 사용자가 쓴 언어로, 짧고 쉽게 답한다 (몇 줄 또는 짧은 목록).
- '지난달', '올해' 같은 말은 오늘 날짜로 YYYY-MM-DD 범위를 정해서 도구에 넣는다.
카테고리: """ + CATS

_date = {'type': 'string', 'description': 'YYYY-MM-DD'}
_cat = {'type': 'string', 'description': '카테고리 id: ' + CATS}


def _fn(name, desc, props, required):
    return {'type': 'function', 'function': {'name': name, 'description': desc,
                                             'parameters': {'type': 'object', 'properties': props, 'required': required}}}


TOOLS = [
    _fn('spending', '기간 동안 쓴 돈 합계와 묶음별 금액 (큰 순서, 최대 15개).',
        {'start': _date, 'end': _date, 'by': {'type': 'string', 'enum': ['category', 'merchant', 'month']}, 'category': _cat},
        ['start', 'end', 'by']),
    _fn('income', '기간 동안 들어온 돈 합계와 월별 또는 보낸 곳별 금액.',
        {'start': _date, 'end': _date, 'by': {'type': 'string', 'enum': ['month', 'source']}}, ['start', 'end', 'by']),
    _fn('transactions', '거래 목록 찾기 (가게 이름 글자, 카테고리, 최소 금액으로 거르기). 최대 20개.',
        {'start': _date, 'end': _date, 'text': {'type': 'string', 'description': '가게 이름에 들어간 글자'}, 'category': _cat,
         'min_amount': {'type': 'number'}, 'sort': {'type': 'string', 'enum': ['amount', 'date']}, 'limit': {'type': 'integer'}},
        ['start', 'end']),
    _fn('compare_spending', '두 기간의 카테고리별 지출과 차이(b - a)를 비교.',
        {'a_start': _date, 'a_end': _date, 'b_start': _date, 'b_end': _date}, ['a_start', 'a_end', 'b_start', 'b_end']),
    _fn('investments', '투자 계좌별 지금 평가액, 장부가, 평가 손익, 큰 보유 종목 10개.', {}, []),
    _fn('net_worth', '순자산 합계와 구성(은행 현금, 투자, 회사 복리후생, 카드 빚), 최근 3달 평균 월 지출, 새 집세 금액과 시작일.', {}, []),
    _fn('cash_balances', '은행 계좌 잔액과 카드 갚을 돈 (가장 최근 값과 날짜).', {}, []),
]


def call(path, body=None, timeout=300):
    req = urllib.request.Request(OLLAMA + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def local_models():
    # 이 컴퓨터에 받아 둔 모델만 (클라우드 모델은 빼고)
    out = []
    for m in call('/api/tags', timeout=3).get('models', []):
        if is_cloud(m):
            continue
        out.append({'name': m['name'], 'gb': round((m.get('size') or 0) / 1e9, 1),
                    'params': (m.get('details') or {}).get('parameter_size'), 'quant': (m.get('details') or {}).get('quantization_level')})
    return out


def is_cloud(m):
    name = (m.get('name') or '').lower()
    return 'cloud' in name or bool(m.get('remote_host') or m.get('remote_model')) or not m.get('size')


def check_model(name):
    if not name or 'cloud' in name.lower():
        raise ValueError('err_llm_cloud')
    if name not in [m['name'] for m in local_models()]:
        raise ValueError('err_llm_missing')
    return name


def ask(question, history, run_tool, model, today):
    check_model(model)
    msgs = [{'role': 'system', 'content': SYSTEM.format(today=today)}]
    for h in (history or [])[-6:]:  # 앞 대화 몇 개만 (화면이 들고 있다가 보낸다)
        if h.get('role') in ('user', 'assistant') and isinstance(h.get('content'), str):
            msgs.append({'role': h['role'], 'content': h['content'][:2000]})
    msgs.append({'role': 'user', 'content': str(question)[:1000]})
    used = []
    opts = {'temperature': 0.2, 'num_ctx': 8192}
    for _ in range(ROUNDS):
        m = call('/api/chat', {'model': model, 'messages': msgs, 'tools': TOOLS, 'stream': False, 'options': opts, 'keep_alive': '10m'})['message']
        calls = m.get('tool_calls') or []
        if not calls:
            return {'answer': (m.get('content') or '').strip(), 'used': used}
        msgs.append({'role': 'assistant', 'content': m.get('content') or '', 'tool_calls': calls})
        for c in calls:
            name = c['function']['name']
            args = c['function'].get('arguments') or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            try:
                out = run_tool(name, args)
            except Exception as e:
                out = {'error': str(e)[:200]}
            used.append({'name': name, 'args': args})
            msgs.append({'role': 'tool', 'tool_name': name, 'content': json.dumps(out, ensure_ascii=False, default=str)})
    m = call('/api/chat', {'model': model, 'messages': msgs + [{'role': 'user', 'content': '지금까지 조회한 값으로만 짧게 답해 줘.'}],
                           'stream': False, 'options': opts, 'keep_alive': '10m'})['message']
    return {'answer': (m.get('content') or '').strip(), 'used': used}
