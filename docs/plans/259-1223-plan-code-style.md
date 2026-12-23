# #259 src 코드를 code-style 규칙에 맞춘다 (구현 계획)

**Tier:** B. 동작은 그대로 두고 파일 전부의 구조와 이름을 바꾼다. 되돌리기 쉽고 테스트 701개가 있다
**Notion:** #259 · **브랜치:** `claude/refactor-code-style-2bcd0c` (구현은 orch 루프가 아니라 세션에서 직접 한다)
**흐름:** 이미 있다. 단계를 새로 만들지 않는다

## jw 기준

「rules/code-style을 따라 리팩토링하고, 그 결과로 내가 읽기 쉬운 코드가 된다」

기준을 세운 사례: jw가 `cheongyak-rag` 코드를 읽고 쓴 `/Users/jw/prv/cheongyak-rag/proj_feedback.md`.
2026-12-23에 jw가 두 레포 리팩토링에서 클래스 규칙이 「제일 큰 문제」라고 했다.

Claude가 붙인 뜻: 앞 절반(「규칙을 따라」)은 아래 규칙 표의 모든 항목에 결과가 있는 것이다. 이 뜻으로 세면
기준을 세운 사례의 지적 중 다섯 가지가 이 레포에서도 걸린다: `_함수`를 다른 모듈이 import, 클래스 없이
같은 인자를 넘기는 함수들, `NamedTuple`·`dataclass`·dict 혼용, 부르는 함수가 아래에 있는 순서, `render()`·`run()` 같은 이름.
뒤 절반(「읽기 쉬운」)은 Claude가 재지 않는다. jw가 승인 때 구조를 보고, PR 게이트에서 코드를 읽고 판정한다.

## 통과 기준

1. 요청 없는 명령의 출력(stdout·stderr·종료 코드·만든 파일)이 변경 전과 바이트까지 같다. 명령 23개를 비교한다(`--help` 11개 포함)
2. LLM 경로는 가짜 LLM으로 비교한다. 저장해 둔 PDF로 만든 프롬프트가 변경 전과 글자까지 같다(OpenAI를 부르지 않는다)
3. 테스트가 모두 통과하고 개수가 701개 이상이다. 기대값은 바꾸지 않는다. 이름·import·호출 방식만 고친다
4. `ruff check` 오류 0(변경 전 1건: `compare.py:258` 줄 길이), `ruff format --check` 통과
5. 아래 규칙 표의 모든 항목에 결과가 적혀 있다
6. `docs/concepts.md`·`docs/flow.archify.json`의 `파일:줄`이 새 위치를 가리킨다

## 실패 징후

1. **jw 기준.** 규칙 표에서 「고친다」로 적은 항목 중 끝난 뒤에도 남은 위반 수. baseline: `_함수` import 7건(src 2, tests 5), 한 글자 파라미터 44개,
   부르는 함수가 아래에 있는 호출 169쌍 중 168쌍, Google style docstring 0개
   - 통과: 0건
   - 다시 고친다: 1~10건. 고친 뒤 다시 잰다
   - 미완: 11건 이상
2. **동작이 바뀜.** 비교한 출력에서 다른 파일이 하나라도 있으면 미완이다. 출력을 고치지 말고 코드를 고친다
3. **「읽기 쉬운」이 안 됨.** 숫자로 재지 않는다. jw가 파일 순서대로 읽다가 막힌 곳을 말하면 그것이 징후다

## 이번에 안 하는 것

- 버그 수정·기능 추가. 찾으면 PR 본문에 적는다
- 청약홈 요청(`run`, `fetch`)과 OpenAI 호출(`eval` 기본값, `eval-pdf`) 실행
- `labels/`·`reports/` 파일의 내용 변경. `labels/source-judge.json`의 `jw` 칸은 jw가 쓴 값이다
- 지난 `docs/plans/` 문서의 경로 수정

## 새 구조

단계마다 폴더 하나다. 글자(리포트)를 만드는 모듈은 그 단계의 `reports/`로 뺀다.

