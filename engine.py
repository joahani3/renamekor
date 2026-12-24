"""
Anonymization engine.
Scans all files, builds a consistent mapping, then applies replacements.
"""
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Callable, Dict, List, Tuple

from patterns import (
    RRN_PATTERN, NAME_PATTERN, STANDALONE_NAME_PATTERN,
    ADDRESS_PATTERN, ROAD_ONLY_PATTERN, ADDRESS_DICT_PATTERN,
    COMPANY_PREFIX_PATTERN, COMPANY_CONTEXT_PATTERN,
    COMPANY_QUOTED_PATTERN, COMPANY_BIZ_VERB_PATTERN,
    COMPANY_MYEONGUI_PATTERN, COMPANY_ESEO_PATTERN,
    ROLE_NAME_PATTERN, BARE_NAME_PATTERN,
    PHONE_PATTERN, EMAIL_PATTERN, ACCOUNT_PATTERN, BIZNO_PATTERN, CAR_PATTERN,
    NON_NAME_WORDS, KOREAN_SURNAMES, SURNAMES_2, POSTPOSITIONS,
    COMMON_NOUNS, COLLISION_WORDS, valid_rrn, valid_bizno,
)
from readers import read_file, SUPPORTED_EXTENSIONS
from writers import write_file
from textutil import count_occurrences

# 엔티티 유형별 가명 접두/접미 형식
_ANON_FORMAT = {
    'name':    '사람{}',
    'rrn':     '[주민{}]',
    'company': '업체{}',
    'address': '주소{}',
    'phone':   '[전화{}]',
    'email':   '[메일{}]',
    'account': '[계좌{}]',
    'bizno':   '[사업자{}]',
    'car':     '[차량{}]',
}


