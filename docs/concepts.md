# 개념 표

이 repo의 PR 판정 블록(`~/.claude/rules/after-pr.md`)과 README가 쓰는 말의 뜻이다.
정의한 곳은 코드의 파일·줄이고, 줄 번호는 만든 시점 값이라 코드가 바뀌면 밀릴 수 있다.

## 용어

거주지 우선 비율을 LLM에 물을 때 PDF의 어느 부분을 주는지가 「묶음」이다.
코드가 규칙 1 → 2 → 3 순서로 처음 걸리는 것을 묶음으로 만들고(`ResidentBlockFinder.find`), 셋 다 못 찾으면 PDF 전체를 넘긴다(리포트 출처 `전체`).

| 이름 | 뜻 (한 줄) | 정의한 파일·줄 | 만든 티켓 |
| --- | --- | --- | --- |
| 규칙 1 · 일반공급 ①지역 묶음 | 일반공급 「2순위 : ①지역」 줄 아래 글이 든 3줄 안의 「①지역」 줄부터 다음 머리 기호 줄(줄 처음의 기호, 또는 줄 중간의 `■`)이나 「②」가 든 줄 앞까지. 끝 줄이 안 나와도 ①지역 줄부터 글이 든 줄 5개(빈 줄은 안 센다)에서 끝난다 | `src/cheongyak_extract/pdf_only/resident_block.py:120` (`_find_general_area_block`) | #152, #179(꼴을 넓히고 끝 판정에 줄 중간 `■`를 더함), #184(글이 든 줄 5개 상한) |
| 규칙 2 · 지역우선 공급기준 표 | 「지역우선 공급기준」으로 끝나는 제목 줄부터 같은 쪽 20줄. 그 20줄에 %가 하나도 없으면 그 제목은 건너뛴다 | `src/cheongyak_extract/pdf_only/resident_block.py:161` (`_find_region_table`) | #179 |
| 규칙 3 · 해당지역 우선 문장 | 문서에서 처음 나온 일반공급 절 제목 줄 아래(쪽을 넘어)에서 「경쟁이 있을 경우 … 거주자가/를/에게/에 우선」 문장이 시작하는 줄과 그 다음 줄. 제목 줄이 없으면 묶음을 내지 않는다 | `src/cheongyak_extract/pdf_only/resident_block.py:172` (`_find_priority_sentence`) | #179, #184(일반공급 절 제목 줄 아래만, 「거주자에」 추가) |
| 전체 | 세 규칙 모두 묶음을 못 찾아 거주지 질문에 PDF 전체 텍스트를 넘기는 경우 | `src/cheongyak_extract/pdf_only/evaluator.py:143` (`_extract_resident`의 `block is None` 가지) | #152 |
| 일반공급 절 제목 줄 | 줄 처음에 번호(`5`·`8.` 같은 숫자 1~2자리 또는 로마 숫자)와 「일반공급」이 오고 그 뒤가 `(`·줄 끝·「신청」인 줄. 예: 「5  일반공급 (「주택공급에 관한 규칙」 제27조)」, 「8. 일반공급」. 쓰지 말 말: 일반공급 헤더, 절 시작 줄 (제안: Claude) | `src/cheongyak_extract/pdf_only/resident_block.py:23` (`_GENERAL_TITLE`, 문서에서 처음 나온 줄을 찾는 `find_general_title`은 100, 목차 줄 걸러내기 `_TOC_TAIL`은 24) | #184 |
