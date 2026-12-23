"""명령 이름마다 함수 하나를 부른다. `python -m cheongyak_extract <명령>`."""

import argparse
import sys
from pathlib import Path

from cheongyak_extract.collect.notice_fetcher import NoticeFetcher, open_client
from cheongyak_extract.collect.raw_check import check_raw_dir
from cheongyak_extract.constants import (
    EXTRACT_NEW_REPORT,
    LLM_CACHE_DIR,
    RAW_DIR,
    REPORT_DIR,
    TEXT_MODES,
)
from cheongyak_extract.evaluate.pipeline import EvalPipeline
from cheongyak_extract.evaluate.reports.committed_reports import parse_pbnos
from cheongyak_extract.evaluate.reports.normalize_effect import measure_normalize_effect
from cheongyak_extract.extract.llm_ask import LlmAsk, read_model_name
from cheongyak_extract.pdf_only.evaluator import PdfFieldEvaluator
from cheongyak_extract.pdf_only.field_sets import RESIDENT_BLOCK_SET, TWO_FIELD_SET
from cheongyak_extract.pdf_only.reports.label_report import check_pdf_labels
from cheongyak_extract.pdf_only.reports.resident_bound import (
    write_comparison_report,
    write_snapshots,
)
from cheongyak_extract.source_check.source_checker import SourceChecker

EXTRACTORS = ("llm", "regex")
SOURCE_LABELS = Path("labels/pdf-values-20.json")  # 재는 공고 20건의 PDF 값
PDF_LABELS = Path("labels/pdf-only-50.json")  # --set tune: 기존 50건 세 필드
RESIDENT_LABELS = Path("labels/pdf-resident-30.json")  # --set test: 새 30건 거주지
JUDGE_FILE = Path("labels/source-judge.json")  # judge-source: jw가 어느 쪽이 맞는지 채우는 파일
_RESIDENT_BOUND_BASE = "a51fe89"  # 거주지 묶음 비교에서 main 쪽 값을 잰 커밋(#184)
# 정답·라벨 파일이 깨졌거나 파일을 못 읽을 때. RuntimeError는 pymupdf가 PDF를 못 열 때 난다
_INPUT_ERRORS = (ValueError, OSError, RuntimeError)


def parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    """명령과 옵션을 읽는다. 고른 명령의 함수가 `command`에 들어 있다.

    Args:
        argv: 명령줄 인자. None이면 sys.argv를 읽는다.
    """
    parser = argparse.ArgumentParser(prog="cheongyak_extract")
    commands = parser.add_subparsers(dest="cmd", required=True)
    _add_extract_commands(commands)
    _add_label_commands(commands)
    _add_measure_commands(commands)
    return parser.parse_args(argv)


def _add_extract_commands(commands: argparse._SubParsersAction) -> None:
    """수집과 필드 8개 추출 명령: run, eval, fetch, check-raw."""
    run_parser = commands.add_parser(
        "run", help="수집부터 LLM 추출·필드별 리포트까지 한 번에(OPENAI_API_KEY 필요)"
    )
    run_parser.add_argument("--n", type=int, default=3, help="처리할 공고 수")
    run_parser.add_argument("--out", type=Path, default=REPORT_DIR / "run.md", help="리포트 경로")
    run_parser.set_defaults(command=evaluate_latest)
    evaluate_parser = commands.add_parser(
        "eval", help="받아 둔 data/raw/<pbno>/만 읽어 리포트를 쓴다(청약홈 요청 없음)"
    )
    evaluate_parser.add_argument("--pbno", nargs="+", required=True, help="공고 번호")
    evaluate_parser.add_argument("--out", type=Path, required=True, help="리포트 경로")
    evaluate_parser.add_argument(
        "--no-sort", action="store_true", help="PDF 텍스트를 pymupdf 기본 순서로 뽑는다(비교용)"
    )
    evaluate_parser.add_argument(
        "--text",
        nargs="+",
        choices=TEXT_MODES,
        default=["T0"],
        help="PDF 텍스트 방식. T0=sort=True 텍스트, T1=T0 + 쪽의 표 markdown. 둘이면 나란히 쓴다",
    )
    evaluate_parser.add_argument(
        "--extractor",
        choices=EXTRACTORS,
        default="llm",
        help="llm=OpenAI로 추출(OPENAI_API_KEY 필요). regex=정규식 baseline, LLM을 부르지 않는다",
    )
    evaluate_parser.set_defaults(command=evaluate_saved)
    fetch_parser = commands.add_parser(
        "fetch", help="목록 N쪽부터 PDF 있는 공고를 n건 받는다(LLM 안 부름)"
    )
    fetch_parser.add_argument("--start-page", type=int, default=1, help="목록 시작 쪽")
    fetch_parser.add_argument("--n", type=int, required=True, help="받을 공고 수")
    fetch_parser.set_defaults(command=fetch_notices)
    check_raw_parser = commands.add_parser(
        "check-raw", help="data/raw/만 읽어 수집된 공고 수와 열리지 않는 PDF를 센다(요청 없음)"
    )
    check_raw_parser.add_argument(
        "--out", type=Path, default=REPORT_DIR / "raw.md", help="리포트 경로"
    )
    check_raw_parser.set_defaults(command=check_raw)


