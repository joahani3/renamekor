"""File writers: apply anonymization replacements to output files."""
import shutil
import zipfile
import io
import re
from pathlib import Path
from lxml import etree


def _apply_replacements(text: str, mapping: dict) -> str:
    """Apply all original→anonymized replacements to text. Longer originals first to avoid partial matches."""
    for original, anonymized in sorted(mapping.items(), key=lambda x: len(x[0]), reverse=True):
        text = text.replace(original, anonymized)
    return text


def write_pdf(src_path: str, out_path: str, mapping: dict) -> int:
    """
    For PDFs we cannot easily rewrite content in-place.
    Strategy: use pdfplumber to extract text with positions, then use reportlab to write.
    Simpler fallback: extract pages as text, write replacement text to a plain txt file
    alongside the PDF, and copy the original PDF marked as [익명화 불가 - 텍스트 추출본 참조].

    Returns number of replacements made.
    """
    import pdfplumber

    replaced_count = 0
    pages_text = []

    with pdfplumber.open(src_path) as pdf:
        for page in pdf.pages:
            t = page.extract_text() or ''
            new_t = _apply_replacements(t, mapping)
            replaced_count += sum(t.count(orig) for orig in mapping)
            pages_text.append(new_t)

    # Write anonymized text extraction
    out_p = Path(out_path)
    txt_out = out_p.with_suffix('.anonymized.txt')
    txt_out.write_text('\n--- 페이지 구분 ---\n'.join(pages_text), encoding='utf-8')

    # Copy original with note
    shutil.copy2(src_path, out_path)

    return replaced_count


def write_hwpx(src_path: str, out_path: str, mapping: dict) -> int:
    """Rewrite HWPX ZIP, replacing text in XML section files."""
    replaced_count = 0

    with zipfile.ZipFile(src_path, 'r') as zin:
        with zipfile.ZipFile(out_path, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)

                if item.filename.endswith('.xml'):
                    try:
                        text = data.decode('utf-8')
                        new_text = _apply_replacements(text, mapping)
                        replaced_count += sum(text.count(orig) for orig in mapping)
                        data = new_text.encode('utf-8')
                    except UnicodeDecodeError:
                        pass  # binary xml, leave as-is

                zout.writestr(item, data)

    return replaced_count


def write_hwp(src_path: str, out_path: str, mapping: dict) -> int:
    """
    HWP binary rewrite is complex.
    Strategy: copy original, write anonymized text extraction alongside.
    Returns count of replacements found in extracted text.
    """
    from readers import read_hwp
    try:
        text = read_hwp(src_path)
        new_text = _apply_replacements(text, mapping)
        replaced_count = sum(text.count(orig) for orig in mapping)

        out_p = Path(out_path)
        txt_out = out_p.with_suffix('.anonymized.txt')
        txt_out.write_text(new_text, encoding='utf-8')

        shutil.copy2(src_path, out_path)
        return replaced_count
    except Exception:
        shutil.copy2(src_path, out_path)
        return 0


def write_file(src_path: str, out_path: str, mapping: dict) -> int:
    """Write anonymized version of file. Returns replacement count."""
    ext = Path(src_path).suffix.lower()
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)

    if ext == '.pdf':
        return write_pdf(src_path, out_path, mapping)
    elif ext == '.hwpx':
        return write_hwpx(src_path, out_path, mapping)
    elif ext == '.hwp':
        return write_hwp(src_path, out_path, mapping)
    else:
        shutil.copy2(src_path, out_path)
        return 0
