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
    ROLE_NAME_PATTERN, BARE_NAME_PATTERN, AGE_NAME_PATTERN, NOT_NAME_BEFORE_AGE,
    PHONE_PATTERN, EMAIL_PATTERN, ACCOUNT_PATTERN, BIZNO_PATTERN, CAR_PATTERN,
    NON_NAME_WORDS, KOREAN_SURNAMES, SURNAMES_2, POSTPOSITIONS,
    COMMON_NOUNS, COLLISION_WORDS, SPACE_LABELS, UNIT_PATTERN, COMPLEX_PATTERN, STAMP_PATTERN,
    BIRTH_PATTERN, IDNO_PATTERN, BARE_IDNO_PATTERN, ABBREVIATION_PATTERN,
    valid_rrn, valid_bizno,
)
import ner
import rules
from textutil import apply_matches
from readers import read_file, SUPPORTED_EXTENSIONS
from writers import write_file
from textutil import count_occurrences

# [역할] 출력 폴더가 원본을 덮어쓸 위험이 있는지 검사한다. GUI·CLI·engine.run 이 모두 이 함수를 쓴다.
# [수정] 금지 조건을 늘리려면 여기 한 곳에 추가한다.
def folder_problem(input_folder: str, output_folder: str) -> str:
    """출력 폴더로 쓸 수 없으면 이유를, 괜찮으면 빈 문자열을 돌려준다."""
    src, out = Path(input_folder).resolve(), Path(output_folder).resolve()
    if out == src:
        return "출력 폴더가 입력 폴더와 같으면 원본이 손상됩니다. 다른 폴더를 선택해주세요."
    if src in out.parents:
        return "출력 폴더를 입력 폴더 안에 둘 수 없습니다. 바깥의 폴더를 선택해주세요."
    return ""


