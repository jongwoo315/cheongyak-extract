"""여러 단계가 같이 쓰는 상수: 데이터 경로와 필드 이름."""

from pathlib import Path

RAW_DIR = Path("data/raw")  # 공고마다 data/raw/<공고번호>/{detail.html, notice.pdf}
LLM_CACHE_DIR = Path("data/llm")
REPORT_DIR = Path("reports")
EXTRACT_NEW_REPORT = REPORT_DIR / "extract-new.md"  # 재는 공고 20건의 맨 위 목록과 LLM 결과

# PDF 텍스트 방식. T0는 sort=True 텍스트만, T1은 T0 뒤에 그 쪽 표를 markdown으로 붙인다.
TEXT_MODES = ("T0", "T1")

# 상세 HTML 표에서 한 칸 값으로 읽히는 필드. 정답(truth.py)과 추출이 같은 키를 쓴다.
FIELDS = (
    "공급위치",
    "공급규모",
    "모집공고일",
    "당첨자 발표일",
    "계약일",
    "시행사",
    "시공사",
    "입주예정월",
)

# 필드마다 정규화 종류를 하나 붙인다. 종류별 함수는 evaluate/normalize.py에 있다.
FIELD_KINDS = {
    "공급위치": "주소",
    "공급규모": "세대수",
    "모집공고일": "날짜",
    "당첨자 발표일": "날짜",
    "계약일": "기간",
    "시행사": "회사명",
    "시공사": "회사명",
    "입주예정월": "월",
}

# 상세 HTML에는 없고 공고문 PDF에만 적힌 필드
RESALE = "전매제한 기간"
RESIDENT = "거주지 우선 비율"
INCOME = "신혼부부 소득 기준"
PDF_FIELDS = (RESALE, RESIDENT, INCOME)
