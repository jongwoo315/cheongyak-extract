from dataclasses import replace

import pytest

from cheongyak_extract import __main__ as cli
from cheongyak_extract.collect.notice_fetcher import FetchResult, NoticeFetcher
from cheongyak_extract.evaluate.metrics import FieldMetrics
from cheongyak_extract.evaluate.pipeline import EvalPipeline, EvalResult
from cheongyak_extract.models import SkippedNotice
from cheongyak_extract.pdf_only.evaluator import PdfFieldEvaluator
from cheongyak_extract.source_check.judge_file import JudgeRow
from cheongyak_extract.source_check.source_checker import SourceChecker
from cheongyak_extract.source_check.truth_cells import TruthCheckResult

ASK = object()


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch):
    made = []

    def make(model, cache_dir, **kw):
        made.append((model, str(cache_dir)))
        return ASK

    monkeypatch.setattr(cli, "LlmAsk", make)
    monkeypatch.setattr(cli, "read_model_name", lambda: "m-env")
    return made


def fake_run(with_truth: int, processed: int = 3):
    row = FieldMetrics("f", with_truth, 0.0, 1.0, 0, 0, None)
    return lambda *a, **k: EvalResult([row], processed, [])


def test_exit_0_when_all_processed_and_every_field_has_truth(monkeypatch):
    monkeypatch.setattr(EvalPipeline, "evaluate_latest_notices", fake_run(3))
    assert cli.main(["run", "--n", "3"]) == 0


def test_exit_1_when_fewer_announcements_processed(monkeypatch):
    monkeypatch.setattr(EvalPipeline, "evaluate_latest_notices", fake_run(3, processed=2))
    assert cli.main(["run", "--n", "3"]) == 1


def test_exit_1_when_a_field_has_no_truth(monkeypatch):
    monkeypatch.setattr(EvalPipeline, "evaluate_latest_notices", fake_run(0))
    assert cli.main(["run", "--n", "3"]) == 1


def test_run_passes_n_default_paths_and_llm_ask(monkeypatch, fake_llm):
    calls = []

    def spy(pipeline, count, client):
        calls.append((count, pipeline.raw_dir, pipeline.report_path, pipeline.ask))
        return EvalResult([FieldMetrics("f", 3, 0.0, 1.0, 0, 0, None)], 5, [])

    monkeypatch.setattr(EvalPipeline, "evaluate_latest_notices", spy)
    assert cli.main(["run", "--n", "5"]) == 0
    n, raw_dir, report_path, ask = calls[0]
    assert (n, str(raw_dir), str(report_path), ask) == (5, "data/raw", "reports/run.md", ASK)
    assert fake_llm == [("m-env", "data/llm")]


def test_eval_reads_only_the_given_notices_offline(monkeypatch):
    calls = []

    def spy(pipeline, pbnos, sort=True, modes=("T0",)):
        paths = (str(pipeline.raw_dir), pipeline.ask, str(pipeline.report_path))
        calls.append((pbnos, *paths, sort, modes))
        return EvalResult([], len(pbnos), [])

    def no_network():
        raise AssertionError("eval은 청약홈에 요청하지 않는다")

    monkeypatch.setattr(EvalPipeline, "evaluate_saved_notices", spy)
    monkeypatch.setattr(cli, "open_client", no_network)
    args = ["eval", "--pbno", "2026000518", "2026000530", "--out", "reports/x.md"]
    assert cli.main(args) == 0
    assert calls == [(["2026000518", "2026000530"], "data/raw", ASK, "reports/x.md", True, ("T0",))]
    assert cli.main([*args, "--no-sort"]) == 0
    assert calls[-1][4] is False


def test_eval_text_option_picks_the_text_modes(monkeypatch):
    calls = []
    monkeypatch.setattr(
        EvalPipeline,
        "evaluate_saved_notices",
        lambda *a, **k: calls.append(k.get("modes")) or EvalResult([], 1, []),
    )
    args = ["eval", "--pbno", "A", "--out", "x.md"]
    cli.main([*args, "--text", "T0", "T1"])
    cli.main([*args, "--text", "T1"])
    assert calls == [("T0", "T1"), ("T1",)]
    with pytest.raises(SystemExit):
        cli.main([*args, "--text", "T2"])


