# 2단계 확인: 앱을 열면 내 Slack 채널로 6자리 코드를 보내고, 그 코드를 넣어야 화면이 열린다.
#   Slack 주소(Incoming Webhook URL)는 data/slack_webhook.txt 에 둔다 (저장소에 올리지 않는다). 파일이 없으면 이 확인은 꺼진다.
#   코드: 5분 동안 유효, 5번 틀리면 새 코드를 받아야 한다, 30초 안에 다시 보내지 않는다. 코드와 세션은 로그에 남기지 않는다.
#   세션: 맞으면 12시간짜리 쿠키 (HttpOnly, SameSite=Strict). 15분 동안 아무것도 안 하면 잠긴다. 서버를 다시 켜면 다시 확인한다.
#   알림: 열릴 때마다 Slack에 알리고, 잠김이 3번 이어지면 15분 막고 Slack에 경고한다.
# 한계: 이 컴퓨터의 DB 파일(data/)과 명세서 폴더를 직접 여는 것은 막지 못한다. 화면을 여는 것만 막는다.
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.request

CODE_TTL, SESSION_TTL, MAX_TRIES, RESEND_GAP = 300, 12 * 3600, 5, 30
IDLE = 15 * 60          # 이만큼 아무것도 안 하면 잠근다 (화면은 손을 움직이는 동안 5분마다 살아 있다고 알린다)
LOCK_ROUNDS, BLOCK = 3, 15 * 60  # 5번 틀려 잠긴 일이 3번 이어지면 15분 동안 코드를 안 보내고 Slack에 알린다
_state = {'code': None, 'expires': 0, 'tries': 0, 'sent': 0, 'locks': 0, 'blocked': 0}
_sessions = {}  # 토큰 → {'expires': 12시간 끝, 'last': 마지막 활동}
_url = {'v': None}


def webhook_path(data_dir):
    return os.path.join(data_dir, 'slack_webhook.txt')


def enabled(data_dir):
    p = webhook_path(data_dir)
    return os.path.exists(p) and open(p, encoding='utf-8').read().strip().startswith('https://hooks.slack.com/')


def _hash(code):
    return hashlib.sha256(code.encode()).hexdigest()


def post_slack(url, text):
    req = urllib.request.Request(url, data=json.dumps({'text': text}).encode(), headers={'Content-Type': 'application/json'})
    urllib.request.urlopen(req, timeout=10).read()


def notify(text):
    # 로그인 알림, 반복 실패 경고. 보내다 실패해도 로그인 자체는 막지 않는다 (뒤에서 보낸다).
    if not _url['v']:
        return
    import threading
    threading.Thread(target=lambda: _safe_post(_url['v'], text), daemon=True).start()


def _safe_post(url, text):
    try:
        post_slack(url, text)
    except Exception:
        pass


def send_code(data_dir, sender=None):
    sender = sender or post_slack
    now = time.time()
    if now < _state['blocked']:
        return 'blocked'
    if _state['code'] and now - _state['sent'] < RESEND_GAP and _state['expires'] > now:
        return 'wait'
    if _state['code'] and _state['tries'] >= MAX_TRIES:  # 앞 코드를 다 틀린 채로 새 코드를 받는다
        _state['locks'] += 1
        if _state['locks'] >= LOCK_ROUNDS:
            _state.update(blocked=now + BLOCK, locks=0, code=None)
            notify(':warning: Ledger: 로그인 코드를 계속 틀리는 시도가 있어 15분 동안 막았습니다. 내가 한 게 아니면 컴퓨터를 확인하세요.')
            return 'blocked'
    code = '%06d' % secrets.randbelow(1000000)
    url = open(webhook_path(data_dir), encoding='utf-8').read().strip()
    _url['v'] = url
    sender(url, 'Ledger 로그인 코드: *%s*  (5분 안에 입력. 내가 연 게 아니면 무시하세요.)' % code)
    _state.update(code=_hash(code), expires=now + CODE_TTL, tries=0, sent=now)
    return 'sent'


def verify(code):
    now = time.time()
    if now < _state['blocked']:
        return None, 'blocked'
    if not _state['code'] or now > _state['expires']:
        return None, 'expired'
    if _state['tries'] >= MAX_TRIES:
        return None, 'locked'
    _state['tries'] += 1
    if not hmac.compare_digest(_hash(str(code).strip()), _state['code']):
        return None, 'wrong'
    _state.update(code=None, locks=0)  # 한 번 쓴 코드는 끝
    token = secrets.token_urlsafe(32)
    _sessions[token] = {'expires': now + SESSION_TTL, 'last': now}
    notify(':unlock: Ledger가 열렸습니다 (%s). 내가 연 게 아니면 바로 확인하세요.' % time.strftime('%Y-%m-%d %H:%M'))
    return token, 'ok'