```
src/cheongyak_extract/
  __main__.py            명령마다 함수 하나. main()은 고르기만 한다
  compare.py             python -m cheongyak_extract.compare (명령 이름을 지키려고 이 자리에 둔다)
  constants.py           FIELDS · FIELD_KINDS · PDF_FIELDS · 데이터 경로
  errors.py              예외 전부
  models.py              Extraction · Extracted · Usage · SkippedNotice (여러 단계가 주고받는 타입)
  pdf_text.py            PDF 쪽 텍스트
  utils/                 text.py(공백 처리) · markdown.py(표) · files.py(리포트 쓰기)
  collect/               ① 청약홈에서 받는다
    listing.py           목록·상세 HTML 읽기
    notice_fetcher.py    NoticeFetcher
    raw_check.py         받아 둔 파일 확인
  extract/               ② 8필드를 뽑는다
    field_set.py         FieldSet, 8필드 설명과 프롬프트
    field_extractor.py   FieldExtractor (LLM 응답을 근거로 거른다)
    llm_ask.py           LlmAsk (OpenAI 호출과 캐시)
    regex_extract.py     정규식 baseline
  evaluate/              ③ 청약홈 값과 비교해 점수를 낸다
    truth.py  normalize.py  metrics.py
    pipeline.py          NoticeAnalyzer · EvalPipeline
    reports/             eval_report.py · committed_reports.py · regex_vs_llm.py · normalize_effect.py
  pdf_only/              ④ PDF에만 있는 필드 3개
    field_sets.py        필드 설명과 프롬프트
    values.py            값의 정규형·꼴 검사
    resident_block.py    ResidentBlockFinder (규칙 1·2·3)
    samples.py           공고 고르기
    labels.py            LabelChecker (수동 정답 검사)
    evaluator.py         PdfFieldEvaluator
    reports/             label_report.py · score_report.py · resident_bound.py
  source_check/          ⑤ HTML 값과 PDF 값 중 어느 쪽이 맞나
    truth_cells.py       칸마다 대조
    judge_file.py        JudgeFile (jw 판정 파일)
    source_checker.py    SourceChecker
    reports/             truth_report.py · judge_report.py
```

### 어느 함수가 어느 클래스의 메서드가 되나

| 클래스 | 메서드가 되는 지금 함수 | 계속 넘기던 인자(→ 속성) |
| --- | --- | --- |
| `NoticeFetcher` | `fetch.py`의 `_request` `download` `fetch_notices` | `client` `raw_dir` `pause` `retries` |
| `FieldSet` (있던 것) | `_schema` `build_prompt` | 필드 이름·설명·머리말 |
| `FieldExtractor` | `extract_rules` `extract`, 토큰 읽기 `_used` | `ask` `fields` |
| `LlmAsk` (있던 것) | 캐시 읽기·쓰기를 메서드로 나눈다. `make_ask`는 없앤다 | 그대로 |
| `Doc` (있던 것) | `with_rule` `_state` | 공고 하나의 정답·추출값 |
| `EvalReport` | `metrics` `render_markdown` `render_wrong` `render_shape_errors` `render_usage` `render_counts` `render_summary` `render_rule_table` `render_field_rates` `pipeline._body` | `docs` `fields` |
| `TextModeReport` | `render_mode_table` `render_token_ratio` `_input_tokens` | `by_mode` `fields` |
| `NoticeAnalyzer` | `pipeline._analyze`, `compare.regex_cells` | `raw_dir` `ask` |
| `EvalPipeline` | `run` `evaluate` `_report` | `raw_dir` `report_path` `ask` |
| `ResidentBlockFinder` | `_lines` `_block_rule_1·2·3` `general_title` `_sentences` `resident_block` `rule_lines` | `pages` |
| `LabelChecker` | `check_labels` `_problems` `_resident_problems` `_load` | 정답 파일·공고 목록·쪽 텍스트·필드 |
| `LabelReport` | `render_labels`를 절마다 메서드로 나눈다 | `files` `rules` `blocks` `whole` |
| `PdfFieldEvaluator` | `evaluate_pdf` `_extract_notice` | `raw_dir` `ask` `resident_ask` |
| `ScoreReport` | `render_eval` `_count_table` `_source_table` `_n` | 칸 목록 |
| `BoundComparison` | `compare` `_sentence_place` `_shape` | `before` `texts` |
| `JudgeFile` | `load_judge` `merge_judge` `dropped_judge` `_no_dup` | 파일의 행 |
| `SourceChecker` | `truth_check.py`의 `_load` `run_check` `run_judge` | `pbnos` `raw_dir` `labels_path` `extract_new` `expected` |
| `RegexVsLlmReport` | `compare.py`의 `render` `_field_table` `_by_field` | 칸 목록·LLM 숫자 |