def _add_label_commands(commands: argparse._SubParsersAction) -> None:
    """사람이 적은 정답 파일을 읽는 명령: check-truth, judge-source, eval-pdf, check-pdf-labels."""
    check_truth_parser = commands.add_parser(
        "check-truth",
        help="청약홈 정답(HTML)과 공고문 PDF 값을 20건 대조한다(청약홈·OpenAI 요청 없음)",
    )
    check_truth_parser.add_argument("--labels", type=Path, default=SOURCE_LABELS)
    check_truth_parser.add_argument(
        "--out", type=Path, default=REPORT_DIR / "truth-check.md", help="리포트 경로"
    )
    check_truth_parser.set_defaults(command=check_truth)
    judge_source_parser = commands.add_parser(
        "judge-source",
        help="HTML 값·PDF 값·LLM 값이 정규화 뒤 하나라도 다른 칸을 jw가 판정할 파일로 "
        "만들고(있으면 읽고) 집계한다"
        "(청약홈·OpenAI 요청 없음)",
    )
    judge_source_parser.add_argument("--labels", type=Path, default=SOURCE_LABELS)
    judge_source_parser.add_argument(
        "--judge", type=Path, default=JUDGE_FILE, help="jw가 채우는 판정 파일"
    )
    judge_source_parser.add_argument(
        "--out", type=Path, default=REPORT_DIR / "source-judge.md", help="리포트 경로"
    )
    judge_source_parser.set_defaults(command=judge_source)
    evaluate_pdf_parser = commands.add_parser(
        "eval-pdf",
        help="PDF에만 있는 필드를 수동 정답으로 잰다(청약홈 요청 없음, OpenAI 호출). "
        "tune=기존 50건 세 필드, test=새 30건 거주지만",
    )
    evaluate_pdf_parser.add_argument(
        "--set", dest="set_name", choices=("tune", "test"), required=True
    )
    evaluate_pdf_parser.add_argument("--out", type=Path, required=True, help="리포트 경로")
    evaluate_pdf_parser.set_defaults(command=evaluate_pdf_fields)
    check_labels_parser = commands.add_parser(
        "check-pdf-labels", help="수동 정답 파일 둘(180칸)을 검사하고 요약을 쓴다(요청 없음)"
    )
    check_labels_parser.add_argument(
        "--out", type=Path, default=REPORT_DIR / "pdf-labels.md", help="리포트 경로"
    )
    check_labels_parser.set_defaults(command=check_labels)


def _add_measure_commands(commands: argparse._SubParsersAction) -> None:
    """규칙을 바꾼 효과를 재는 명령: snapshot-resident-bound, measure-normalize."""
    resident_bound_parser = commands.add_parser(
        "snapshot-resident-bound",
        help="149건의 거주지 묶음(규칙·쪽·글자 수·줄 수)을 재서 JSON으로 쓴다(요청 없음)",
    )
    resident_bound_parser.add_argument("--out", type=Path, required=True, help="JSON 경로")
    resident_bound_parser.add_argument(
        "--compare-to", type=Path, help="main 쪽 값 JSON. 주면 JSON 대신 비교 리포트를 --out에 쓴다"
    )
    resident_bound_parser.set_defaults(command=measure_resident_bound)
    normalize_parser = commands.add_parser(
        "measure-normalize", help="모의 추출값 24쌍의 일치 수를 정규화 전·후로 잰다"
    )
    normalize_parser.set_defaults(command=measure_normalize)