def test_eval_exit_code_counts_one_result_per_notice_and_text_mode(monkeypatch):
    args = ["eval", "--pbno", "A", "--out", "x.md", "--text", "T0", "T1"]
    monkeypatch.setattr(
        EvalPipeline, "evaluate_saved_notices", lambda *a, **k: EvalResult([], 2, [])
    )
    assert cli.main(args) == 0
    monkeypatch.setattr(
        EvalPipeline,
        "evaluate_saved_notices",
        lambda *a, **k: EvalResult([], 1, [SkippedNotice("A", "T1: 건너뜀")]),
    )
    assert cli.main(args) == 1
    # 같은 방식을 두 번 주면 한 번으로 센다
    monkeypatch.setattr(
        EvalPipeline, "evaluate_saved_notices", lambda *a, **k: EvalResult([], 1, [])
    )
    assert cli.main(["eval", "--pbno", "A", "--out", "x.md", "--text", "T0", "T0"]) == 0


def test_eval_exits_1_when_some_notice_was_skipped(monkeypatch):
    monkeypatch.setattr(
        EvalPipeline,
        "evaluate_saved_notices",
        lambda *a, **k: EvalResult([], 1, [SkippedNotice("B", "notice.pdf 없음")]),
    )
    assert cli.main(["eval", "--pbno", "A", "B", "--out", "x.md"]) == 1


def test_eval_extractor_defaults_to_llm(monkeypatch, fake_llm):
    calls = []
    monkeypatch.setattr(
        EvalPipeline,
        "evaluate_saved_notices",
        lambda pipeline, *a, **k: calls.append(pipeline.ask) or EvalResult([], 1, []),
    )
    assert cli.main(["eval", "--pbno", "A", "--out", "x.md"]) == 0
    assert cli.main(["eval", "--pbno", "A", "--out", "x.md", "--extractor", "llm"]) == 0
    assert calls == [ASK, ASK]
    assert len(fake_llm) == 2


def test_eval_regex_makes_no_llm_client_and_needs_no_api_key(monkeypatch, fake_llm):
    calls = []
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(
        EvalPipeline,
        "evaluate_saved_notices",
        lambda pipeline, *a, **k: calls.append(pipeline.ask) or EvalResult([], 1, []),
    )
    monkeypatch.setattr(cli, "read_model_name", lambda: pytest.fail("모델을 읽지 않는다"))
    assert cli.main(["eval", "--pbno", "A", "--out", "x.md", "--extractor", "regex"]) == 0
    assert calls == [None]  # ask가 없으면 evaluate가 정규식으로 뽑는다
    assert fake_llm == []  # LlmAsk를 부르지 않는다


def test_eval_rejects_unknown_extractor():
    with pytest.raises(SystemExit):
        cli.main(["eval", "--pbno", "A", "--out", "x.md", "--extractor", "rule"])


def test_eval_requires_pbno_and_out():
    for args in (["eval", "--out", "x.md"], ["eval", "--pbno", "A"]):
        with pytest.raises(SystemExit):
            cli.main(args)


def test_fetch_passes_page_n_and_raw_dir_and_prints_the_fetched_numbers(monkeypatch, capsys):
    calls = []

    class Spy:
        def __init__(self, client, raw_dir):
            self.raw_dir = raw_dir

        def fetch_notices(self, start_page, count):
            calls.append((str(self.raw_dir), start_page, count))
            return FetchResult(["2026000508", "2026000507"], [], None)

    def no_llm(*a):
        raise AssertionError("fetch는 LLM을 만들지 않는다")

    monkeypatch.setattr(cli, "NoticeFetcher", Spy)
    monkeypatch.setattr(cli, "LlmAsk", no_llm)
    assert cli.main(["fetch", "--start-page", "2", "--n", "20"]) == 0
    assert calls == [("data/raw", 2, 20)]
    assert "2026000508 2026000507" in capsys.readouterr().out


