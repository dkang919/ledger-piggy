# Bake a ledger into one static, read-only HTML page (no server): the web demo on GitHub Pages is made this way.
#   python tools/make_demo.py && python tools/build_static.py           → docs/demo/index.html from the demo ledger
#   python tools/build_static.py --lang ko --out somewhere/index.html   → Korean screen
#   python tools/build_static.py --data path/to/data --out x.html        → from another ledger (careful: that is YOUR data)
# How: the app's read calls (getBootstrap, getLedger, listBank, ...) run once here and their answers are written into the page.
# A small script stands in for the server: reads are answered from that copy, changes are refused with a "demo" message,
# settings changes only last until the page is closed. Open a tab directly with #home, #dash, #bank, #tx or #recat,
# and a view of it with #dash/1 (0 = the first view).
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

STUB = r'''<script>
// Static demo: answers the app's calls from the copy below instead of a server. Nothing is sent anywhere.
(function () {
  var D = __DATA__;
  var q = new URLSearchParams(location.search);
  if (q.get('lang') === 'ko' || q.get('lang') === 'en') D.boot.settings.language = q.get('lang');
  var tx = {};
  D.ledger.txs.forEach(function (x) { tx[x.i] = x; });
  var ko = function () { return D.boot.settings.language !== 'en'; };
  function lastMonthFood() {  // the month before the latest bank data: the last full month, as the app would read "last month"
    var a = String(D.asOf || '').slice(0, 7).split('-').map(Number), y = a[0], m = a[1] - 1, s = 0;
    if (m < 1) { m = 12; y -= 1; }
    var key = y + '-' + (m < 10 ? '0' : '') + m;
    D.ledger.txs.forEach(function (x) { if (x.t === 'e' && x.d.slice(0, 7) === key && x.c.food) s += x.c.food; });
    return { month: key, end: key + '-' + new Date(y, m, 0).getDate(), v: Math.round(s) };
  }
  var jobs = {};
  var api = {
    getBootstrap: function () { return JSON.parse(JSON.stringify(D.boot)); },
    getHome: function () { return D.home; },
    getLedger: function () { return JSON.parse(JSON.stringify(D.ledger)); },
    listBank: function () { return D.bank; },
    opsStatus: function () { return D.ops; },
    statementLines: function (sid) { return D.lines[sid] || []; },
    recatList: function (view, text) {
      var r = JSON.parse(JSON.stringify(D.recat[view] || D.recat.other)), s = String(text || '').toLowerCase();
      if (s && r.groups) r.groups = r.groups.filter(function (g) { return JSON.stringify(g).toLowerCase().indexOf(s) >= 0; });
      return r;
    },
    getTransaction: function (i) {
      var x = tx[i];
      return { id: x.i, date: x.d, type: x.t === 'i' ? 'income' : 'expense', merchant: x.m, currency: 'CAD', total: x.a, tax: '', payment: x.p, note: '',
        receipt_url: '', source: 'bank', items: Object.keys(x.c).map(function (k) { return { name: x.m, qty: 1, amount: x.c[k], area: k === '_tax' ? 'other' : k }; }) };
    },
    saveSettings: function (d) { Object.keys(d || {}).forEach(function (k) { D.boot.settings[k] = String(d[k]); }); return null; },
    llmStatus: function () { return { running: true, models: [{ name: 'demo', gb: 0 }], model: 'demo' }; },
    askLLM: function (question) { var id = 'j' + Date.now(); jobs[id] = question; return id; },
    llmJob: function (id) {
      var f = lastMonthFood();
      var answer = ko()
        ? '이 웹 데모에는 AI 모델이 없습니다. 실제 앱에서는 내 PC의 로컬 모델(Ollama)이 앱의 조회를 불러 숫자로 답합니다.\n\n예를 들어 "지난달 식비"라면 앱이 계산한 값은: ' + f.month + ' 식생활 $' + f.v.toLocaleString() + '.'
        : 'This web demo has no AI model. In the app, a local model on your PC (Ollama) calls the app\'s lookups and answers with those numbers.\n\nFor "food last month", the app\'s figure would be: ' + f.month + ' Food $' + f.v.toLocaleString() + '.';
      return { done: true, answer: answer, used: [{ name: 'spending', args: { start: f.month + '-01', end: f.end } }], secs: 0, model: 'demo' };
    }
  };
  function make(ok, bad) {
    return new Proxy({}, { get: function (_, name) {
      if (name === 'withSuccessHandler') return function (f) { return make(f, bad); };
      if (name === 'withFailureHandler') return function (f) { return make(ok, f); };
      return function () {
        var a = arguments;
        setTimeout(function () {
          if (api[name]) { if (ok) ok(api[name].apply(null, a)); }
          else if (bad) bad(new Error('err_demo'));  // a change: the demo keeps nothing
        }, 20);
      };
    } });
  }
  window.google = { script: { run: make(null, null), url: null } };
  try { localStorage.removeItem('boot'); } catch (e) {}
  document.addEventListener('DOMContentLoaded', function () {
    var b = document.createElement('div');
    b.textContent = ko() ? '__BANNER_KO__' : '__BANNER_EN__';
    b.style.cssText = 'position:fixed;left:0;right:0;top:0;z-index:999;text-align:center;font:11px system-ui;padding:calc(env(safe-area-inset-top) + 3px) 0 3px;background:#e0b25c;color:#1a1a1a;pointer-events:none';
    document.body.appendChild(b);
    document.body.style.paddingTop = '20px';  // the phone menu is at the bottom, so the note goes on top
    var open = function () {  // #dash opens a tab; #dash/1 also opens its second view (Cash flow)
      var h = location.hash.slice(1).split('/'), t = document.querySelector('nav button[data-tab="' + h[0] + '"]');
      if (!t) return;
      t.click();
      if (h[1]) setTimeout(function () { var s = document.querySelector('#tab-' + h[0] + ' .seg'), v = s && s.children[+h[1]]; if (v) v.click(); }, 300);
    };
    if (location.hash) setTimeout(open, 400);
    window.addEventListener('hashchange', open);
  });
})();
</script>
'''
BANNER_EN = 'Demo · all data is made up · changes are not saved'
BANNER_KO = '데모 · 모두 지어낸 데이터 · 바꾼 내용은 저장되지 않음'