def evaluate_latest(args: argparse.Namespace) -> int:
    """`run`: 새 공고를 받아 LLM으로 뽑고 리포트를 쓴다.

    Args:
        args: 읽은 명령줄 옵션.

    Returns:
        종료 코드. 0이면 통과다.
    """
    ask = LlmAsk(read_model_name(), LLM_CACHE_DIR)
    with open_client() as client:
        result = EvalPipeline(RAW_DIR, args.out, ask).evaluate_latest_notices(args.n, client)
    # 정답 있음이 0이면 정확도·빈 칸이 `—`로 나와 추출 결과를 읽을 수 없다. 통과로 치지 않는다.
    no_truth = [metric.field for metric in result.metrics if metric.with_truth == 0]
    if no_truth:
        print(f"정답 있음이 0인 필드: {', '.join(no_truth)}", file=sys.stderr)
    return 0 if result.processed_count == args.n and not no_truth else 1


def evaluate_saved(args: argparse.Namespace) -> int:
    """`eval`: 받아 둔 공고를 다시 뽑아 리포트를 쓴다.

    Args:
        args: 읽은 명령줄 옵션.

    Returns:
        종료 코드. 0이면 통과다.
    """
    # regex면 OpenAI 클라이언트를 만들지 않는다. 키가 없어도 돈다
    ask = LlmAsk(read_model_name(), LLM_CACHE_DIR) if args.extractor == "llm" else None
    modes = tuple(dict.fromkeys(args.text))
    result = EvalPipeline(RAW_DIR, args.out, ask).evaluate_saved_notices(
        args.pbno, sort=not args.no_sort, modes=modes
    )
    return 0 if result.processed_count == len(args.pbno) * len(modes) else 1


def fetch_notices(args: argparse.Namespace) -> int:
    """`fetch`: 공고를 받아 저장만 한다.

    Args:
        args: 읽은 명령줄 옵션.

    Returns:
        종료 코드. 0이면 통과다.
    """
    with open_client() as client:
        result = NoticeFetcher(client, RAW_DIR).fetch_notices(args.start_page, args.n)
    print(f"받은 공고 {len(result.fetched)}건: {' '.join(result.fetched)}")
    retries_by_kind = ", ".join(
        f"{label} {result.retries.get(kind, 0)}"
        for kind, label in (("list", "목록"), ("detail", "상세"), ("pdf", "PDF"))
    )
    print(f"다시 시도 {sum(result.retries.values())}회({retries_by_kind})")
    for notice in result.skipped:
        print(f"건너뜀 {notice.pbno}: {notice.reason}")
    if result.stopped:
        print(f"멈춤: {result.stopped}")
    return 0 if result.stopped is None else 1


def check_raw(args: argparse.Namespace) -> int:
    """`check-raw`: 받아 둔 공고를 세고 열리지 않는 PDF를 찾는다.

    Args:
        args: 읽은 명령줄 옵션.

    Returns:
        종료 코드. 0이면 통과다.
    """
    summary = check_raw_dir(RAW_DIR, args.out)
    print(
        f"공고 디렉터리 {summary.dir_count}개, 수집된 공고 {len(summary.collected)}건, "
        f"열리지 않는 PDF {len(summary.unreadable)}건, PDF가 없는 공고 {len(summary.no_pdf)}건"
    )
    return 0 if not summary.unreadable else 1


def check_truth(args: argparse.Namespace) -> int:
    """`check-truth`: 청약홈 정답과 공고문 PDF 값을 대조한다.

    Args:
        args: 읽은 명령줄 옵션.

    Returns:
        종료 코드. 0이면 통과다.
    """
    try:
        result = _open_source_checker(args).check_truth(args.out)
    except _INPUT_ERRORS as error:
        print(f"대조할 수 없다: {error}", file=sys.stderr)
        return 1
    same_count = sum(cell.is_same for cell in result.cells)
    ungrounded_count = sum(cell.is_ungrounded for cell in result.cells)
    print(
        f"정규화 뒤 같은 칸 {same_count}/{len(result.cells)}, 근거를 못 찾은 칸 {ungrounded_count}"
    )
    return 0 if not ungrounded_count else 1


def judge_source(args: argparse.Namespace) -> int:
    """`judge-source`: jw가 판정할 칸을 고르고 판정을 집계한다.

    Args:
        args: 읽은 명령줄 옵션.

    Returns:
        종료 코드. 0이면 통과다.
    """
    try:
        result = _open_source_checker(args).judge_sources(args.judge, args.out)
    except _INPUT_ERRORS as error:
        print(f"판정 파일을 만들 수 없다: {error}", file=sys.stderr)
        return 1
    pending_count = sum(row.jw is None for row in result.rows)
    print(
        f"판정할 칸 {len(result.rows)}/{result.total}, 정규화로 빠진 칸 {len(result.dropped)}, "
        f"판정 전 {pending_count}, "
        f"재료가 빠진 칸 {sum(row.has_missing_material for row in result.rows)}, "
        f"근거를 못 찾은 칸 {len(result.ungrounded)}"
    )
    return 0 if not result.ungrounded else 1