def test_fetch_prints_what_it_got_and_exits_1_when_it_stopped_early(monkeypatch, capsys):
    result = FetchResult(["2026000508"], [], "429 3번 연속")
    monkeypatch.setattr(NoticeFetcher, "fetch_notices", lambda *a: result)
    assert cli.main(["fetch", "--start-page", "2", "--n", "20"]) == 1
    out = capsys.readouterr().out
    assert "2026000508" in out and "429 3번 연속" in out


def test_fetch_prints_how_many_requests_were_retried(monkeypatch, capsys):
    result = FetchResult(["2026000508"], [], None, {"list": 1, "pdf": 2})
    monkeypatch.setattr(NoticeFetcher, "fetch_notices", lambda *a: result)
    assert cli.main(["fetch", "--n", "1"]) == 0
    assert "다시 시도 3회(목록 1, 상세 0, PDF 2)" in capsys.readouterr().out


def test_check_raw_reads_data_raw_writes_the_report_and_needs_no_llm(monkeypatch, fake_llm, capsys):
    from cheongyak_extract.collect.raw_check import RawDirSummary

    calls = []

    def fake(raw_dir, out):
        calls.append((str(raw_dir), str(out)))
        return RawDirSummary(3, ["A", "B"], [], [("C", "상세에 공고문 링크 없음")], [])

    monkeypatch.setattr(cli, "check_raw_dir", fake)
    assert cli.main(["check-raw"]) == 0
    assert calls == [("data/raw", "reports/raw.md")]
    assert fake_llm == []  # LlmAsk를 부르지 않는다
    assert "수집된 공고 2건" in capsys.readouterr().out


def test_check_raw_exits_1_when_a_pdf_does_not_open(monkeypatch):
    from cheongyak_extract.collect.raw_check import RawDirSummary

    monkeypatch.setattr(
        cli, "check_raw_dir", lambda *a: RawDirSummary(1, [], [("A", "FileDataError")], [], [])
    )
    assert cli.main(["check-raw", "--out", "x.md"]) == 1


def test_check_truth_command_makes_no_client_and_passes_paths(monkeypatch):
    calls = []

    def spy(checker, out):
        paths = (checker.raw_dir, checker.labels_path, checker.extract_new_path, out)
        calls.append((len(checker.pbnos), *map(str, paths)))
        return TruthCheckResult([], [], [])

    def no_network(*a, **k):
        raise AssertionError("check-truth는 청약홈·OpenAI에 요청하지 않는다")

    monkeypatch.setattr(SourceChecker, "check_truth", spy)
    monkeypatch.setattr(cli, "open_client", no_network)
    monkeypatch.setattr(cli, "LlmAsk", no_network)
    monkeypatch.setattr(
        cli, "_read_test_pbnos", lambda: ["2026000001", "2026000002"]
    )  # reports/extract-new.md 맨 위 목록
    assert cli.main(["check-truth"]) == 0
    assert calls == [
        (
            2,
            "data/raw",
            "labels/pdf-values-20.json",
            "reports/extract-new.md",
            "reports/truth-check.md",
        )
    ]


@pytest.mark.parametrize(
    "error", [ValueError("칸 수"), FileNotFoundError("data/raw"), RuntimeError("pdf")]
)
def test_check_truth_exits_1_with_a_message_when_it_cannot_compare(monkeypatch, capsys, error):
    def boom(*a, **k):
        raise error

    monkeypatch.setattr(cli, "_read_test_pbnos", lambda: ["2026000001"])
    monkeypatch.setattr(SourceChecker, "check_truth", boom)
    assert cli.main(["check-truth"]) == 1
    assert "대조할 수 없다" in capsys.readouterr().err


def test_check_truth_exits_1_when_a_quote_is_not_found(monkeypatch, capsys):
    from cheongyak_extract.source_check.truth_cells import TruthCell

    ungrounded = TruthCell("2026000001", "공급규모", "100", "100", 2, "없는 문장", None, True, True)
    monkeypatch.setattr(cli, "_read_test_pbnos", lambda: ["2026000001"])
    monkeypatch.setattr(
        SourceChecker, "check_truth", lambda *a, **k: TruthCheckResult([ungrounded], [], [])
    )
    assert cli.main(["check-truth"]) == 1
    assert capsys.readouterr().out.strip() == "정규화 뒤 같은 칸 1/1, 근거를 못 찾은 칸 1"


