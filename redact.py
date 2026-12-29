"""PDF 가리기: 각 쪽을 그림으로 만든 뒤 개인정보 위치를 검은 상자로 덮는다.

결과 PDF에는 글자 정보가 전혀 없으므로 상자 아래 원문을 복사하거나 추출할 수 없다.
가릴 위치를 확신할 수 없으면 PDF를 만들지 않고 실패시킨다.
"""
import os
from pathlib import Path

import pdfplumber
import pypdfium2
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageDraw, ImageFont

from rules import body_offset
from textutil import apply_matches, count_occurrences

DPI = 200
_FONT = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', 'malgunbd.ttf')


def _page_chars(page):
    """본문 문자열과, 문자열의 각 글자에 해당하는 글자 상자(공백·줄바꿈은 None)."""
    text, boxes = [], []
    for piece, obj in page.get_textmap().tuples:
        text.append(piece)
        boxes.extend([obj] * len(piece))
    return ''.join(text), boxes


def _find(text: str, mapping: dict):
    """[(가릴 글자 위치 목록, 원문, 가명)]"""
    hits = [(list(range(s, e)), original, anon) for s, e, original, anon in apply_matches(text, mapping)]
    taken = {i for positions, _, _ in hits for i in positions}

    # 줄바꿈이나 띄어쓰기로 나뉜 것도 가린다. 두 글자 이하는 엉뚱한 곳에 걸리므로 제외.
    index = [i for i, ch in enumerate(text) if not ch.isspace()]
    compact = ''.join(text[i] for i in index)
    for original in sorted(mapping, key=len, reverse=True):
        needle = ''.join(original.split())
        if len(needle) < 3:
            continue
        start = compact.find(needle)
        while start >= 0:
            positions = index[start:start + len(needle)]
            if not taken.issuperset(positions):
                hits.append((positions, original, mapping[original]))
                taken.update(positions)
            start = compact.find(needle, start + 1)
    return hits


def _line_rects(chars):
    """글자 상자들을 줄 단위 사각형으로 묶는다."""
    rects = []
    for c in chars:
        if rects and abs(c['top'] - rects[-1][1]) <= 2:
            r = rects[-1]
            r[0], r[2], r[3] = min(r[0], c['x0']), max(r[2], c['x1']), max(r[3], c['bottom'])
        else:
            rects.append([c['x0'], c['top'], c['x1'], c['bottom']])
    return rects


def _draw_label(draw, box, label):
    x0, y0, x1, y1 = box
    size = int((y1 - y0) * 0.75)
    while size >= 8:
        font = ImageFont.truetype(_FONT, size)
        if draw.textlength(label, font=font) <= x1 - x0:
            draw.text(((x0 + x1) / 2, (y0 + y1) / 2), label, font=font, fill='white', anchor='mm')
            return
        size -= 1


class ScannedPage(RuntimeError):
    """글자 정보가 없는 스캔 이미지 쪽. OCR 없이는 가릴 수 없다."""


def _check_readable(page, number: int, text: str):
    """글자 위치를 알 수 없는 내용이 담긴 쪽이면 실패시킨다."""
    area = page.width * page.height
    scanned = any((i['x1'] - i['x0']) * (i['bottom'] - i['top']) > area * 0.8 for i in page.images)
    if scanned or (not text.strip() and (page.images or page.curves)):
        raise ScannedPage(f"{number}쪽이 스캔 이미지여서 가릴 위치를 알 수 없습니다")

    # 눕거나 뒤집힌 글자는 읽는 순서가 뒤섞여, 나뉜 이름을 놓칠 수 있다
    letters = [c for c in page.chars if not c['text'].isspace()]
    turned = sum(1 for c in letters if not c['upright'] or c['matrix'][0] <= 0)
    if turned > len(letters) * 0.05:
        raise RuntimeError(f"{number}쪽의 글자가 눕거나 뒤집혀 있습니다. 바로 세운 PDF로 다시 시도해주세요")


# 글자를 담지 않는 표시용 주석: 형광펜, 밑줄, 물결선, 취소선
_MARKS = {pdfium_c.FPDF_ANNOT_HIGHLIGHT, pdfium_c.FPDF_ANNOT_UNDERLINE,
          pdfium_c.FPDF_ANNOT_SQUIGGLY, pdfium_c.FPDF_ANNOT_STRIKEOUT}


