"""File writers: apply anonymization replacements to output files.

원칙: 익명화되지 않은 내용은 출력 폴더에 절대 쓰지 않는다.
PDF는 그림으로 바꿔 가리고(redact.py), HWP는 문서를 고칠 수 없어 익명화한 텍스트만 만든다.
"""
import base64
import re
import zipfile
from pathlib import Path

from readers import read_file, read_hwpx, hwpx_body_names
from rules import body_offset, split_header
from textutil import apply_replacements, count_occurrences

# 원본 형식으로 못 만들 때 쓰는 대체 파일의 꼬리말
TEXT_SUFFIX = '.anonymized.txt'

# HWPX 미리보기 이미지를 대신할 1x1 흰색 PNG (원본 첫 쪽이 그림으로 남는 것을 막는다)
_BLANK_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4//8/AAX+Av4N70a4AAAAAElFTkSuQmCC')


def text_output_path(out_path) -> Path:
    """'a.pdf' → 'a.pdf.anonymized.txt' (확장자만 다른 파일끼리 덮어쓰지 않도록 원래 이름을 남긴다)."""
    p = Path(out_path)
    return p.with_name(p.name + TEXT_SUFFIX)


# 익명화한 텍스트 파일 만들기. 당사자란(header)은 header_delete 항목을 지우고 본문은 가명으로 바꾼다.
def _header_mapping(mapping: dict, header_delete) -> dict:
    """당사자란에 쓰는 대응표: 삭제 대상은 빈 글자."""
    return {o: '' if o in header_delete else a for o, a in mapping.items()}


def _xml_body_offset(xml: str):
    """XML에서 '주문'·'청구취지' 줄이 시작하는 위치. 없으면 None. 줄을 끊는 기준은 readers._hwpx_text 와 같다."""
    line, start = [], None
    for m in re.finditer(r'<[^>]*>|[^<]+', xml):
        token = m.group(0)
        if not token.startswith('<'):
            start = m.start() if start is None else start
            line.append(token)
            continue
        closing = token.startswith('</') or token.endswith('/>')
        name = re.match(r'</?(?:[\w.-]+:)?([\w.-]*)', token).group(1)
        if closing and name in ('p', 'lineBreak'):
            if body_offset(''.join(line)) is not None:
                return start
            line, start = [], None
        elif closing and name in ('tc', 'tab'):
            line.append('\t')
    return start if body_offset(''.join(line)) is not None else None


def _header_ends(z) -> dict:
    """{본문 XML 이름: 당사자란이 끝나는 위치}. 문서에 '주문'이 없으면 당사자란도 없다."""
    ends = {}
    for name in hwpx_body_names(z):
        try:
            xml = z.read(name).decode('utf-8')
        except UnicodeDecodeError:
            continue
        offset = _xml_body_offset(xml)
        if offset is not None:
            ends[name] = offset
            return ends
        ends[name] = len(xml)
    return {}


def _write_text(src_path: str, out_path: str, mapping: dict, header_delete=frozenset()) -> Path:
    text = read_file(src_path)
    if not text.strip():
        raise RuntimeError("글자를 추출할 수 없습니다 (스캔 이미지일 수 있음)")
    target = text_output_path(out_path)
    header, body = split_header(text)
    target.write_text(apply_replacements(header, _header_mapping(mapping, header_delete)) + apply_replacements(body, mapping), encoding='utf-8')
    return target


# ZIP 안의 XML 글자를 직접 치환한다. 서식은 유지된다.
# 미리보기(Preview/)는 원본 내용이 그대로 남아 있어 빈 것으로 바꾼다.
def _rewrite_hwpx(src_path: str, out_path: str, mapping: dict, header_delete=frozenset()):
    in_header = _header_mapping(mapping, header_delete)
    with zipfile.ZipFile(src_path, 'r') as zin:
        header_ends = _header_ends(zin)
        with zipfile.ZipFile(out_path, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                name = item.filename.lower()

                if name.startswith('preview/'):
                    data = _BLANK_PNG if name.endswith('.png') else b''
                elif name.endswith(('.xml', '.hpf')):   # .hpf: 제목·작성자 등 문서 정보
                    try:
                        xml = data.decode('utf-8')
                        end = header_ends.get(item.filename, 0)
                        data = (apply_replacements(xml[:end], in_header)
                                + apply_replacements(xml[end:], mapping)).encode('utf-8')
                    except UnicodeDecodeError:
                        pass  # binary xml, leave as-is

                zout.writestr(item, data)


# 당사자란(주문 이전)의 header_delete 항목은 지우고, 본문은 가명으로 바꾼다 (예규 제5조②).
def write_hwpx(src_path: str, out_path: str, mapping: dict, header_delete=frozenset()) -> Path:
    """HWPX를 고쳐 쓰고 다시 읽어 확인한다. 원문이 남으면 HWPX를 버리고 텍스트로만 저장."""
    _rewrite_hwpx(src_path, out_path, mapping, header_delete)
    remaining = read_hwpx(out_path)
    if any(count_occurrences(remaining, original) for original in mapping):
        Path(out_path).unlink()
        return _write_text(src_path, out_path, mapping, header_delete)
    text_output_path(out_path).unlink(missing_ok=True)   # 이전에 만든 텍스트 대체본 정리
    return Path(out_path)


# [진입점] 확장자에 따라 분기. PDF→redact.py, HWPX→XML 치환, HWP→텍스트.
def write_file(src_path: str, out_path: str, mapping: dict, header_delete=frozenset()) -> Path:
    """익명화한 결과를 쓰고, 실제로 만든 파일의 경로를 돌려준다."""
    if Path(src_path).resolve() == Path(out_path).resolve():
        raise ValueError("출력 경로가 원본과 같습니다. 원본은 덮어쓰지 않습니다.")
    ext = Path(src_path).suffix.lower()
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)

    if ext == '.hwpx':
        return write_hwpx(src_path, out_path, mapping, header_delete)
    if ext == '.pdf':
        from redact import redact_pdf
        result = redact_pdf(src_path, out_path, mapping, header_delete)
        text_output_path(out_path).unlink(missing_ok=True)   # 이전 버전이 만든 텍스트본 정리
        return result
    if ext == '.hwp':
        return _write_text(src_path, out_path, mapping, header_delete)
    raise ValueError(f"지원하지 않는 형식: {ext}")
