"""File writers: apply anonymization replacements to output files.

원칙: 익명화되지 않은 내용은 출력 폴더에 절대 쓰지 않는다.
PDF는 그림으로 바꿔 가리고(redact.py), HWP는 문서를 고칠 수 없어 익명화한 텍스트만 만든다.
"""
import base64
import zipfile
from pathlib import Path

from readers import read_file, read_hwpx
from rules import split_header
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
def _write_text(src_path: str, out_path: str, mapping: dict, header_delete=frozenset()) -> Path:
    text = read_file(src_path)
    if not text.strip():
        raise RuntimeError("글자를 추출할 수 없습니다 (스캔 이미지일 수 있음)")
    target = text_output_path(out_path)
    header, body = split_header(text)
    in_header = {o: '' if o in header_delete else a for o, a in mapping.items()}   # 당사자란은 삭제
    target.write_text(apply_replacements(header, in_header) + apply_replacements(body, mapping), encoding='utf-8')
    return target


# ZIP 안의 XML 글자를 직접 치환한다. 서식은 유지된다.
# 미리보기(Preview/)는 원본 내용이 그대로 남아 있어 빈 것으로 바꾼다.
def _rewrite_hwpx(src_path: str, out_path: str, mapping: dict):
    with zipfile.ZipFile(src_path, 'r') as zin:
        with zipfile.ZipFile(out_path, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                name = item.filename.lower()

                if name.startswith('preview/'):
                    data = _BLANK_PNG if name.endswith('.png') else b''
                elif name.endswith(('.xml', '.hpf')):   # .hpf: 제목·작성자 등 문서 정보
                    try:
                        data = apply_replacements(data.decode('utf-8'), mapping).encode('utf-8')
                    except UnicodeDecodeError:
                        pass  # binary xml, leave as-is

                zout.writestr(item, data)


# [주의] 이 경로는 header_delete 를 받지 않아 당사자란 삭제 규칙이 위치별로 적용되지 않는다
#        (docs/요구사항_분석서.md '알려진 문제').
def write_hwpx(src_path: str, out_path: str, mapping: dict) -> Path:
    """HWPX를 고쳐 쓰고 다시 읽어 확인한다. 원문이 남으면 HWPX를 버리고 텍스트로만 저장."""
    _rewrite_hwpx(src_path, out_path, mapping)
    remaining = read_hwpx(out_path)
    if any(count_occurrences(remaining, original) for original in mapping):
        Path(out_path).unlink()
        return _write_text(src_path, out_path, mapping)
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
        return write_hwpx(src_path, out_path, mapping)
    if ext == '.pdf':
        from redact import redact_pdf
        result = redact_pdf(src_path, out_path, mapping, header_delete)
        text_output_path(out_path).unlink(missing_ok=True)   # 이전 버전이 만든 텍스트본 정리
        return result
    if ext == '.hwp':
        return _write_text(src_path, out_path, mapping, header_delete)
    raise ValueError(f"지원하지 않는 형식: {ext}")