def _keep_marks_only(page):
    """메모·글상자처럼 글자를 담을 수 있는 주석은 지운다. 원본 파일은 바뀌지 않는다."""
    for i in reversed(range(pdfium_c.FPDFPage_GetAnnotCount(page))):
        annot = pdfium_c.FPDFPage_GetAnnot(page, i)
        subtype = pdfium_c.FPDFAnnot_GetSubtype(annot)
        pdfium_c.FPDFPage_CloseAnnot(annot)
        if subtype not in _MARKS:
            pdfium_c.FPDFPage_RemoveAnnot(page, i)


def _visible_area(page):
    """그림에 실제로 그려지는 영역: CropBox 중 용지(MediaBox) 안쪽."""
    crop, media = page.cropbox, page.mediabox
    return max(crop[0], media[0]), max(crop[1], media[1]), min(crop[2], media[2])


def redact_pdf(src_path: str, out_path: str, mapping: dict, header_delete=frozenset(),
               dpi: int = DPI) -> Path:
    out = Path(out_path)
    tmp = out.with_name(out.name + '.tmp')
    found, all_text = set(), []
    covered, exposed = set(), set()      # 다른 항목의 상자에 덮인 것 / 덮이지 않고 남은 것
    document = pypdfium2.PdfDocument(src_path)
    try:
        with pdfplumber.open(src_path) as pdf:
            # 당사자란이 끝나는 위치: (쪽, 글자 위치). '주문'이 없으면 (0, 0), 곧 당사자란이 없다
            body_start = (0, 0)
            for n, page in enumerate(pdf.pages):
                found_at = body_offset(_page_chars(page)[0])
                if found_at is not None:
                    body_start = (n, found_at)
                    break
            for n, page in enumerate(pdf.pages):
                text, boxes = _page_chars(page)
                _check_readable(page, n + 1, text)
                all_text.append(text)

                # 형광펜 같은 표시만 남긴다. 주석·입력 양식의 글자는 읽지 않으므로 가릴 수도 없다
                source = document[n]
                _keep_marks_only(source)
                image = source.render(scale=dpi / 72, draw_annots=True,
                                           may_draw_forms=False).to_pil().convert('RGB')
                left, top, right = _visible_area(page)
                scale = image.width / (right - left)
                draw = ImageDraw.Draw(image)
                hits = _find(text, mapping)
                taken = {i for positions, _, _ in hits for i in positions}
                for original in mapping:
                    for start, end, _, _ in apply_matches(text, {original: ''}):
                        inside = all(i in taken or text[i].isspace() for i in range(start, end))
                        (covered if inside else exposed).add(original)
                for positions, original, anon in hits:
                    chars = [boxes[i] for i in positions if boxes[i] is not None]
                    if not chars:
                        continue
                    found.add(original)
                    if original in header_delete and (n, positions[0]) < body_start:
                        anon = ''                   # 당사자란의 주소·번호는 알파벳 없이 삭제
                    for k, (x0, y0, x1, y1) in enumerate(_line_rects(chars)):
                        pad = (y1 - y0) * 0.2      # 글자가 글꼴 상자 밖으로 삐져나오는 만큼
                        box = ((x0 - left - 1) * scale, (y0 - top - pad) * scale,
                               (x1 - left + 1) * scale, (y1 - top + pad) * scale)
                        draw.rectangle(box, fill='black')
                        if k == 0:
                            _draw_label(draw, box, anon)
                image.save(tmp, 'PDF', resolution=dpi, append=n > 0, title='anonymized')

        full = '\n'.join(all_text)
        missed = [o for o in mapping
                  if o in exposed or (o not in found | covered and count_occurrences(full, o))]
        if missed:
            raise RuntimeError(f"가리지 못한 항목이 {len(missed)}개 있습니다 (쪽이 넘어가며 나뉜 글자 등)")
        if not tmp.exists():
            raise RuntimeError("쪽이 없는 PDF입니다")
        tmp.replace(out)
        return out
    finally:
        document.close()
        tmp.unlink(missing_ok=True)