def _token(cookie_header):
    for part in (cookie_header or '').split(';'):
        k, _, v = part.strip().partition('=')
        if k == 'ledger_session':
            return v
    return None


def valid(cookie_header, touch=True):
    # 12시간이 지났거나 15분 넘게 아무 요청이 없으면 끝. 맞으면 마지막 활동 시각을 새로 한다.
    now = time.time()
    s = _sessions.get(_token(cookie_header) or '')
    if not s or now > s['expires'] or now - s['last'] > IDLE:
        return False
    if touch:
        s['last'] = now
    return True


def logout(cookie_header):
    _sessions.pop(_token(cookie_header) or '', None)


# 화면 쪽: 15분 동안 마우스·키·터치·스크롤이 없으면 잠그고(로그아웃) 로그인 화면으로. 손을 움직이는 동안은 5분마다 서버에 살아 있다고 알린다.
IDLE_SCRIPT = '''<script>
(function () {
  var last = Date.now(), pinged = Date.now(), IDLE = %d * 1000;
  ['mousemove', 'keydown', 'pointerdown', 'scroll', 'touchstart'].forEach(function (e) { window.addEventListener(e, function () { last = Date.now(); }, { passive: true }); });
  setInterval(function () {
    var now = Date.now();
    if (now - last >= IDLE) { fetch('/auth/logout', { method: 'POST' }).finally(function () { location.reload(); }); return; }
    if (now - pinged >= 5 * 60 * 1000 && now - last < 5 * 60 * 1000) { pinged = now; fetch('/auth/touch', { method: 'POST' }); }
  }, 30000);
})();
</script>
''' % IDLE


LOGIN_PAGE = '''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ledger</title><link rel="icon" type="image/png" href="/icon.png">
<style>body{margin:0;background:#121314;color:#e8e8e3;font:15px system-ui,sans-serif;display:grid;place-items:center;min-height:100vh}
.box{background:#1b1c1e;border:1px solid #2a2b2e;border-radius:16px;padding:28px;width:min(340px,88vw);text-align:center}
img{width:72px}h1{font-size:20px;margin:8px 0 4px}p{color:#9a9a94;font-size:13px;margin:4px 0 16px}
input{width:100%;box-sizing:border-box;font-size:28px;letter-spacing:10px;text-align:center;padding:10px;border-radius:10px;border:1px solid #333;background:#121314;color:#e8e8e3}
button{margin-top:12px;width:100%;padding:12px;border:0;border-radius:10px;background:#3ddc97;color:#111;font-weight:700;font-size:15px;cursor:pointer}
.link{background:none;color:#9a9a94;font-weight:400;font-size:13px}.msg{min-height:18px;font-size:13px;margin-top:10px;color:#e0b25c}</style></head>
<body><div class="box"><img src="/icon.png" alt=""><h1>Ledger</h1><p>Slack으로 보낸 6자리 코드를 넣어 주세요.</p>
<input id="c" inputmode="numeric" maxlength="6" autocomplete="one-time-code" autofocus>
<button id="go">열기</button><button class="link" id="again">코드 다시 보내기</button><div class="msg" id="m"></div></div>
<script>
const M = { blocked: '여러 번 틀려서 15분 동안 막혔습니다.', sent: 'Slack으로 코드를 보냈습니다.', wait: '방금 보냈습니다. Slack을 확인해 주세요.', wrong: '코드가 틀렸습니다.', expired: '코드가 만료됐습니다. 다시 보내 주세요.',
  locked: '여러 번 틀렸습니다. 코드를 다시 받아 주세요.', fail: 'Slack으로 보내지 못했습니다. data/slack_webhook.txt 를 확인해 주세요.' };
const m = document.getElementById('m'), c = document.getElementById('c');
const send = () => fetch('/auth/send', { method: 'POST' }).then(r => r.json()).then(j => { m.textContent = M[j.status] || j.status; });
const go = () => fetch('/auth/verify', { method: 'POST', body: JSON.stringify({ code: c.value }) }).then(r => r.json())
  .then(j => { if (j.status === 'ok') location.replace('/'); else { m.textContent = M[j.status] || j.status; c.select(); } });
document.getElementById('go').onclick = go; document.getElementById('again').onclick = send;
c.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
c.addEventListener('input', () => { if (c.value.length === 6) go(); });
send();
</script></body></html>'''
