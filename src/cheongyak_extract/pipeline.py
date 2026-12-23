"""수집 -> PDF 텍스트 -> 추출 -> 정답 파싱 -> 리포트를 한 번에 잇는다."""

import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import httpx

from cheongyak_extract.collect.notice_fetcher import NoticeFetcher
from cheongyak_extract.constants import FIELDS
from cheongyak_extract.errors import BadResponse, ContextExceeded, Skipped, UnusableNotice
from cheongyak_extract.extract.field_extractor import DEFAULT_RULE, FieldExtractor
from cheongyak_extract.extract.regex_extract import regex_extract
from cheongyak_extract.models import Ask
from cheongyak_extract.pdf_text import read_pages as pages
from cheongyak_extract.report import (
    Doc,
    FieldMetrics,
    metrics,
    render_counts,
    render_field_rates,
    render_markdown,
    render_mode_table,
    render_rule_table,
    render_shape_errors,
    render_summary,
    render_token_ratio,
    render_usage,
    render_wrong,
)
from cheongyak_extract.truth import parse_truth


class Result(NamedTuple):
    metrics: list[FieldMetrics]
    processed: int
    skipped: list[tuple[str, str]]  # (pblancNo, 이유)


def _analyze(pbno: str, out: Path, ask: Ask | None, sort: bool = True, mode: str = "T0") -> Doc:
    """out(data/raw/<pbno>/)의 detail.html·notice.pdf로 추출하고 Doc을 만든다. mode는 T0·T1.

    ask가 None이면 LLM을 부르지 않고 정규식(regex_extract)으로 뽑는다.
    """
    for name in ("detail.html", "notice.pdf"):
        if not (out / name).exists():
            raise UnusableNotice(f"{name} 없음")
    try:
        text = pages(out / "notice.pdf", sort=sort, tables=mode == "T1")
    except Exception as e:  # 열기·텍스트 뽑기 실패가 한 가지 예외가 아니다(#146 리뷰 13)
        raise UnusableNotice(f"PDF를 열 수 없음: {e}") from e
    if not any(t.strip() for t in text):
        raise UnusableNotice("텍스트 없음(스캔 PDF로 보임)")
    truth = parse_truth((out / "detail.html").read_text(encoding="utf-8"))
    if ask is None:
        return Doc(pbno, truth, regex_extract(text), text)
    try:
        by_rule = FieldExtractor(ask).extract_by_rule(text)
    except ContextExceeded as e:
        raise UnusableNotice(f"컨텍스트 한도 초과: {e}") from e
    except BadResponse as e:  # 이 공고의 응답만 못 쓴다. 인증·한도 오류는 잡지 않고 멈춘다
        raise UnusableNotice(f"LLM 응답을 쓸 수 없음: {e}") from e
    got = by_rule[DEFAULT_RULE]
    usage = getattr(ask, "last_usage", None)
    return Doc(pbno, truth, got.fields, text, got.blank_reasons, usage, by_rule)


def _body(docs: list[Doc], ask: Ask | None) -> str:
    md = render_markdown(metrics(docs, FIELDS)) + "\n"
    if ask is None:  # 정규식: A·B·C안, LLM이 값을 준 칸, 토큰이 없다
        md += render_counts(docs, FIELDS)
        return md + "\n틀리게 채운 칸:\n\n" + render_wrong(docs, FIELDS)
    if DEFAULT_RULE == "C":
        md += (
            "표의 「지어낸 값」·「근거 위치 맞음」은 근거 문장이 PDF에 없어도 값이 그 쪽에 있어 "
            "남긴 칸(C안)까지 센다. 값이 틀렸다는 뜻이 아니다.\n\n"
        )
    md += render_summary(docs, FIELDS)
    if rule_table := render_rule_table(docs, FIELDS):
        md += f"\n값을 남기는 조건 A·B·C안 (같은 LLM 응답에 건 결과):\n\n{rule_table}"
        md += f"\n필드별 맞은 칸:\n\n{render_field_rates(docs, FIELDS)}"
    md += "\n틀리게 채운 칸:\n\n" + render_wrong(docs, FIELDS)
    md += render_shape_errors(docs)
    md += "\n토큰:\n\n" + render_usage(docs)
    return md


def _report(
    title: str,
    by_mode: dict[str, list[Doc]],
    skipped: list[tuple[str, str]],
    report_path: Path,
    ask: Ask | None,
) -> Result:
    """by_mode: 텍스트 방식 -> Doc들. 방식이 둘 이상이면 방식마다 절을 나눈다."""
    docs = [d for ds in by_mode.values() for d in ds]
    pbnos = list(dict.fromkeys(d.pbno for d in docs))
    md = f"# {title}\n\n공고 {len(pbnos)}건: {', '.join(pbnos)}\n\n"
    if ask is None:
        md += "추출: 정규식(regex_extract). LLM을 부르지 않았다.\n\n"
    else:
        if model := getattr(ask, "model", None):
            md += f"모델: {model}\n\n"
        md += "텍스트 방식별 결과:\n\n" + render_mode_table(by_mode, FIELDS)
        md += render_token_ratio(by_mode) + "\n"
    for mode, mode_docs in by_mode.items():
        if len(by_mode) > 1:
            md += f"## {mode}\n\n"
        md += _body(mode_docs, ask)
        md += "\n"
    if skipped:
        md += "건너뛴 공고:\n\n" + "".join(f"- {pbno}: {why}\n" for pbno, why in skipped)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(md, encoding="utf-8")
    print(md)
    return Result(metrics(docs, FIELDS), len(docs), skipped)


def run(
    n: int,
    client: httpx.Client,
    raw_dir: Path,
    report_path: Path,
    ask: Ask,
    pause: Callable[[float], None] = time.sleep,
) -> Result:
    fetcher = NoticeFetcher(client, raw_dir, pause)
    listed_notices = fetcher.read_latest_notices()
    docs: list[Doc] = []
    skipped: list[tuple[str, str]] = []
    for notice in listed_notices:
        pbno = notice.pbno
        if len(docs) == n:
            break
        try:
            out = fetcher.download_notice(notice)
        except Skipped as e:
            skipped.append((pbno, str(e)))
            continue
        except httpx.HTTPError as e:
            skipped.append((pbno, f"다운로드 실패: {type(e).__name__}: {e}"))
            continue
        try:
            docs.append(_analyze(pbno, out, ask))
        except UnusableNotice as e:
            skipped.append((pbno, str(e)))
    return _report("run 리포트", {"T0": docs}, skipped, report_path, ask)


def evaluate(
    pbnos: list[str],
    raw_dir: Path,
    ask: Ask | None,
    report_path: Path,
    sort: bool = True,
    modes: tuple[str, ...] = ("T0",),
) -> Result:
    """이미 받아 둔 data/raw/<pbno>/만 읽는다. 청약홈에 요청하지 않는다.

    modes의 텍스트 방식마다 같은 공고를 따로 추출해 한 리포트에 나란히 쓴다.
    ask가 None이면 LLM 대신 정규식으로 뽑는다(OpenAI를 부르지 않는다).
    """
    by_mode: dict[str, list[Doc]] = {m: [] for m in modes}
    skipped: list[tuple[str, str]] = []
    for pbno in pbnos:
        for mode in modes:
            try:
                by_mode[mode].append(_analyze(pbno, raw_dir / pbno, ask, sort, mode))
            except UnusableNotice as e:
                why = f"{raw_dir / pbno}: {e}"
                skipped.append((pbno, f"{mode}: {why}" if len(modes) > 1 else why))
    return _report("eval 리포트", by_mode, skipped, report_path, ask)