# [전체 흐름]
#   ① _extract_entities(본문)  탐지 → 원문:가명 대응표(_mapping) 작성
#   ② mapping 속성             당사자란 삭제 규칙을 반영한 최종 대응표
#   ③ process_file / writers   대응표로 출력 파일 생성
# GUI는 폴더 전체에 객체 하나(run), 일괄처리기(batch.py)는 문서마다 객체 하나를 만든다.
# 따라서 GUI는 폴더 안 모든 문서가 같은 가명을 쓰고, 일괄처리는 문서마다 A부터 다시 시작한다.
class AnonymizationEngine:
    # options 키: 항목별 켜기/끄기(name, rrn, address …), bare_name, ner,
    #             user_include([{word,type}]), user_exclude([단어])
    # [수정] 새 탐지 항목을 추가하면 여기 do_xxx 를 만들고 _extract_entities 에 탐지 블록을 넣는다.
    #        전체 순서는 docs/수정_가이드.md '새 항목 추가' 참고.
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
        self.do_birth   = options.get('birth', True)
        self.do_idno    = options.get('idno', True)
        # 라벨 없는 이름 추정(오탐 가능): 같은 파일에서 2회 이상 나온 후보만 채택
        self.do_bare_name = options.get('bare_name', False)

        # NER 모델로 이름·업체명 보태기. 켰는데 모델을 못 읽으면 여기서 바로 실패한다
        self.do_ner = options.get('ner', False)
        if self.do_ner:
            ner.load()
        self._scan_errors: Dict[str, str] = {}

        # 사용자 사전
        self._include = [(w['word'], w['type']) for w in options.get('user_include', [])]
        self._exclude = set(options.get('user_exclude', []))

        self._mapping:  Dict[str, str] = {}
        self._type_map: Dict[str, str] = {}
        self._labels_used = 0                       # 알파벳은 유형에 상관없이 겹치지 않게
        self._same: Dict[tuple, str] = {}           # 띄어쓰기만 다른 표기 → 같은 알파벳
        self._officials: set = set()                # 지금 읽는 문서의 법관·검사·변호사
        self._parts = []                            # [(당사자란, 나머지)]
        self._company_core: Dict[str, str] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Mapping helpers
    # ------------------------------------------------------------------
    # 가명 알파벳을 하나씩 소비한다. A, B, … Z, AA, AB …
    def _next_label(self) -> str:
        label = _alpha_label(self._labels_used)
        self._labels_used += 1
        return label

    # [핵심] 모든 탐지 결과는 이 함수를 거쳐 등록된다. 걸러내는 규칙도 여기에 모여 있다.
    #   - 사용자 사전의 제외 단어        → 등록 안 함
    #   - 그 문서의 법관·검사·변호사     → 등록 안 함 (예규 제4조①)
    #   - 국가기관·지자체·법무법인       → 등록 안 함
    # 돌려주는 값: 가명 문자열. 걸러졌으면 None.
    def _get_or_create(self, original: str, entity_type: str):
        if original in self._exclude:
            return None
        if entity_type == 'name' and ''.join(original.split()) in self._officials:
            return None
        if entity_type == 'company' and rules.is_public_body(original):
            return None
        with self._lock:
            if original in self._mapping:
                return self._mapping[original]
            prefix, core = '', ''.join(original.split())
            if entity_type == 'company':
                # '주식회사 한빛상사' → '주식회사 A', '한빛상사' → 'A'
                found = _COMPANY_PREFIX_STRIP.match(original)
                if found and original[found.end():].strip():
                    prefix, core = found.group(0), ''.join(original[found.end():].split())
            # (유형, 띄어쓰기·법인표시를 뗀 글자)가 같으면 같은 대상으로 보고 같은 가명을 쓴다.
            # 주소만은 '시·군·구 + 알파벳' 모양이라 rules.address_alias 가 가명을 만든다.
            key = (entity_type, core)
            label = self._same.get(key)
            if label is None:
                if entity_type == 'address':
                    label = rules.address_alias(original, self._next_label)
                else:
                    label = self._next_label()
                self._same[key] = label
            self._mapping[original] = prefix + label
            self._type_map[original] = entity_type
            return prefix + label

    # [주의] 당사자란에만 나오고 본문에는 없는 주소·주민번호는 가명 대신 빈 글자(삭제)가 된다.
    #        당사자란/본문 구분은 rules.split_header ('주문' 또는 '청구취지' 줄 기준).
    @property
    def mapping(self) -> Dict[str, str]:
        """원문 → 바꿀 글자. 당사자란에만 나오는 주소·주민등록번호는 빈 글자(삭제)."""
        result = dict(self._mapping)
        header, body = set(), set()
        for top, rest in self._parts:
            header.update(original for _, _, original, _ in apply_matches(top, result))
            body.update(original for _, _, original, _ in apply_matches(rest, result))
        for original in header - body:
            if self._type_map[original] in ('address', 'rrn'):
                result[original] = ''
        return result

    @property
    def header_delete(self) -> set:
        """당사자란에서는 알파벳으로 바꾸지 않고 삭제할 원문 (제5조②)."""
        return {o for o, t in self._type_map.items() if t in ('address', 'rrn')}

    @property
    def type_map(self) -> Dict[str, str]:
        return dict(self._type_map)

    # ------------------------------------------------------------------
    # Detection
    # ------------------------------------------------------------------
    def analyze(self, text: str):
        """문서 한 건의 본문에서 가릴 대상을 찾는다."""
        self._extract_entities(text)

    # [탐지 순서 — 순서가 결과에 영향을 준다. 바꿀 때는 테스트를 꼭 돌릴 것]
    #   가린이름 → 카드/법인번호 → 사용자사전 → 업체 → 이름 → AI → 줄임말 →
    #   생년월일 → 여권/면허 → 주민번호 → 주소 → 출력자ID → 전화 → 이메일 → 계좌 → 사업자 → 차량
    # 먼저 등록된 것이 앞 알파벳(A, B …)을 가져간다.
    def _extract_entities(self, text: str):
        self._officials = rules.officials(text)
        self._parts.append(rules.split_header(text))

        if self.do_name:
            for m in rules.MASKED_NAME.finditer(text):
                if m.group(0)[0] in KOREAN_SURNAMES:
                    self._get_or_create(m.group(0), 'name')

        if self.do_account:
            for pattern, group in ((rules.CARD_PATTERN, 0), (rules.CORP_NO_PATTERN, 1)):
                for m in pattern.finditer(text):
                    self._get_or_create(m.group(group), 'account')

        # 사용자 사전(항상 치환): 본문에 실제로 있을 때만 등록
        for word, etype in self._include:
            if word and word in text:
                self._get_or_create(word, etype)

        if self.do_company:
            self._extract_companies(text)

        if self.do_name:
            self._extract_names(text)

        if self.do_ner and (self.do_name or self.do_company):
            self._extract_with_model(text)

        # 줄임말은 원래 이름이 모두 등록된 뒤에 찾는다
        if self.do_company:
            self._add_company_abbreviations(text)
        if self.do_name:
            self._add_name_short_forms(text)

        if self.do_birth:
            for m in BIRTH_PATTERN.finditer(text):
                self._get_or_create((m.group(1) or m.group(2)).strip(), 'birth')

        if self.do_idno:
            for pat in (IDNO_PATTERN, BARE_IDNO_PATTERN):
                for m in pat.finditer(text):
                    self._get_or_create(m.group(1), 'idno')

        if self.do_rrn:
            for m in RRN_PATTERN.finditer(text):
                if valid_rrn(m.group(0)):
                    self._get_or_create(m.group(0), 'rrn')

        if self.do_address:
            self._extract_addresses(text)
            for pat in (UNIT_PATTERN, COMPLEX_PATTERN):
                for m in pat.finditer(text):
                    self._get_or_create(m.group(0), 'address')

        # 출력자 ID는 항목 선택과 상관없이 항상 가린다
        for m in STAMP_PATTERN.finditer(text):
            self._get_or_create(m.group(0), 'stamp')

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

    # 이름 탐지 4가지 방법. 오탐이 나면 어느 번호에서 잡혔는지부터 확인한다.
    # [수정] 라벨·호칭·역할어 목록은 patterns.py / dictdata.py 에 있다.
    def _extract_names(self, text: str):
        # 1) 명시적 라벨: "성명: 김철수", "원고 김철수", "피 고 인  홍 길 동"
        for m in NAME_PATTERN.finditer(text):
            label, spaced = m.group('label'), m.group('spaced')
            start = m.start()
            spaced_label = any(c.isspace() for c in label)
            line_start = not text[text.rfind('\n', 0, start) + 1:start].strip()
            # '지원 고객'처럼 두 낱말에 걸친 것은 띄어 쓴 라벨이 아니다
            if spaced_label and start and '가' <= text[start - 1] <= '힣':
                continue
            # 성명·담당자 같은 일반 라벨은 콜론이 있거나 띄어 쓴 서식일 때만
            if ''.join(label.split()) not in SPACE_LABELS and not (m.group('colon') or spaced_label):
                continue
            if spaced:
                # 띄어 쓴 이름은 서식 머리말에서만 인정 (본문의 '이 법' 오탐 방지)
                if spaced_label or line_start:
                    self._add_spaced_name(spaced)
                continue
            name = _normalize_name(m.group('plain'))
            if _is_plausible_name(name):
                self._get_or_create(name, 'name')

        # 1-1) 이름(나이): "최O영(52세)", "김철수(52)"
        for m in AGE_NAME_PATTERN.finditer(text):
            name = m.group('name')
            if _is_age_name(name, bare_number=bool(m.group('number'))):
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

    # AI 모델(ner.py) 결과 중 사람(PS)과 업체다운 기관(OG)만 받아들인다.
    # 모델은 정규식을 대신하지 않고 보태기만 한다.
    def _extract_with_model(self, text: str):
        # 긴 것부터 등록해야 '홍길' 같은 조각을 가려낼 수 있다
        for kind, raw in sorted(ner.find_entities(text), key=lambda x: -len(''.join(x[1].split()))):
            if kind == 'PS' and self.do_name:
                name = _normalize_name(''.join(raw.split()))
                if not _HANGUL_NAME.match(name) or name in COLLISION_WORDS:
                    continue
                if self._is_fragment(name, text):
                    continue
                if name == ''.join(raw.split()):
                    self._add_spaced_name(raw)          # 줄바꿈으로 나뉜 표기도 함께 등록
                elif _is_plausible_name(name):
                    self._get_or_create(name, 'name')
            elif kind == 'OG' and self.do_company and _looks_like_company(raw):
                name = _clean_company_name(raw)
                if len(name) >= 2:
                    self._get_or_create(name, 'company')

    def _is_fragment(self, name: str, text: str) -> bool:
        """이미 아는 더 긴 이름의 일부로만 나타나는가."""
        longer = {''.join(o.split()) for o, t in self._type_map.items() if t == 'name'}
        longer = [o for o in longer if name in o and len(o) > len(name)]
        if not longer:
            return False
        rest = ''.join(text.split())
        for other in longer:
            rest = rest.replace(other, '\0')
        return name not in rest

    def _add_spaced_name(self, spaced: str):
        """'홍 길 동'과 본문의 '홍길동'에 같은 가명을 쓴다."""
        name = ''.join(spaced.split())
        if not _is_plausible_name(name):
            return
        anon = self._get_or_create(name, 'name')
        if anon and spaced not in self._exclude:
            with self._lock:
                self._mapping[spaced] = anon
                self._type_map[spaced] = 'name'

    # 업체명 탐지. 정규식 6종(patterns.py의 COMPANY_*)을 차례로 적용하고,
    # _clean_company_name 으로 조사·일반명사를 걸러낸다.
    def _extract_companies(self, text: str):
        def register(raw: str):
            name = _clean_company_name(raw)
            if name and len(name) >= 2:
                self._get_or_create(name, 'company')
                # '주식회사 다온테크'를 뒤에서 '다온테크'로만 쓰는 경우
                core = _COMPANY_PREFIX_STRIP.sub('', name).strip()
                if core != name and len(core) >= 3 and _clean_company_name(core) == core:
                    self._get_or_create(core, 'company')

        # 판결문·한글 문서는 둥근 따옴표를 쓴다. 곧은 따옴표로 맞춘 뒤 찾는다
        text = text.translate(_QUOTES)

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

    # word 를 known 과 같은 대상(같은 알파벳)으로 등록한다.
    # '주식회사 A'의 줄임말에는 법인 표시를 뗀 'A'만 붙인다.
    def _share_label(self, word: str, known: str):
        """word를 known과 같은 대상으로 등록한다."""
        if word in self._exclude or word in self._officials:
            return
        anon = self._mapping[known]
        found = _COMPANY_PREFIX_STRIP.match(anon)
        with self._lock:
            self._mapping[word] = anon[found.end():] if found else anon
            self._type_map[word] = self._type_map[known]

    def _add_company_abbreviations(self, text: str):
        """'(이하 '가온누리'라 한다)'처럼 정해 둔 줄임말에 원래 업체와 같은 가명을 쓴다."""
        for m in ABBREVIATION_PATTERN.finditer(text):
            short = m.group(1).strip()
            if '회사' in short or short in COMMON_NOUNS or short in NON_NAME_WORDS:
                continue
            # 괄호 바로 앞에 적힌 업체만 (뒤에 붙은 '(대표 …)' 정도는 허용)
            before = re.sub(r'[(（][^()（）]*[)）]\s*$', '', text[max(0, m.start() - 60):m.start()]).rstrip(' \'"’”」』')
            companies = [o for o, t in self._type_map.items() if t == 'company' and before.endswith(o)]
            if companies:
                self._share_label(short, max(companies, key=len))

    def _add_name_short_forms(self, text: str):
        """확정된 이름을 '길동 씨', '홍씨'로 부르는 경우."""
        names = [o for o, t in self._type_map.items()
                 if t == 'name' and len(o) == 3 and _HANGUL_NAME.match(o) and o[:2] not in SURNAMES_2]
        surnames = Counter(n[0] for n in names)
        for full in names:
            given, family = full[1:], full[0] + '씨'
            if re.search(rf'(?<![가-힣]){given}[ \t]?씨', text) and given not in COLLISION_WORDS:
                self._share_label(given, full)
            # 같은 성이 둘 이상이면 누구인지 알 수 없어 따로 둔다
            if surnames[full[0]] == 1 and re.search(rf'(?<![가-힣]){family}', text):
                self._share_label(family, full)

    # 주소 후보를 모은 뒤, 긴 주소에 포함된 짧은 것은 버린다.
    # 시·군·구까지만 적힌 주소는 가리지 않는다(예규 제7조, rules.has_detail).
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
            if rules.has_detail(addr):          # 시·군·구까지만 적힌 것은 둔다
                self._get_or_create(addr, 'address')

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------
    # 1차 통과: 모든 파일을 먼저 읽어 대응표를 완성한다.
    # 탐지 중 오류가 난 파일은 _scan_errors 에 적고, process_file 에서 실패 처리한다(유출 방지).
    def scan_files(self, file_paths: List[str], progress_cb: Callable = None,
                   should_stop: Callable = None):
        for i, fp in enumerate(file_paths):
            if should_stop and should_stop():
                break
            try:
                text = read_file(fp)
            except Exception:
                text = None        # 읽기 실패는 process_file이 파일별 오류로 알린다
            if text is not None:
                try:
                    self._extract_entities(text)
                except Exception as e:
                    # 탐지가 실패한 파일을 '탐지 없음'으로 내보내면 안 된다
                    self._scan_errors[fp] = str(e)
            if progress_cb:
                progress_cb(i + 1, len(file_paths), Path(fp).name, 'scan')
        return self.mapping

    # 2차 통과: 파일 하나를 출력한다. 돌려주는 값 (치환 건수, [원문·가명·유형·건수]).
    # 글자가 없는 문서는 성공으로 치지 않고 오류를 낸다.
    def process_file(self, src_path: str, out_path: str) -> Tuple[int, List[dict]]:
        if src_path in self._scan_errors:
            raise RuntimeError(f"탐지 오류: {self._scan_errors[src_path]}")
        try:
            text = read_file(src_path)
        except Exception as e:
            raise RuntimeError(f"읽기 오류: {e}")
        if not text.strip():
            raise RuntimeError("글자를 추출할 수 없습니다 (스캔 이미지일 수 있음)")

        replacements = []
        mapping = self.mapping
        for original, anonymized in mapping.items():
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
            write_file(src_path, out_path, mapping, self.header_delete)
        except Exception as e:
            raise RuntimeError(f"쓰기 오류: {e}")

        return total, replacements

    # GUI가 부르는 진입점. 스캔 → 처리 두 단계.
    # 중지: should_stop()이 True면 파일 경계에서 멈춘다. 처리하지 못한 파일은 '실패'로 남긴다.
    # [주의] 스캔 중에 멈추면 대응표가 불완전하므로 한 파일도 출력하지 않는다.
    def run(self,
            input_folder: str,
            output_folder: str,
            progress_cb: Callable = None,
            file_done_cb: Callable = None,
            should_stop: Callable = None) -> dict:
        in_p  = Path(input_folder)
        out_p = Path(output_folder)
        problem = folder_problem(input_folder, output_folder)
        if problem:
            raise ValueError(problem)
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
        ), should_stop=should_stop)
        # 스캔 중에 한 번이라도 중지되면 끝까지 중지 상태로 본다
        stopped = bool(should_stop and should_stop())

        results = []
        total_replacements = 0
        for i, fp in enumerate(file_paths):
            rel = Path(fp).relative_to(in_p)
            out_file = str(out_p / rel)

            stopped = stopped or bool(should_stop and should_stop())
            if stopped:
                result = {'filename': rel.name, 'path': str(rel), 'status': 'error',
                          'error': '중지하여 처리하지 않았습니다', 'replacements': [], 'count': 0}
                if file_done_cb: file_done_cb(result)
                results.append(result)
                continue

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
            'stopped': stopped,
        }


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
# 아래는 클래스 밖 보조 함수·상수. _QUOTES: 둥근 따옴표(‘’“”)를 곧은 따옴표로 바꾼다.
_QUOTES = str.maketrans('\u2018\u2019\u201c\u201d', '\'\'""')
_HANGUL_NAME = re.compile(r'^[가-힣]{2,4}$')
import re as _re
# [수정] 법인 표시(주식회사·(주) 등)를 늘릴 때는 patterns.COMPANY_PREFIX_PATTERN 도 함께 고친다.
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