class AnonymizationEngine:
    def __init__(self, options: dict):
        self.do_name    = options.get('name', True)
        self.do_rrn     = options.get('rrn', True)
        self.do_address = options.get('address', True)
        self.do_company = options.get('company', True)
        self.do_phone   = options.get('phone', True)
        self.do_email   = options.get('email', True)
        self.do_account = options.get('account', True)
        self.do_bizno   = options.get('bizno', True)
        self.do_car     = options.get('car', True)
        # 라벨 없는 이름 추정(오탐 가능): 같은 파일에서 2회 이상 나온 후보만 채택
        self.do_bare_name = options.get('bare_name', False)

        # 사용자 사전
        self._include = [(w['word'], w['type']) for w in options.get('user_include', [])]
        self._exclude = set(options.get('user_exclude', []))

        self._mapping:  Dict[str, str] = {}
        self._type_map: Dict[str, str] = {}
        self._counters = {t: 0 for t in _ANON_FORMAT}
        self._company_core: Dict[str, str] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Mapping helpers
    # ------------------------------------------------------------------
    def _get_or_create(self, original: str, entity_type: str):
        if original in self._exclude:
            return None
        with self._lock:
            if original in self._mapping:
                return self._mapping[original]
            core = None
            if entity_type == 'company':
                # '주식회사 한빛상사'와 '한빛상사'는 같은 업체로 보고 같은 가명을 쓴다
                core = _COMPANY_PREFIX_STRIP.sub('', original).strip() or original
                anon = self._company_core.get(core)
            else:
                anon = None
            if anon is None:
                count = self._counters[entity_type]
                self._counters[entity_type] += 1
                anon = _ANON_FORMAT[entity_type].format(_alpha_label(count))
                if core is not None:
                    self._company_core[core] = anon
            self._mapping[original] = anon
            self._type_map[original] = entity_type
            return anon

    @property
    def mapping(self) -> Dict[str, str]:
        return dict(self._mapping)

    @property
    def type_map(self) -> Dict[str, str]:
        return dict(self._type_map)

    # ------------------------------------------------------------------
    # Detection
    # ------------------------------------------------------------------
    def _extract_entities(self, text: str):
        # 사용자 사전(항상 치환): 본문에 실제로 있을 때만 등록
        for word, etype in self._include:
            if word and word in text:
                self._get_or_create(word, etype)

        if self.do_company:
            self._extract_companies(text)

        if self.do_name:
            self._extract_names(text)

        if self.do_rrn:
            for m in RRN_PATTERN.finditer(text):
                if valid_rrn(m.group(0)):
                    self._get_or_create(m.group(0), 'rrn')

        if self.do_address:
            self._extract_addresses(text)

        if self.do_phone:
            for m in PHONE_PATTERN.finditer(text):
                self._get_or_create(m.group(0), 'phone')

        if self.do_email:
            for m in EMAIL_PATTERN.finditer(text):
                self._get_or_create(m.group(0), 'email')

        if self.do_account:
            for m in ACCOUNT_PATTERN.finditer(text):
                num = m.group(1)
                # 사업자번호·전화번호 형식과 겹치면 계좌로 보지 않음
                if BIZNO_PATTERN.fullmatch(num) or PHONE_PATTERN.fullmatch(num):
                    continue
                self._get_or_create(num, 'account')

        if self.do_bizno:
            for m in BIZNO_PATTERN.finditer(text):
                if valid_bizno(m.group(1)):
                    self._get_or_create(m.group(1), 'bizno')

        if self.do_car:
            for m in CAR_PATTERN.finditer(text):
                self._get_or_create(m.group(1), 'car')

    def _extract_names(self, text: str):
        # 1) 명시적 라벨: "성명: 김철수", "원고 김철수"
        for m in NAME_PATTERN.finditer(text):
            name = _normalize_name(next((g for g in m.groups() if g), '').strip())
            if name and _is_plausible_name(name):
                self._get_or_create(name, 'name')

        # 2) 호칭: "김철수 님/씨/과장"
        for m in STANDALONE_NAME_PATTERN.finditer(text):
            name = _normalize_name(m.group(1).strip())
            if name and name not in COLLISION_WORDS and _is_plausible_name(name):
                self._get_or_create(name, 'name')

        # 3) 역할어 뒤: "직원 김철수", "피해자 이영희는"
        for m in ROLE_NAME_PATTERN.finditer(text):
            name = m.group(1)
            if _is_plausible_name(name, strict=True):
                self._get_or_create(name, 'name')

        # 4) 라벨 없는 후보 (옵션): 같은 파일에서 2회 이상 등장해야 채택
        if self.do_bare_name:
            counts = Counter(m.group(1) for m in BARE_NAME_PATTERN.finditer(text))
            for name, n in counts.items():
                if n >= 2 and _is_plausible_name(name, strict=True):
                    self._get_or_create(name, 'name')

    def _extract_companies(self, text: str):
        def register(raw: str):
            name = _clean_company_name(raw)
            if name and len(name) >= 2:
                self._get_or_create(name, 'company')

        # (주)ㅇㅇ / 주식회사 ㅇㅇ
        for m in COMPANY_PREFIX_PATTERN.finditer(text):
            register(m.group(0))

        # 업체/개인사업자 레이블 뒤
        for m in COMPANY_CONTEXT_PATTERN.finditer(text):
            register(m.group(1))

        # "'ㅇㅇㅇ'를 설립/운영"
        for m in COMPANY_BIZ_VERB_PATTERN.finditer(text):
            register(m.group(1))

        # 따옴표 단독 — 따옴표만으로는 서비스명·사업명과 구분이 안 되므로 업체명다운 것만
        for m in COMPANY_QUOTED_PATTERN.finditer(text):
            if _looks_like_company(m.group(1)):
                register(m.group(1))

        # "ㅇㅇㅇ 명의로"
        for m in COMPANY_MYEONGUI_PATTERN.finditer(text):
            candidate = _clean_company_name(m.group(1))
            if candidate and len(candidate) >= 2 and not _is_plausible_name(candidate):
                self._get_or_create(candidate, 'company')

        # "ㅇㅇㅇ에서 용역/납품/시공"
        for m in COMPANY_ESEO_PATTERN.finditer(text):
            candidate = _clean_company_name(m.group(1))
            if candidate and len(candidate) >= 2 and not _is_plausible_name(candidate):
                self._get_or_create(candidate, 'company')

    def _extract_addresses(self, text: str):
        found = []
        # 도시명 포함 전체 주소 + 행정구역 사전 기반 (시·도 생략 형태 포함)
        for pat in (ADDRESS_PATTERN, ADDRESS_DICT_PATTERN):
            for m in pat.finditer(text):
                addr = m.group(0).strip()
                if addr and len(addr) >= 5:
                    found.append(addr)

        # 도로명+번길 단독 (도시명 없이)
        for m in ROAD_ONLY_PATTERN.finditer(text):
            addr = m.group(0).strip()
            if addr and len(addr) >= 5:
                found.append(addr)

        # 더 긴 주소에 포함된 짧은 주소는 중복 등록하지 않는다
        found = sorted(set(found), key=len, reverse=True)
        kept = []
        for addr in found:
            if not any(addr in longer for longer in kept):
                kept.append(addr)
        for addr in kept:
            self._get_or_create(addr, 'address')

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------
    def scan_files(self, file_paths: List[str], progress_cb: Callable = None):
        for i, fp in enumerate(file_paths):
            try:
                text = read_file(fp)
                self._extract_entities(text)
            except Exception:
                pass
            if progress_cb:
                progress_cb(i + 1, len(file_paths), Path(fp).name, 'scan')
        return self.mapping

    def process_file(self, src_path: str, out_path: str) -> Tuple[int, List[dict]]:
        try:
            text = read_file(src_path)
        except Exception as e:
            raise RuntimeError(f"읽기 오류: {e}")

        replacements = []
        for original, anonymized in self._mapping.items():
            count = count_occurrences(text, original)
            if count > 0:
                replacements.append({
                    'original': original,
                    'anonymized': anonymized,
                    'type': self._type_map.get(original, '?'),
                    'count': count,
                })

        total = sum(r['count'] for r in replacements)

        try:
            write_file(src_path, out_path, self._mapping)
        except Exception as e:
            raise RuntimeError(f"쓰기 오류: {e}")

        return total, replacements

    def run(self,
            input_folder: str,
            output_folder: str,
            progress_cb: Callable = None,
            file_done_cb: Callable = None) -> dict:
        in_p  = Path(input_folder)
        out_p = Path(output_folder)
        out_p.mkdir(parents=True, exist_ok=True)

        files = []
        for ext in SUPPORTED_EXTENSIONS:
            files.extend(in_p.rglob(f'*{ext}'))
        files = sorted(files)

        if not files:
            return {'files': [], 'mapping': {}, 'type_map': {}, 'total_replacements': 0}

        file_paths = [str(f) for f in files]

        if progress_cb:
            progress_cb(0, len(files), '', 'scan_start')
        self.scan_files(file_paths, progress_cb=lambda i, n, name, _: (
            progress_cb(i, n * 2, f"[스캔] {name}", 'scan') if progress_cb else None
        ))

        results = []
        total_replacements = 0
        for i, fp in enumerate(file_paths):
            rel = Path(fp).relative_to(in_p)
            out_file = str(out_p / rel)

            if progress_cb:
                progress_cb(len(files) + i, len(files) * 2, f"[처리] {rel.name}", 'write')

            try:
                count, replacements = self.process_file(fp, out_file)
                total_replacements += count
                result = {'filename': rel.name, 'path': str(rel), 'status': 'ok',
                          'replacements': replacements, 'count': count}
                if file_done_cb: file_done_cb(result)
                results.append(result)
            except Exception as e:
                result = {'filename': rel.name, 'path': str(rel), 'status': 'error',
                          'error': str(e), 'replacements': [], 'count': 0}
                if file_done_cb: file_done_cb(result)
                results.append(result)

        if progress_cb:
            progress_cb(len(files) * 2, len(files) * 2, '완료', 'done')

        return {
            'files': results,
            'mapping': self.mapping,
            'type_map': self.type_map,
            'total_replacements': total_replacements,
        }


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
import re as _re
_COMPANY_PREFIX_STRIP = _re.compile(
    r'^(?:\(주\)|\(유\)|\(합\)|\(사\)|㈜|㈔|㈲|주식회사|유한회사|합명회사|합자회사|사단법인|재단법인|사회적협동조합|협동조합|농업회사법인|의료법인)\s*')
