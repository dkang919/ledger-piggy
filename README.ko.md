# 가계부 꿀꿀이 🐷 (Ledger Piggy)

내 컴퓨터에서 돌아가는 개인 가계부입니다. 은행, 증권, 회사 복리후생에서 받은 명세서를 읽고,
명세서에 적힌 합계와 맞춰 본 뒤, 돈이 어디로 가는지와 순자산이 어떻게 움직이는지 보여 줍니다.
가입도, 클라우드도, 구독료도 없습니다.

[English README](README.md)

![분석 개요](docs/screenshots/02-overview.png)

**설치 없이 보기:** 웹 데모 <https://dkang919.github.io/ledger-piggy/demo/?lang=ko> (지어낸 데이터, 바꾼 내용은 저장되지 않음).
같은 페이지가 [`docs/demo/`](docs/demo/index.html)에 있어서, 내려받은 파일을 브라우저로 바로 열어도 됩니다.

## 하는 일

- **세 갈래 명세서 읽기**: **은행**(체킹·저축·신용카드), **증권**(거래 내역과 보유 종목), **회사 복리후생**(연금·직원
  저축 플랜)을 CSV로 읽고, 작은 리더(importer)로 PDF도 읽습니다. 명세서마다 검사합니다: 줄의 합이 명세서에 찍힌 합계와 맞아야 하고, 잔액이 이어져야 합니다.
  빠진 줄이 있으면 조용히 넘어가지 않고 표시합니다.
- **자동 분류**: 캐나다에서 흔한 가게 이름 규칙으로 시작해서, 내가 고른 것을 기억합니다. 내 계좌끼리 옮긴 돈,
  카드 대금, 투자 계좌로 보낸 돈은 지출로 세지 않습니다.
- **분석**: 지출 추이와 월말 예상, 90일 현금 흐름 예상, 고정비·구독, 이상 거래, 투자(시간가중·금액가중 수익률,
  통화 노출, 배당, 원천징수, 실현 손익), 날마다의 순자산, 회사 복리후생, 집세 시나리오, 비상금 몇 달 치.
- **한국어와 영어.**
- **선택**: **꿀꿀이에게 묻기** 탭에서 로컬 AI에게 말로 묻기([LOCAL_AI.md](docs/LOCAL_AI.md)), Slack으로 받는 로그인 코드, 매달 명세서 받으라는 알림.

| 현금 흐름 | 투자 | 휴대폰 화면 |
|---|---|---|
| ![현금 흐름](docs/screenshots/03-cashflow.png) | ![투자](docs/screenshots/04-investing.png) | ![휴대폰](docs/screenshots/09-phone-ko.png) |

## 바로 시작

Python 3.10 이상이 필요합니다.

```
python -m pip install -r requirements.txt
python ledger/app.py
```

<http://localhost:8787>을 엽니다. 앱은 열릴 때마다 `statements/` 아래의 새 파일을 읽습니다.
끌 때는 Ctrl+C. 화면 언어는 홈 → 설정에서 바꿉니다 (처음부터 한국어로: 환경 변수 `LEDGER_LANG=ko`).

내 파일을 넣기 전에 샘플로 먼저 볼 수 있습니다 (넣은 뒤 앱을 다시 엽니다):

```
mkdir statements
copy samples\*.csv statements\        # macOS/Linux: cp samples/*.csv statements/
```

2년치 데모 전체는 <http://127.0.0.1:8791>에서:

```
python tools/make_demo.py --lang ko
python tools/make_demo.py --serve
```

## 내 명세서 넣기

1. 은행, 증권사, 회사 복리후생 쪽에서 명세서를 받습니다 (되도록 CSV, 없으면 PDF).
2. [표준 형식](docs/IMPORT_FORMATS.md)과 다르면, 스프레드시트에서 열 이름을 바꾸거나 내 은행용 리더를 하나 더합니다:
   [WRITING_IMPORTERS.md](docs/WRITING_IMPORTERS.md). 지어낸 은행의 CSV와 PDF를 읽는 완성된 예제가 두 개 들어 있습니다.
3. 파일을 `statements/`에 넣고 (또는 명세서 탭에서 올리고) 앱을 엽니다.
4. **명세서 → 확인할 줄**과 **분류** 탭을 한 번 정리하면, 그다음부터는 대부분 알아서 들어갑니다.

PDF를 읽으려면 poppler의 `pdftotext`가 필요합니다: Windows는 Git for Windows에 들어 있고, macOS는 `brew install poppler`,
Linux는 `apt install poppler-utils`.

Windows에서는 `pythonw.exe ledger\app.py --open`을 바로가기로 만들면 콘솔 창 없이 Edge 앱 창으로 열립니다.

## 개인정보

명세서와 DB는 `statements/`와 `data/`에만 있고 저장소에는 올라가지 않습니다. 서버는 127.0.0.1에서만 받습니다.
밖으로 나가는 요청은 주가와 환율 받기뿐이고 (종목 기호와 날짜만, 금액은 없음), 자세한 내용은 [PRIVACY.md](docs/PRIVACY.md)에 있습니다.

## 구성

```
ledger/            앱: 서버(app.py), 분류 규칙, 투자 계산, 로컬 AI, 선택 로그인
ledger/importers/  명세서 형식마다 파일 하나 (내 은행 리더는 여기에)
web/index.html     화면 전체 (HTML + CSS + JavaScript, 빌드 없음)
samples/           모든 형식의 작은 예제 파일 (지어낸 데이터)
tools/             make_samples.py, make_demo.py, build_static.py (웹 데모)
tests/             python tests/test_ledger.py
docs/              형식, 리더 만들기, 구조, 개인정보, 로컬 AI 문서와 demo/, screenshots/
```

문서는 영어로 되어 있고, 코드 주석은 영어와 한국어가 섞여 있습니다.

## 한계

- 캐나다 기준: 기준 통화 CAD, TFSA·RRSP·FHSA 등 캐나다 계좌 종류, 캐나다 은행(Bank of Canada) 환율.
  투자는 CAD와 USD를 읽고, 은행 줄의 다른 통화는 아직 건너뜁니다.
- 한 사람의 돈만 다룹니다 (공동 계좌 없음).
- 사실과 내가 넣은 가정으로 계산한 숫자를 보여 줄 뿐, 투자·세무 조언이 아닙니다.

## 기여

다른 은행·증권사 리더가 가장 반갑습니다. 실제 명세서가 아니라 **지어낸** 샘플과 `tests/test_ledger.py`의 검사를 같이 넣어 주세요.
보내기 전에 `python tests/test_ledger.py`를 돌려 주세요.

## 라이선스

[MIT](LICENSE)
