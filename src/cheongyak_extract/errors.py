"""이 패키지가 던지는 예외 전부."""


class Skipped(Exception):
    """이 공고는 PDF를 못 받아 건너뛴다. 메시지가 리포트에 적힐 이유다."""


class BadPdf(Skipped):
    """받은 PDF가 열리지 않는다. 수집 대상이 아닌 공고와 달리 오류로 센다(#151 설계 §오류)."""


class FetchStopped(Exception):
    """수집을 더 이어 갈 수 없어 멈춘다. 메시지가 멈춘 이유다."""


class UnusableNotice(Exception):
    """받아 둔 공고를 추출할 수 없어 그 공고만 건너뛴다. 메시지가 리포트에 적힌다."""


class ContextExceeded(Exception):
    """프롬프트가 모델 컨텍스트 한도를 넘었다. 그 공고만 건너뛴다."""


class BadResponse(Exception):
    """응답이 끝나지 않았거나 비어 있다(거부 등). 캐시하지 않고 그 공고만 건너뛴다."""


class LabelFileError(ValueError):
    """사람이나 구현 루프가 적은 정답 파일의 구조가 틀렸다."""


class JudgeFileError(ValueError):
    """jw가 채우는 판정 파일의 형식이나 값이 틀렸거나, 이번에 읽은 값과 맞지 않는다."""


class ReportFormatError(ValueError):
    """커밋된 리포트에서 숫자를 읽을 수 없다. 리포트 형식이 바뀌었는지 본다."""
