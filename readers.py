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
                    texts = tree.getroot().itertext()
                    part = ''.join(texts)
                    if part.strip():
                        text_parts.append(part)
            except Exception:
                continue

    return "\n".join(text_parts)


def read_hwp(file_path: str) -> str:
    """Extract text from HWP binary format using pyhwp."""
    try:
        import hwp5.hwp5txt as txt_module
        import io
        from hwp5.dataio import ParseError
        from hwp5.hwp5file import Hwp5File

        hwpfile = Hwp5File(file_path)
        outbuf = io.StringIO()
        for paragraph in hwpfile.bodytext.paragraphs():
            try:
                outbuf.write(paragraph.get_text())
                outbuf.write("\n")
            except Exception:
                continue
        return outbuf.getvalue()
    except Exception as e:
        # Fallback: try treating as ZIP (some HWP files are HWPX in disguise)
        try:
            return read_hwpx(file_path)
        except Exception:
            raise RuntimeError(f"HWP 읽기 실패: {e}")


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