# [수정] "업체명답다"고 보는 끝말. 따옴표 안 글자나 AI 결과가 업체로 안 잡히면 여기에 추가한다.
_COMPANY_SUFFIX = re.compile(
    r'(?:상사|건설|산업|전자|물산|상회|기업|공사|개발|테크|시스템|시스템즈|솔루션|네트웍스|유통|무역|식품|종합|그룹|'
    r'컴퍼니|엔지니어링|통상|실업|공업|제약|약품|병원|의원|약국|학원|농원|축산|수산|정보통신|소프트|랩스|스튜디오|'
    r'Inc\.?|Co\.?|Corp\.?|Ltd\.?|LLC)$', re.IGNORECASE)


def _looks_like_company(raw: str) -> bool:
    s = raw.strip()
    return bool(re.match(r'^(?:\(주\)|\(유\)|\(합\)|㈜|㈲)', s) or _COMPANY_SUFFIX.search(s))


# 이름 뒤에 붙은 조사 떼기.
def _normalize_name(name: str) -> str:
    """'김철수는'처럼 조사가 붙어 4글자가 된 경우만 조사를 떼어낸다.
    3글자('이지은', '김다은')의 끝 글자는 이름의 일부일 수 있으므로 건드리지 않는다."""
    if len(name) == 4 and name[:2] not in SURNAMES_2 and name[-1] in POSTPOSITIONS:
        return name[:-1]
    return name


# [오탐 조정의 핵심] 후보가 사람 이름다운지 판정한다.
#   이름이 잘못 가려진다 → dictdata.py 의 COMMON_NOUNS / COLLISION_WORDS 에 단어 추가
#   이름을 놓친다(라벨 없는 경우) → dictdata.py 의 GIVEN_SYLLABLES 에 음절 추가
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


# 0→A, 25→Z, 26→AA (엑셀 열 이름 방식).
def _is_age_name(name: str, bare_number: bool) -> bool:
    """괄호 나이 앞의 말이 사람 이름인지. 숫자만 있으면(세·살 없음) 더 엄격하게 본다."""
    if name in NOT_NAME_BEFORE_AGE or name in COLLISION_WORDS:
        return False
    if not _HANGUL_NAME.match(name):                    # 가린 이름: 성 + 가림 기호
        return name[0] in KOREAN_SURNAMES and not name[1:].isdigit()
    return _is_plausible_name(name, strict=bare_number)


def _alpha_label(n: int) -> str:
    result = ''
    n += 1
    while n > 0:
        n, r = divmod(n - 1, 26)
        result = chr(65 + r) + result
    return result
