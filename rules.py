"""대법원 재판예규 제1709호(판결서 등의 열람 및 복사를 위한 비실명 처리 기준)를 옮긴 규칙.

- 제4조① 법관·검사·소송대리인·변호인, 국가기관·지방자치단체는 실명을 둔다
- 제5조① 비실명 대상은 알파벳 대문자로 겹치지 않게 바꾼다
- 제5조② 당사자란의 주민등록번호·주소는 삭제한다
- 제7조 이유의 주소는 시·군·구 다음부터 바꾼다 (건물 이름은 알파벳+건물 종류, 동·호수는 알파벳+호)
"""
# [이 파일] 비실명 "정책". 예규가 개정되면 패턴이 아니라 이 파일부터 고친다.
import re

# 당사자란이 끝나는 곳
_BODY_START = re.compile(r'^[ \t\u3000]*(?:주[ \t\u3000]*문|청[ \t\u3000]*구[ \t\u3000]*취[ \t\u3000]*지)[ \t\u3000]*$', re.MULTILINE)

# 실명을 유지할 사람: "검 사 ○○○", "판사 ○○○", "○○○(기소)" 형태
_OFFICIAL_LABEL = re.compile(
    r'(?:검[ \t\u3000]*사|판[ \t\u3000]*사|재[ \t\u3000]*판[ \t\u3000]*장|변[ \t\u3000]*호[ \t\u3000]*[인사]|'
    r'소[ \t\u3000]*송[ \t\u3000]*대[ \t\u3000]*리[ \t\u3000]*인|담당[ \t]*변호사|변리사)[ \t\u3000]+([가-힣]{2,4})(?![가-힣])')
_OFFICIAL_SIGN = re.compile(r'^[ \t\u3000]*(?:재판장[ \t\u3000]+)?판[ \t\u3000]*사[ \t\u3000]+([가-힣](?:[ \t\u3000]*[가-힣]){1,3})', re.MULTILINE)
_OFFICIAL_MARK = re.compile(r'([가-힣]{2,4})[ \t]*[(（](?:기소|공판|국선)[)）]')

# [수정] 이 끝말로 끝나는 이름은 국가기관으로 보고 가리지 않는다.
_PUBLIC_BODY = re.compile(r'(?:법원|지원|검찰청|지청|경찰청|경찰서|지구대|파출소|시청|군청|구청|도청|교육청|세무서|우체국|주민센터|공단)$')

# 주소 중 그대로 남기는 앞부분(시·도, 시·군·구)
_REGION = re.compile(
    r'^(?:(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충청[남북]|전라[남북]|경상[남북]|충[남북]|전[남북]|경[남북]|제주)'
    r'(?:특별시|광역시|특별자치시|특별자치도|도)?\s*)?(?:[가-힣]{1,5}[시군구](?=\s|$)\s*)*')
# 주소 끝의 동·호수
_UNIT = re.compile(r'\s*(?:\d{1,4}동\s*)?\d{1,4}호$')
_BUILDING = re.compile(r'(아파트|빌라|다세대\s*주택|빌딩|오피스텔|타워|센터)')

# '최○훈', '정○○'처럼 일부만 가린 이름도 비실명 대상
MASKED_NAME = re.compile(r'(?<![가-힣])[가-힣][○◯〇OＯ●*][가-힣○◯〇OＯ●*]')
CARD_PATTERN = re.compile(r'(?<![\d-])\d{4}-\d{4}-\d{4}-\d{4}(?![\d-])')
CORP_NO_PATTERN = re.compile(r'법인등록번호\s*[:：]?\s*(\d{6}-\d{7})')


# '주 문' / '청구취지' 만 있는 줄을 찾는다. 앞부분이 당사자란이다.
def body_offset(text: str):
    """'주문'(또는 '청구취지')이 시작하는 위치. 없으면 None."""
    m = _BODY_START.search(text)
    return m.start() if m else None


def split_header(text: str):
    """(당사자란, 나머지). '주문'이 없으면 당사자란이 없는 것으로 본다."""
    m = _BODY_START.search(text)
    return (text[:m.start()], text[m.start():]) if m else ('', text)


def officials(text: str) -> set:
    """해당 사건의 법관·검사·변호사 이름. 본문에서 스치듯 언급된 '변호사 ○○○'은 넣지 않는다."""
    header, _ = split_header(text)
    names = set(_OFFICIAL_LABEL.findall(header))
    names |= set(_OFFICIAL_SIGN.findall(text))
    names |= set(_OFFICIAL_MARK.findall(text))
    return {''.join(n.split()) for n in names}


def is_public_body(name: str) -> bool:
    return bool(_PUBLIC_BODY.search(name)) or name.startswith(('법무법인', '특허법인'))


def has_detail(address: str) -> bool:
    """시·군·구 뒤에 가릴 것이 남아 있는가."""
    return bool(address[_REGION.match(address).end():].strip())


# 지역은 남기고 나머지를 "A아파트 B호" 형태로 바꾼다. next_label 은 engine._next_label.
def address_alias(address: str, next_label) -> str:
    """'경기 파주시 가나로 12 우성아파트 5동 201호' → '경기 파주시 A아파트 B호'."""
    prefix = address[:_REGION.match(address).end()]
    rest = address[len(prefix):]
    unit = _UNIT.search(rest)
    if unit:
        rest = rest[:unit.start()]
    parts = []
    if rest.strip():
        building = _BUILDING.search(rest)
        parts.append(next_label() + (building.group(1) if building else ''))
    if unit:
        parts.append(next_label() + '호')
    return prefix + ' '.join(parts)