def pdf_result(skipped=(), problems=()):
    from cheongyak_extract.pdf_only.scores import PdfEvalResult

    return PdfEvalResult([], list(skipped), list(problems), 0)


@pytest.mark.parametrize(
    "which,labels", [("tune", "labels/pdf-only-50.json"), ("test", "labels/pdf-resident-30.json")]
)
def test_eval_pdf_passes_the_set_labels_and_one_ask_per_field_group(
    monkeypatch, fake_llm, which, labels
):
    from cheongyak_extract.pdf_only.field_sets import RESIDENT_BLOCK_SET, TWO_FIELD_SET

    calls, schemas = [], []
    resident_ask = object()

    def make(model, cache, schema):
        schemas.append(schema)
        return ASK if schema == TWO_FIELD_SET.schema else resident_ask

    monkeypatch.setattr(cli, "LlmAsk", make)
    monkeypatch.setattr(PdfFieldEvaluator, "evaluate", lambda *a: calls.append(a) or pdf_result())

    def no_network(*a, **k):
        raise AssertionError("eval-pdf는 청약홈에 요청하지 않는다")

    monkeypatch.setattr(cli, "open_client", no_network)
    assert cli.main(["eval-pdf", "--set", which, "--out", "reports/x.md"]) == 0
    evaluator, set_name, got_labels, out = calls[0]
    paths = (str(evaluator.raw_dir), str(got_labels), evaluator.ask, str(out))
    assert (set_name, *paths) == (
        which,
        "data/raw",
        labels,
        ASK,
        "reports/x.md",
    )
    assert evaluator.resident_ask is resident_ask
    assert schemas == [TWO_FIELD_SET.schema, RESIDENT_BLOCK_SET.schema]


def test_eval_pdf_requires_a_valid_set_and_out():
    for args in (["eval-pdf", "--out", "x.md"], ["eval-pdf", "--set", "tune"]):
        with pytest.raises(SystemExit):
            cli.main(args)
    with pytest.raises(SystemExit):
        cli.main(["eval-pdf", "--set", "all", "--out", "x.md"])


def test_eval_pdf_exits_1_when_a_notice_was_skipped_or_a_label_was_flagged(monkeypatch):
    from cheongyak_extract.pdf_only.labels import LabelCell

    args = ["eval-pdf", "--set", "test", "--out", "x.md"]
    monkeypatch.setattr(
        PdfFieldEvaluator, "evaluate", lambda *a, **k: pdf_result([SkippedNotice("A", "응답 없음")])
    )
    assert cli.main(args) == 1
    flagged = LabelCell("A", "f", "v", "q", 1, None, ("quote가 그 쪽 텍스트에 없음",))
    monkeypatch.setattr(
        PdfFieldEvaluator, "evaluate", lambda *a, **k: pdf_result(problems=[flagged])
    )
    assert cli.main(args) == 1


def test_eval_pdf_exits_1_with_a_message_when_labels_are_broken(monkeypatch, capsys):
    def boom(*a, **k):
        raise ValueError("칸이 149개다")

    monkeypatch.setattr(PdfFieldEvaluator, "evaluate", boom)
    assert cli.main(["eval-pdf", "--set", "tune", "--out", "x.md"]) == 1
    assert "칸이 149개다" in capsys.readouterr().err