_TRAILING_PARTICLES = _re.compile(r'(?:으로부터|으로서|으로써|에서|에게|에의|으로|로부터|로서|로써|의|에|로|을|를|이|가|와|과|도|만|은|는)+$')
_UNBALANCED_PAREN   = _re.compile(r'^\([가-힣A-Za-z]{0,2}$')  # "(유" 같은 불완전 괄호


def _clean_company_name(raw: str) -> str:
    """회사명에서 뒤에 붙은 조사·불완전 괄호를 제거하고 검증."""
    if not raw:
        return ''
    name = raw.strip()
    # 뒤에 붙은 조사 제거 (에서, 의, 에게, ...)
    name = _TRAILING_PARTICLES.sub('', name).strip()
    # 불완전 괄호 "(유" "(주" 단독 거부
    if _UNBALANCED_PAREN.match(name):
        return ''
    # 여는 괄호만 있고 닫는 괄호 없는 경우 제거
    if name.count('(') != name.count(')'):
        name = name.replace('(', '').replace(')', '').strip()
    # 숫자·기호뿐인 후보(예: '사업자 220-81-…')는 업체명이 아님
    if not _re.search(r'[가-힣A-Za-z]', name):
        return ''
    # 일반 명사(직원, 견적서, 피고인 ...)만으로 된 후보는 업체명이 아님
    tokens = name.split()
    if not tokens or all(t in COMMON_NOUNS or t in NON_NAME_WORDS for t in tokens):
        return ''
    return name