def _open_source_checker(args: argparse.Namespace) -> SourceChecker:
    return SourceChecker(_read_test_pbnos(), RAW_DIR, args.labels, EXTRACT_NEW_REPORT)


def _read_test_pbnos() -> list[str]:
    """재는 공고 20건의 번호. extract-new.md 맨 위 목록에서 읽는다."""
    return parse_pbnos(EXTRACT_NEW_REPORT.read_text(encoding="utf-8"))


def evaluate_pdf_fields(args: argparse.Namespace) -> int:
    """`eval-pdf`: PDF에만 적힌 필드를 LLM으로 뽑아 수동 정답으로 잰다.

    Args:
        args: 읽은 명령줄 옵션.

    Returns:
        종료 코드. 0이면 통과다.
    """
    model = read_model_name()
    ask = LlmAsk(model, LLM_CACHE_DIR, schema=TWO_FIELD_SET.schema)  # 전매제한·신혼부부
    resident_ask = LlmAsk(model, LLM_CACHE_DIR, schema=RESIDENT_BLOCK_SET.schema)  # 거주지
    labels_path = PDF_LABELS if args.set_name == "tune" else RESIDENT_LABELS
    evaluator = PdfFieldEvaluator(RAW_DIR, ask, resident_ask)
    try:
        result = evaluator.evaluate(args.set_name, labels_path, args.out)
    except _INPUT_ERRORS as error:
        print(f"잴 수 없다: {error}", file=sys.stderr)
        return 1
    print(
        f"칸 {len(result.cells)}개, 건너뛴 공고 {len(result.skipped)}건, "
        f"정답 검사에 걸린 칸 {len(result.flagged_labels)}개, 입력 토큰 {result.input_tokens:,}"
    )
    return 0 if not result.skipped and not result.flagged_labels else 1


def check_labels(args: argparse.Namespace) -> int:
    """`check-pdf-labels`: 수동 정답 파일 둘을 검사한다.

    Args:
        args: 읽은 명령줄 옵션.

    Returns:
        종료 코드. 0이면 통과다.
    """
    try:
        cells = check_pdf_labels(RAW_DIR, PDF_LABELS, RESIDENT_LABELS, args.out)
    except _INPUT_ERRORS as error:
        print(f"정답을 검사할 수 없다: {error}", file=sys.stderr)
        return 1
    flagged_count = sum(bool(cell.problems) for cell in cells)
    print(f"칸 {len(cells)}개, 정답 검사에 걸린 칸 {flagged_count}개")
    return 0 if not flagged_count else 1


def measure_resident_bound(args: argparse.Namespace) -> int:
    """`snapshot-resident-bound`: 거주지 묶음을 재거나 main에서 잰 값과 비교한다.

    Args:
        args: 읽은 명령줄 옵션.

    Returns:
        종료 코드. 0이면 통과다.
    """
    if args.compare_to:
        command = (
            "uv run python -m cheongyak_extract snapshot-resident-bound "
            f"--compare-to {args.compare_to} --out {args.out}"
        )
        write_comparison_report(RAW_DIR, args.compare_to, args.out, command, _RESIDENT_BOUND_BASE)
        print(f"비교 리포트를 {args.out}에 썼다")
        return 0
    snapshots = write_snapshots(RAW_DIR, args.out)
    with_block = sum(snapshot.rule is not None for snapshot in snapshots.values())
    print(f"공고 {len(snapshots)}건, 묶음 있음 {with_block}건")
    return 0


def measure_normalize(_args: argparse.Namespace) -> int:
    """`measure-normalize`: 옵션이 없지만 다른 명령과 같은 방식으로 불려서 인자를 받는다.

    Args:
        _args: 쓰지 않는다.

    Returns:
        종료 코드. 0이면 통과다.
    """
    pairs_path = Path("tests/fixtures/pdf_forms.json")
    measure_normalize_effect(RAW_DIR, pairs_path, REPORT_DIR / "normalize.md")
    return 0


def main(argv: list[str] | None = None) -> int:
    """명령을 읽어 그 함수를 부른다.

    Args:
        argv: 명령줄 인자. None이면 sys.argv를 읽는다.

    Returns:
        종료 코드. 0이면 통과다.
    """
    args = parse_arguments(argv)
    return args.command(args)


if __name__ == "__main__":
    raise SystemExit(main())