def load_app(data):
    os.environ['LEDGER_DATA'] = data
    os.environ.setdefault('LEDGER_STATEMENTS', os.path.join(os.path.dirname(data), 'statements'))
    sys.path.insert(0, os.path.join(ROOT, 'ledger'))
    import app
    app.DATA = data
    app.refresh_market = lambda *a, **k: None  # use the prices already in the ledger; download nothing
    return app


def snapshot(app):
    app.connect()
    boot = app.getBootstrap()
    boot['settings'].pop('llm_model', None)
    ledger = app.getLedger()
    bank = app.listBank()
    lines = {s['id']: app.statementLines(s['id']) for s in bank.get('statements', []) if s.get('id')}
    recat = {v: app.recatList(v, '') for v in ('other', 'all', 'manual')}
    data = {'boot': boot, 'home': app.getHome(), 'ledger': ledger, 'bank': bank, 'lines': lines, 'recat': recat, 'ops': app.opsStatus(),
            'asOf': max((t['d'] for t in ledger['txs']), default='')}
    app.db.close()
    return json.loads(json.dumps(data, default=str))


def page(data, banner_en=BANNER_EN, banner_ko=BANNER_KO, title='Ledger Piggy · demo'):
    html = open(os.path.join(ROOT, 'web', 'index.html'), encoding='utf-8').read()
    icon = ('<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22%3E'
            '%3Ctext y=%22.9em%22 font-size=%2290%22%3E%F0%9F%90%B7%3C/text%3E%3C/svg%3E">')
    head = '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>%s</title>%s' % (title, icon)
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')  # keep "</script>" in text from closing the tag
    stub = STUB.replace('__BANNER_EN__', banner_en).replace('__BANNER_KO__', banner_ko).replace('__DATA__', payload)
    return html.replace('<script>', head + stub + '<script>', 1)


def main():
    ap = argparse.ArgumentParser(description='Bake a ledger into one static read-only page.')
    ap.add_argument('--data', default=os.path.join(ROOT, 'demo', 'data'), help='ledger data folder (default: the demo)')
    ap.add_argument('--out', default=os.path.join(ROOT, 'docs', 'demo', 'index.html'))
    ap.add_argument('--lang', choices=('en', 'ko'), help='screen language (default: the ledger setting)')
    a = ap.parse_args()
    if not os.path.exists(os.path.join(a.data, 'ledger.duckdb')):
        sys.exit('no ledger at %s (run python tools/make_demo.py first)' % a.data)
    data = snapshot(load_app(os.path.abspath(a.data)))
    if a.lang:
        data['boot']['settings']['language'] = a.lang
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    html = page(data)
    open(a.out, 'w', encoding='utf-8').write(html)
    try:
        out = os.path.relpath(a.out, ROOT)
    except ValueError:  # another drive on Windows: keep the full path
        out = a.out
    print('static page: %s (%d KB)' % (out, len(html.encode('utf-8')) // 1024))


if __name__ == '__main__':
    main()
