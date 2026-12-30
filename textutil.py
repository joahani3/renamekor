"""치환·집계 공용 유틸: 한글 단어 경계를 고려한 매칭."""
import re
from functools import lru_cache

from patterns import JOSA

_HANGUL_ONLY = re.compile(r'^[가-힣]+$')

# 2글자 단어 뒤에 붙어도 같은 단어로 보는 조사·접미
# [수정] 2글자 이름 뒤에 이 말이 붙으면 같은 이름으로 보고 바꾼다.
_SUFFIX = JOSA + '|님|씨|측|입니|였|이었|처럼|보다|마저|조차'


# 원문 하나를 찾는 정규식. 탐지 건수와 치환이 같은 규칙을 쓰도록 모든 곳이 이것을 사용한다.
@lru_cache(maxsize=4096)
def _matcher(original: str):
    """2글자 순한글은 다른 단어의 일부일 수 있어 경계를 본다
    (예: '이영'은 '이영희'·'경이영향' 안에서는 치환하지 않는다).
    3글자 이상은 뒤에 무엇이 붙어도 치환한다 — 남기는 것(유출)보다 더 바꾸는 편이 안전하다.
    숫자로 시작/끝나는 원문은 더 긴 숫자의 일부를 건드리지 않는다.
    """
    esc = re.escape(original)
    if _HANGUL_ONLY.match(original) and len(original) <= 2:
        return re.compile(rf'(?<![가-힣]){esc}(?=(?:{_SUFFIX})|(?![가-힣]))')
    head = r'(?<!\d)' if original[0].isdigit() else ''
    tail = r'(?!\d)' if original[-1].isdigit() else ''
    return re.compile(head + esc + tail)


def count_occurrences(text: str, original: str) -> int:
    return len(_matcher(original).findall(text))


@lru_cache(maxsize=64)
def _combined(items: tuple):
    """모든 원문을 하나의 정규식으로 합쳐 한 번만 훑는다 (긴 원문 우선).
    이미 치환된 결과(예: '사람A')가 다음 원문에 다시 걸리는 연쇄 치환을 막는다."""
    ordered = sorted(items, key=lambda x: len(x[0]), reverse=True)
    pats = [f'({_matcher(o).pattern})' for o, _ in ordered]
    return re.compile('|'.join(pats)), [a for _, a in ordered]


# 치환하지 않고 위치만 알려준다. PDF 가리기(redact.py)와 당사자란 판정에 사용.
def apply_matches(text: str, mapping: dict):
    """치환될 자리: (시작, 끝, 원문, 가명)."""
    if not mapping:
        return
    rx, anons = _combined(tuple(mapping.items()))
    originals = sorted(mapping, key=len, reverse=True)
    for m in rx.finditer(text):
        yield m.start(), m.end(), originals[m.lastindex - 1], anons[m.lastindex - 1]


# 텍스트·HWPX 치환.
def apply_replacements(text: str, mapping: dict) -> str:
    if not mapping:
        return text
    rx, anons = _combined(tuple(mapping.items()))
    return rx.sub(lambda m: anons[m.lastindex - 1], text)
