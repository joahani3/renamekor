"""
Anonymization engine.
Scans all files, builds a consistent mapping, then applies replacements.
"""
import re
import threading
from pathlib import Path
from typing import Callable, Dict, List, Tuple

from patterns import (
    RRN_PATTERN, NAME_PATTERN, STANDALONE_NAME_PATTERN,
    ADDRESS_PATTERN, ROAD_ONLY_PATTERN,
    COMPANY_PREFIX_PATTERN, COMPANY_CONTEXT_PATTERN,
    COMPANY_QUOTED_PATTERN, COMPANY_BIZ_VERB_PATTERN,
    COMPANY_MYEONGUI_PATTERN, COMPANY_ESEO_PATTERN,
    NON_NAME_WORDS, KOREAN_SURNAMES, POSTPOSITIONS,
)
from readers import read_file, SUPPORTED_EXTENSIONS
from writers import write_file


class AnonymizationEngine:
    def __init__(self, options: dict):
        self.do_name    = options.get('name', True)
        self.do_rrn     = options.get('rrn', True)
        self.do_address = options.get('address', True)
        self.do_company = options.get('company', True)

        self._mapping:  Dict[str, str] = {}
        self._type_map: Dict[str, str] = {}
        self._counters = {'name': 0, 'rrn': 0, 'address': 0, 'company': 0}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Mapping helpers
    # ------------------------------------------------------------------
    def _get_or_create(self, original: str, entity_type: str) -> str:
        with self._lock:
            if original in self._mapping:
                return self._mapping[original]
            count = self._counters[entity_type]
            self._counters[entity_type] += 1

            label = _alpha_label(count)
            if entity_type == 'name':
                anon = f"사람{label}"
            elif entity_type == 'rrn':
                anon = f"[주민{label}]"
            elif entity_type == 'company':
                anon = f"업체{label}"
            else:  # address
                anon = f"주소{label}"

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
        if self.do_company:
            self._extract_companies(text)

        if self.do_name:
            for m in NAME_PATTERN.finditer(text):
                name = next((g for g in m.groups() if g), '').strip()
                if name and _is_plausible_name(name):
                    self._get_or_create(name, 'name')

            for m in STANDALONE_NAME_PATTERN.finditer(text):
                name = m.group(1).strip()
                if name and _is_plausible_name(name):
                    self._get_or_create(name, 'name')

        if self.do_rrn:
            for m in RRN_PATTERN.finditer(text):
                self._get_or_create(m.group(0), 'rrn')

        if self.do_address:
            self._extract_addresses(text)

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

        # 따옴표 단독
        for m in COMPANY_QUOTED_PATTERN.finditer(text):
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
        # 도시명 포함 전체 주소
        for m in ADDRESS_PATTERN.finditer(text):
            addr = m.group(0).strip()
            if addr and len(addr) >= 5:
                self._get_or_create(addr, 'address')

        # 도로명+번길 단독 (도시명 없이)
        for m in ROAD_ONLY_PATTERN.finditer(text):
            addr = m.group(0).strip()
            if addr and len(addr) >= 5:
                # 이미 더 긴 주소로 포함된 경우 중복 등록 방지
                already = any(addr in existing for existing in self._mapping)
                if not already:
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
            count = text.count(original)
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
_TRAILING_PARTICLES = _re.compile(r'(?:에서|에게|에의|으로|로서|로부터|의|에|로|을|를|이|가|와|과|도|만|은|는)+$')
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
    return name


def _is_plausible_name(text: str) -> bool:
    if not text or text in NON_NAME_WORDS:
        return False
    if not (2 <= len(text) <= 4):
        return False
    if text[-1] in POSTPOSITIONS:
        return False
    if text[0] not in KOREAN_SURNAMES:
        return False
    return True


def _alpha_label(n: int) -> str:
    result = ''
    n += 1
    while n > 0:
        n, r = divmod(n - 1, 26)
        result = chr(65 + r) + result
    return result
