"""값의 근거가 공고문에 실제로 있는지 본다."""

from cheongyak_extract.utils.text import is_blank, remove_whitespace


def is_grounded(evidence: str | None, text: str) -> bool:
    """근거 문장이 text 안에 있으면 True. 근거가 비어 있으면 False.

    Args:
        evidence: 근거 문장.
        text: 근거를 찾을 글.

    Returns:
        근거가 있으면 True.
    """
    return not is_blank(evidence) and contains_ignoring_whitespace(text, evidence)


def contains_ignoring_whitespace(text: str, part: str) -> bool:
    """part가 text 안에 있으면 True. PDF는 줄이 끊기므로 양쪽 공백을 모두 지우고 비교한다.

    Args:
        text: 찾아볼 글.
        part: 찾을 글.

    Returns:
        공백을 빼고 보았을 때 들어 있으면 True.
    """
    return remove_whitespace(part) in remove_whitespace(text)