함수로 두는 것(상태가 없고 값 하나를 받아 값 하나를 돌려준다): `normalize.py` 전부, `regex_extract.py`의 줄 찾기 함수,
`values.py`의 정규형·꼴 검사, `listing.py`의 HTML 읽기, `truth.py`, `committed_reports.py`의 리포트 읽기, `utils/`.

## 규칙 표

`결과`는 구현이 끝난 뒤 채운다.

| 절 | 규칙 | 지금 | 할 일 | 결과 |
| --- | --- | --- | --- | --- |
| 이름 | 함수는 동사 + 대상 | 걸림: `scan` `render`(4곳) `run` `pages` `tally` `count` `cross` `pick` `snap` `cause` 등 | 고친다 | 고쳤다. 남은 것 0 |
| 이름 | 넓은 동사 금지(`run` `make` `compare` 등) | 걸림 6곳 | 고친다 | 고쳤다. 남은 것 0 (`main`은 예외) |
| 이름 | 반환값을 받는 변수 이름 | 걸림: `got` `found` `out` | 고친다 | 고쳤다. 남은 것 0 |
| 이름 | 한 글자 변수·파라미터 | 걸림: 파라미터 44개, 대입 36개, 반복 변수 35개 | 고친다. comprehension 안도 포함 | 고쳤다. 남은 것 0 |
| 이름 | 플래그·필드 이름 | 걸림: `Doc.blanked` `sum_off` `only` `whole` `bad` | 고친다 | 고쳤다. `is_`·`has_`로 시작하거나 무엇인지 말하는 명사다 |
| 이름 | 클래스·property는 명사 | 걸림: `Reread` `Checked` `Judged` `Scored` `Split` | 고친다 | 고쳤다 (`RereadCell` `TruthCheckResult` `JudgeResult` `RegexCell` `NoticeSplit`) |
| 모듈 | 한 모듈 한 역할 | 걸림: `pdf_fields.py` 965줄, `truth_check.py` 568줄, `extract.py` | 나눈다 | 나눴다. 가장 긴 파일이 965줄에서 388줄이 됐다(`__main__.py`. docstring이 늘어난 값) |
| 모듈 | `main` 있는 모듈에 남이 쓰는 함수 금지 | 걸림: `compare.py`의 `parse_pbnos` `parse_llm_new` `regex_cells` | 옮긴다 | 옮겼다. 두 `main` 모듈에서 다른 모듈이 import하는 것 0 |
| 모듈 | 예외·공용 타입·상수는 전용 모듈 | 걸림: 예외 5개가 파일 3개에 있다 | `errors.py` `models.py` `constants.py` | `errors.py` `models.py` `constants.py`로 모았다. 한 폴더만 쓰는 타입은 그 폴더에 둔다 |
| 모듈 | `utils/`는 주제별 파일 | 없음(폴더가 없다) | 새로 만든다 | 만들었다 (`text.py` `markdown.py` `files.py`) |
| 모듈 | `_함수`를 다른 모듈이 import 금지 | 걸림 7건과 `_table` `_blank` `_squash` `_cell` | 고친다. 테스트도 공개 이름을 쓴다 | 0건 (src·tests) |
| 모듈 | 같은 일을 하는 함수 두 개 금지 | 걸림: 칸 검사 2벌, `_table` 2벌, `_pct` 2벌 | 합친다. 아래 「합치지 않는 것」은 남긴다 | 합쳤다. 정답 칸 검사는 `quoted_value.py` 하나다 |
| 모듈 | 폴더는 기능별, 리포트는 `reports/` | 걸림: 파일 16개가 한 폴더에 있다 | 위 구조 | 위 구조대로 폴더 5개 |
| 클래스 | 같은 인자 묶음은 클래스로 | 걸림: 위 표 | 고친다 | 클래스 17개로 묶었다(데이터 타입 제외). 위 표의 함수가 메서드가 됐다 |
| 클래스 | 상태 없고 메서드 하나면 함수 | 없음 | 새 클래스가 여기 걸리지 않게 본다 | 걸린 것 0 |
| 클래스 | 데이터 타입은 `dataclass` 하나 | 걸림: `NamedTuple` 19개, `(공고, 이유)` tuple, 판정 행 dict, 묶음 값 dict | `dataclass`로 바꾼다. JSON은 `to_dict`·`from_dict` | 고쳤다. `NamedTuple` 0개. JSON은 `dataclasses.asdict`와 생성자로 쓰고 읽는다 |
| 클래스 | 클래스 안 순서 | 없음 | 새 클래스에 지킨다 | 걸린 것 0 |
| 순서 | 부르는 함수가 위 | 걸림: 169쌍 중 168쌍 | 고친다. 함수를 값으로 담는 dict 2개(`normalize` `regex_extract`)는 함수 아래에 둔다(Python이 import 때 읽는다) | 고쳤다. 남은 것 0. `main`은 규칙대로 맨 아래, dict 2개는 함수 아래 |
| 순서 | import → 상수 → 타입 → 함수 | 걸림: 8개 파일 | 고친다 | 고쳤다. 단 `labels` `label_report` `resident_bound`(리포트) 3곳은 부르는 함수가 클래스 위에 있다. 「부르는 함수가 위」를 따랐다 |
| 함수 | 안 쓰는 파라미터 | 걸림 1곳: `measure._strip(field)` | `_field` + 이유 주석 | 고쳤다. 남은 것 0 |
| 함수 | 함수 안 함수 | 걸림 1곳: `render_usage`의 `n`. `fetch_notices`의 `finish`도 없앤다 | 고친다. `_labelled`의 `finder`는 바깥 변수를 잡으므로 둔다 | `find_labelled_value` 1곳은 바깥 변수를 잡으므로 둔다 |
| 예외 | 입력 오류는 직접 만든 예외 | 걸림: 정답·판정·리포트 파일 오류가 전부 `ValueError` | `ValueError`를 상속한 예외 3개로 바꾼다. 잡는 쪽 동작은 같다 | 고쳤다 (`LabelFileError` `JudgeFileError` `ReportFormatError`) |
| 예외 | `assert`를 입력 검증에 쓰지 않는다 | 없음 | — | 걸린 것 0 |
| 예외 | 넓게 잡지 않는다 | 걸림 2곳: PDF 열기(`pdf_text` `pipeline`) | 이번에 안 함. pymupdf 예외 종류를 좁히면 동작이 바뀔 수 있다 | 이번에 안 함. 2곳 그대로 |
| python | ruff 규칙 | 이미 켜져 있다. 오류 1건 | 고친다 | 오류 0 |
| python | 빈 컨테이너는 `if not` | 없음 | — | 걸린 것 0 |
| python | comprehension은 `for` 하나·조건 하나 | 걸림 5곳 | 고친다 | 고쳤다. 남은 것 0 |
| python | 반복문 안 `+=` 문자열 | 걸림: 4개 파일 | 리스트에 담고 `join` | 고쳤다. 남은 것 0 |
| python | 줄바꿈은 괄호 | 걸림 없음(프롬프트 문자열 첫 줄의 `\` 2곳은 줄바꿈이 아니라 문자열 문법이다) | — | 걸린 것 0 |
| docstring | public 함수·클래스에 Google style | 걸림: 0개 | 전부 쓴다 | 전부 썼다. 빠진 것 0 |

합치지 않는 것: `raw_check`의 표와 `compare`의 칸 글자 바꾸기. 줄바꿈·`|`를 다르게 다뤄서 합치면 리포트 글자가 달라질 수 있다.
이름만 서로 다르게 짓는다.

## Task

Task마다 테스트를 통과시키고 커밋 하나를 만든다.

1. 바탕: `constants` `errors` `models` `utils/` `pdf_text`
2. `collect/`
3. `extract/`
4. `evaluate/`와 `compare.py`
5. `pdf_only/`
6. `source_check/`
7. `__main__.py`를 명령마다 함수로 나눈다
8. 문서: `docs/concepts.md` `docs/flow.archify.json` README. README는 코드 경로와 흐름 이름을 고치고, 「실행」 절을 「사용 방법」으로 바꿔 설치·테스트 명령을 더한다
9. 규칙 표의 결과 칸, 출력 비교, PR

## Pre-PR 점검

- 새 환경변수: `git diff main...HEAD`에서 `os.environ` 추가 줄 확인
- 실행 확인: CLI라 서버가 없다. 위 명령 23개를 돌린다
- 전체 테스트와 ruff 결과를 보인다
- README의 실행 예 하나를 적힌 그대로 돌리고 종료 코드를 보인다
- PR 본문 맨 위에 `## 착수 전 기준 (jw)` 절을 둔다. jw 기준 원문과 결과를 적는다
