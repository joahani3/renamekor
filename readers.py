"""File readers for PDF, HWP, HWPX formats."""
import re
import zipfile
from pathlib import Path
from lxml import etree


# [주의] 여기서 뽑는 글(extract_text)과 redact.py 가 위치를 찾는 글(get_textmap)은 같은 라이브러리의
# 결과다. 추출 방식을 바꾸면 "가리지 못한 항목" 오류가 날 수 있으니 두 곳을 함께 확인한다.
def read_pdf(file_path: str) -> str:
    """Extract text from PDF using pdfplumber."""
    import pdfplumber
    text_parts = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            t = page.extract_text()
            if t:
                text_parts.append(t)
    return "\n".join(text_parts)


# XML을 따라 내려가며 글자를 모은다. 문단 끝은 줄바꿈, 표 칸 끝은 탭.
def _hwpx_text(root) -> str:
    """문단(p)·표 셀(tc)·줄바꿈 경계를 살려서 텍스트 추출 (문단이 붙어 읽히는 문제 방지)."""
    parts = []

    def walk(el):
        tag = etree.QName(el).localname if isinstance(el.tag, str) else ''
        if el.text:
            parts.append(el.text)
        for c in el:
            walk(c)
            if c.tail:
                parts.append(c.tail)
        if tag in ('p', 'lineBreak'):
            parts.append("\n")
        elif tag in ('tc', 'tab'):
            parts.append("\t")

    walk(root)
    return "".join(parts)


# HWPX = ZIP 안의 XML. 본문은 Contents/section*.xml
def read_hwpx(file_path: str) -> str:
    """Extract text from HWPX (ZIP+XML format)."""
    text_parts = []
    with zipfile.ZipFile(file_path, 'r') as z:
        targets = hwpx_body_names(z)

        for name in targets:
            try:
                with z.open(name) as f:
                    tree = etree.parse(f)
                    # Extract all text nodes
                    part = _hwpx_text(tree.getroot())
                    if part.strip():
                        text_parts.append(part)
            except Exception:
                continue

    return "\n".join(text_parts)


def hwpx_body_names(z) -> list:
    """본문이 담긴 XML 이름을 읽는 순서대로. 읽기와 쓰기(당사자란 판정)가 같은 순서를 써야 한다."""
    # section files are like Contents/Section0.xml, etc.
    section_files = sorted(
        [n for n in z.namelist() if 'section' in n.lower() and n.endswith('.xml')],
        key=lambda x: [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', x)]   # section2 < section10
    )
    # Also check for body
    body_files = [n for n in z.namelist() if 'Body' in n or 'body' in n]
    targets = section_files + [b for b in body_files if b not in section_files]

    if not targets:
        # Try any XML file in Contents/
        targets = [n for n in z.namelist() if n.startswith('Contents/') and n.endswith('.xml')]

    return targets


# HWP 5.0 규격: 32 미만 코드는 제어문자이며 종류에 따라 2바이트 또는 16바이트를 차지한다.
def _hwp_para_text(data: bytes) -> str:
    """HWPTAG_PARA_TEXT 레코드 본문(UTF-16LE)에서 제어문자를 걷어내고 텍스트만 추출."""
    out = []
    i, n = 0, len(data)
    while i + 1 < n:
        c = data[i] | (data[i + 1] << 8)
        if c >= 32:
            out.append(chr(c))
            i += 2
        elif c in (10, 13):          # 줄바꿈 / 문단 끝
            out.append("\n")
            i += 2
        elif c == 9:                 # 탭 (인라인 컨트롤: 16바이트)
            out.append("\t")
            i += 16
        elif c in (0, 24, 25, 26, 27, 28, 29, 30, 31):   # 1글자짜리 컨트롤
            out.append(" " if c in (30, 31) else "")
            i += 2
        else:                        # 확장/인라인 컨트롤: 코드 + 14바이트
            i += 16
    return "".join(out)


# HWP = OLE 복합문서. BodyText/Section* 를 (압축이면 풀고) 레코드 단위로 읽는다.
# 레코드 머리 32비트: 아래 10비트 태그, 위 12비트 길이(0xFFF면 다음 4바이트가 실제 길이).
def read_hwp(file_path: str) -> str:
    """HWP 5.x 바이너리에서 본문 텍스트 추출 (olefile + zlib, 외부 HWP 라이브러리 불필요)."""
    import struct
    import zlib
    import olefile

    try:
        ole = olefile.OleFileIO(file_path)
    except Exception as e:
        # HWPX를 .hwp로 저장한 경우 등
        try:
            return read_hwpx(file_path)
        except Exception:
            raise RuntimeError(f"HWP 읽기 실패: {e}")

    try:
        header = ole.openstream("FileHeader").read()
        flags = struct.unpack("<I", header[36:40])[0]
        compressed, encrypted = bool(flags & 1), bool(flags & 2)
        if encrypted:
            raise RuntimeError("암호가 설정된 HWP 문서는 읽을 수 없습니다.")

        sections = sorted(
            (s for s in ole.listdir() if len(s) == 2 and s[0] == "BodyText" and s[1].startswith("Section")),
            key=lambda s: int(s[1][7:] or 0),
        )
        if not sections:
            raise RuntimeError("본문(BodyText)을 찾을 수 없습니다. 배포용 문서일 수 있습니다.")

        parts = []
        for s in sections:
            data = ole.openstream(s).read()
            if compressed:
                data = zlib.decompress(data, -15)
            pos = 0
            while pos + 4 <= len(data):
                hdr = struct.unpack("<I", data[pos:pos + 4])[0]
                tag, size = hdr & 0x3FF, (hdr >> 20) & 0xFFF
                pos += 4
                if size == 0xFFF:
                    size = struct.unpack("<I", data[pos:pos + 4])[0]
                    pos += 4
                if tag == 67:        # HWPTAG_PARA_TEXT = HWPTAG_BEGIN(16) + 51
                    parts.append(_hwp_para_text(data[pos:pos + size]))
                pos += size
        return "".join(parts)
    finally:
        ole.close()


# [수정] 새 형식 추가: 여기 분기 + SUPPORTED_EXTENSIONS + writers.write_file 세 곳.
def read_file(file_path: str) -> str:
    """Read any supported file and return plain text."""
    p = Path(file_path)
    ext = p.suffix.lower()

    if ext == '.pdf':
        return read_pdf(file_path)
    elif ext == '.hwpx':
        return read_hwpx(file_path)
    elif ext == '.hwp':
        return read_hwp(file_path)
    else:
        raise ValueError(f"지원하지 않는 형식: {ext}")


SUPPORTED_EXTENSIONS = {'.pdf', '.hwp', '.hwpx'}