def test_check_pdf_labels_makes_no_llm_and_exits_1_on_a_flagged_cell(monkeypatch, fake_llm, capsys):
    from cheongyak_extract.pdf_only.labels import LabelCell

    calls = []
    flagged = LabelCell("A", "f", "v", "q", 1, None, ("quote가 그 쪽 텍스트에 없음",))
    clean = LabelCell("A", "g", None, None, None, "찾아봄", ())

    def fake(raw_dir, tune, test, out):
        calls.append((str(raw_dir), str(tune), str(test), str(out)))
        return [clean, flagged]

    monkeypatch.setattr(cli, "check_pdf_labels", fake)
    assert cli.main(["check-pdf-labels"]) == 1
    assert calls == [
        (
            "data/raw",
            "labels/pdf-only-50.json",
            "labels/pdf-resident-30.json",
            "reports/pdf-labels.md",
        )
    ]
    assert fake_llm == []
    assert "검사에 걸린 칸 1" in capsys.readouterr().out
    monkeypatch.setattr(cli, "check_pdf_labels", lambda *a: [clean])
    assert cli.main(["check-pdf-labels"]) == 0


def judged(rows=(), total=160, bad=(), dropped=()):
    from cheongyak_extract.source_check.judge_file import JudgeResult

    return JudgeResult(list(rows), total, list(bad), list(dropped))


def test_judge_source_command_makes_no_client_and_passes_paths(monkeypatch, capsys):
    calls = []

    def spy(checker, judge, out):
        paths = (checker.raw_dir, checker.labels_path, checker.extract_new_path, judge, out)
        calls.append((len(checker.pbnos), *map(str, paths)))
        row = JudgeRow("p", "f", html="a", pdf="b", quote="q", page=1, llm="a")
        return judged([row, row, replace(row, pdf=None, quote=None, page=None)])

    def no_network(*a, **k):
        raise AssertionError("judge-source는 청약홈·OpenAI에 요청하지 않는다")

    monkeypatch.setattr(SourceChecker, "judge_sources", spy)
    monkeypatch.setattr(cli, "open_client", no_network)
    monkeypatch.setattr(cli, "LlmAsk", no_network)
    monkeypatch.setattr(cli, "_read_test_pbnos", lambda: ["2026000001", "2026000002"])
    assert cli.main(["judge-source"]) == 0
    assert calls == [
        (
            2,
            "data/raw",
            "labels/pdf-values-20.json",
            "reports/extract-new.md",
            "labels/source-judge.json",
            "reports/source-judge.md",
        )
    ]
    assert (
        capsys.readouterr().out.strip()
        == "판정할 칸 3/160, 정규화로 빠진 칸 0, 판정 전 3, 재료가 빠진 칸 1, 근거를 못 찾은 칸 0"
    )


def test_judge_source_prints_the_dropped_cell_count(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_read_test_pbnos", lambda: ["2026000001"])
    dropped = [JudgeRow("2026000443", "공급위치", None, None, None, None, None)] * 3
    monkeypatch.setattr(
        SourceChecker, "judge_sources", lambda *a: judged(total=160, dropped=dropped)
    )
    assert cli.main(["judge-source"]) == 0
    assert "정규화로 빠진 칸 3" in capsys.readouterr().out


def test_judge_source_passes_the_out_path(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "_read_test_pbnos", lambda: ["2026000001"])
    monkeypatch.setattr(
        SourceChecker, "judge_sources", lambda *a: seen.append(str(a[-1])) or judged()
    )
    assert cli.main(["judge-source", "--out", "/tmp/x.md"]) == 0
    assert seen == ["/tmp/x.md"]


@pytest.mark.parametrize(
    "error", [ValueError("jw"), FileNotFoundError("data/raw"), RuntimeError("pdf")]
)
def test_judge_source_exits_1_with_a_message_when_it_cannot_judge(monkeypatch, capsys, error):
    def boom(*a, **k):
        raise error

    monkeypatch.setattr(cli, "_read_test_pbnos", lambda: ["2026000001"])
    monkeypatch.setattr(SourceChecker, "judge_sources", boom)
    assert cli.main(["judge-source"]) == 1
    assert "판정 파일을 만들 수 없다" in capsys.readouterr().err


def test_judge_source_exits_1_when_a_quote_is_not_found(monkeypatch):
    monkeypatch.setattr(cli, "_read_test_pbnos", lambda: ["2026000001"])
    monkeypatch.setattr(
        SourceChecker,
        "judge_sources",
        lambda *a: judged(bad=[JudgeRow("p", "f", None, None, None, None, None)]),
    )
    assert cli.main(["judge-source"]) == 1
