"""치환·집계 공용 유틸: 한글 단어 경계를 고려한 매칭."""
import re
from functools import lru_cache

from patterns import JOSA

_HANGUL_ONLY = re.compile(r'^[가-힣]+$')


@lru_cache(maxsize=4096)
def _matcher(original: str):
    """짧은 순한글(이름 등)은 앞뒤 한글 글자와 붙어 있으면 매칭하지 않는다.
    예) '이영'은 '이영희'·'경이영향' 안에서는 치환하지 않고, '이영이/이영은' 같은 조사 결합은 허용.
    """
    if _HANGUL_ONLY.match(original) and len(original) <= 4:
        return re.compile(rf'(?<![가-힣]){re.escape(original)}(?=(?:{JOSA})?(?![가-힣]))')
    return re.compile(re.escape(original))


def count_occurrences(text: str, original: str) -> int:
    return len(_matcher(original).findall(text))


@lru_cache(maxsize=64)
def _combined(items: tuple):
    """모든 원문을 하나의 정규식으로 합쳐 한 번만 훑는다 (긴 원문 우선).
    이미 치환된 결과(예: '사람A')가 다음 원문에 다시 걸리는 연쇄 치환을 막는다."""
    ordered = sorted(items, key=lambda x: len(x[0]), reverse=True)
    pats = [f'({_matcher(o).pattern})' for o, _ in ordered]
    return re.compile('|'.join(pats)), [a for _, a in ordered]


def apply_matches(text: str, mapping: dict):
    """치환될 자리: (시작, 끝, 원문, 가명)."""
    if not mapping:
        return
    rx, anons = _combined(tuple(mapping.items()))
    originals = sorted(mapping, key=len, reverse=True)
    for m in rx.finditer(text):
        yield m.start(), m.end(), originals[m.lastindex - 1], anons[m.lastindex - 1]


def apply_replacements(text: str, mapping: dict) -> str:
    if not mapping:
        return text
    rx, anons = _combined(tuple(mapping.items()))
    return rx.sub(lambda m: anons[m.lastindex - 1], text)
