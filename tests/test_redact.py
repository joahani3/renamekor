import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pdfplumber
import pypdfium2

from redact import redact_pdf

PHONE = '010-1234-5678'


def make_pdf(path, matrix='1 0 0 1 100 700', crop='', annots=()):
    """글자 한 줄짜리 PDF를 직접 만든다."""
    content = f'BT /F1 20 Tf {matrix} Tm (Tel {PHONE}) Tj ET'
    objects = [
        '<< /Type /Catalog /Pages 2 0 R >>',
        '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] {crop} /Contents 4 0 R '
        '/Resources << /Font << /F1 5 0 R >> >> '
        + f'/Annots [{" ".join(f"{6 + i} 0 R" for i in range(len(annots)))}] >>',
        f'<< /Length {len(content)} >>\nstream\n{content}\nendstream',
        '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        *annots,
    ]
    data, offsets = '%PDF-1.4\n', []
    for i, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += f'{i} 0 obj\n{body}\nendobj\n'
    xref = len(data)
    data += f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n' + ''.join(f'{o:010d} 00000 n \n' for o in offsets)
    data += f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'
    path.write_bytes(data.encode('ascii'))


def render(path):
    """첫 쪽을 흑백 그림으로."""
    document = pypdfium2.PdfDocument(path)
    try:
        return document[0].render(scale=1).to_pil().convert('L')
    finally:
        document.close()


class RedactPdf(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src, self.out = Path(self.tmp.name) / 'a.pdf', Path(self.tmp.name) / 'o.pdf'

    def tearDown(self):
        self.tmp.cleanup()

    def assert_covered(self, crop):
        make_pdf(self.src, crop=crop)
        before = render(self.src)
        redact_pdf(str(self.src), str(self.out), {PHONE: '[P]'})
        after = render(self.out)
        with pdfplumber.open(self.out) as pdf:
            self.assertEqual(pdf.pages[0].chars, [])
        # 'Tel'을 뺀, 원래 전화번호 글자가 있던 점은 모두 상자(검정) 또는 흰 가명 글자여야 한다
        width, height = before.size
        ink = [(x, y) for x in range(width) for y in range(height) if before.getpixel((x, y)) < 128]
        right = max(x for x, _ in ink)
        number = [(x, y) for x, y in ink if x > right - 100]
        black = sum(1 for p in number if after.getpixel(p) < 90)
        self.assertGreater(black / len(number), 0.7)
        top = min(y for _, y in number)
        self.assertLess(after.getpixel((right - 3, top)), 90)

    def test_box_covers_text(self):
        self.assert_covered('')

    def test_box_covers_text_with_cropbox(self):
        self.assert_covered('/CropBox [20 20 560 800]')

    def test_highlight_kept_but_text_annotation_dropped(self):
        highlight = ('<< /Type /Annot /Subtype /Highlight /Rect [100 500 300 530] /C [1 1 0] '
                     '/QuadPoints [100 530 300 530 100 500 300 500] >>')
        note = ('<< /Type /Annot /Subtype /Square /Rect [100 300 300 330] /C [1 0 0] /IC [1 0 0] >>')
        make_pdf(self.src, annots=(highlight, note))
        redact_pdf(str(self.src), str(self.out), {PHONE: '[P]'})
        document = pypdfium2.PdfDocument(self.out)
        image = document[0].render(scale=1).to_pil().convert('RGB')
        document.close()
        r, g, b = image.getpixel((200, 792 - 515))
        self.assertTrue(r > 200 and g > 200 and b < 100, (r, g, b))       # 노란 형광펜
        self.assertTrue(all(v > 240 for v in image.getpixel((200, 792 - 315))))   # 다른 주석은 빠짐

    def test_item_covered_by_a_longer_item_is_not_missed(self):
        make_pdf(self.src)
        redact_pdf(str(self.src), str(self.out), {PHONE: 'A', '010-1234': 'B'})
        self.assertTrue(self.out.exists())

    def test_turned_text_is_refused(self):
        for matrix in ('0 1 -1 0 300 300', '-1 0 0 -1 400 400'):
            make_pdf(self.src, matrix=matrix)
            with self.assertRaises(RuntimeError):
                redact_pdf(str(self.src), str(self.out), {PHONE: '[P]'})
            self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()