_COMPANY_SUFFIX = re.compile(
    r'(?:상사|건설|산업|전자|물산|상회|기업|공사|개발|테크|시스템|시스템즈|솔루션|네트웍스|유통|무역|식품|종합|그룹|'
    r'컴퍼니|엔지니어링|통상|실업|공업|제약|약품|병원|의원|약국|학원|농원|축산|수산|정보통신|소프트|랩스|스튜디오|'
    r'Inc\.?|Co\.?|Corp\.?|Ltd\.?|LLC)$', re.IGNORECASE)


def _looks_like_company(raw: str) -> bool:
    s = raw.strip()
    return bool(re.match(r'^(?:\(주\)|\(유\)|\(합\)|㈜|㈲)', s) or _COMPANY_SUFFIX.search(s))


def _normalize_name(name: str) -> str:
    """'김철수는'처럼 조사가 붙어 4글자가 된 경우만 조사를 떼어낸다.
    3글자('이지은', '김다은')의 끝 글자는 이름의 일부일 수 있으므로 건드리지 않는다."""
    if len(name) == 4 and name[:2] not in SURNAMES_2 and name[-1] in POSTPOSITIONS:
        return name[:-1]
    return name


def _is_plausible_name(text: str, strict: bool = False) -> bool:
    """strict=True: 명시적 라벨 없이 추정하는 경로 — 이름 음절·충돌 단어 사전까지 검사."""
    if not text or text in NON_NAME_WORDS or text in COMMON_NOUNS:
        return False
    if not (2 <= len(text) <= 4):
        return False
    # 4글자 이름은 복성(남궁·황보 등)뿐 — '안산지원', '수원지법' 같은 기관명 배제
    if len(text) == 4 and text[:2] not in SURNAMES_2:
        return False
    # 끝 글자가 조사인 경우: 2글자는 '단어+조사'일 가능성이 높아 제외,
    # 3글자 이상은 앞부분이 일반 단어(판사가, 명의의)이면 제외 ('이지은', '김다은'은 통과)
    if text[-1] in POSTPOSITIONS:
        if len(text) == 2:
            return False
        stem = text[:-1]
        if stem in COMMON_NOUNS or stem in NON_NAME_WORDS or stem in COLLISION_WORDS:
            return False
    if text[0] not in KOREAN_SURNAMES and text[:2] not in SURNAMES_2:
        return False
    if strict:
        if text in COLLISION_WORDS or len(text) < 3:
            return False
        from dictdata import GIVEN_SYLLABLES
        given = text[2:] if text[:2] in SURNAMES_2 else text[1:]
        if not all(ch in GIVEN_SYLLABLES for ch in given):
            return False
    return True


def _alpha_label(n: int) -> str:
    result = ''
    n += 1
    while n > 0:
        n, r = divmod(n - 1, 26)
        result = chr(65 + r) + result
    return result
