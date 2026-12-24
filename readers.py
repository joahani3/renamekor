"""File readers for PDF, HWP, HWPX formats."""
import zipfile
from pathlib import Path
from lxml import etree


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


def read_hwpx(file_path: str) -> str:
    """Extract text from HWPX (ZIP+XML format)."""
    text_parts = []
    with zipfile.ZipFile(file_path, 'r') as z:
        # section files are like Contents/Section0.xml, etc.
        section_files = sorted(
            [n for n in z.namelist() if 'section' in n.lower() and n.endswith('.xml')],
            key=lambda x: x
        )
        # Also check for body
        body_files = [n for n in z.namelist() if 'Body' in n or 'body' in n]
        targets = section_files + [b for b in body_files if b not in section_files]

        if not targets:
            # Try any XML file in Contents/
            targets = [n for n in z.namelist() if n.startswith('Contents/') and n.endswith('.xml')]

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
