"""검색 가능한 PDF: 가린 쪽 그림 위에 보이지 않는 글자를 얹는다.

글꼴은 파일에 넣지 않는다(PDF 표준 한글 글꼴 이름만 적는다). 글자가 보이지 않으므로 모양은 필요 없다.
"""
# [PDF 구조] 객체 번호표(1,2,3…) + 위치표(xref). 쪽 하나 = 쪽 객체, 내용(명령), 그림 3개.
# 내용 명령: "cm /Im Do" 그림 놓기 · "3 Tr" 글자를 보이지 않게 · "Tm" 글자 위치·크기 · "Tj" 글자 출력
import io

# 1: 목록, 2: 쪽 묶음, 3~5: 글꼴. 쪽·내용·그림·주석은 6번부터 차례로
_FONT = {
    3: b'<< /Type /Font /Subtype /Type0 /BaseFont /HYGoThic-Medium /Encoding /UniKS-UCS2-H '
       b'/DescendantFonts [4 0 R] >>',
    4: b'<< /Type /Font /Subtype /CIDFontType0 /BaseFont /HYGoThic-Medium /CIDSystemInfo '
       b'<< /Registry (Adobe) /Ordering (Korea1) /Supplement 1 >> /FontDescriptor 5 0 R /DW 1000 >>',
    5: b'<< /Type /FontDescriptor /FontName /HYGoThic-Medium /Flags 4 /FontBBox [0 -120 1000 880] '
       b'/ItalicAngle 0 /Ascent 880 /Descent -120 /CapHeight 737 /StemV 80 >>',
}


class Writer:
    def __init__(self, path):
        self.file = open(path, 'wb')
        self.file.write(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
        self.offsets, self.pages, self.last = {}, [], 5

    def _object(self, number, body, stream=None):
        self.offsets[number] = self.file.tell()
        self.file.write(b'%d 0 obj\n' % number + body)
        if stream is not None:
            self.file.write(b'\nstream\n' + stream + b'\nendstream')
        self.file.write(b'\nendobj\n')

    # [수정] 글자 위치가 그림과 어긋나면 Tm 계산(가로 = 폭/글자수, 기준선 = size*0.12)을 조정한다.
    def _new(self) -> int:
        self.last += 1
        return self.last

    # [수정] 형광펜 진하기·선 두께. Multiply 혼합이라 밑의 글자가 비쳐 보인다
    def _mark(self, height, subtype, color, rects) -> int:
        """형광펜·밑줄 주석 하나. 메모 글(Contents)은 옮기지 않는다."""
        number, look = self._new(), self._new()
        boxes = [(x0, height - bottom, x1, height - top) for x0, top, x1, bottom in rects]
        area = b'%.3f %.3f %.3f %.3f' % (min(b[0] for b in boxes), min(b[1] for b in boxes),
                                         max(b[2] for b in boxes), max(b[3] for b in boxes))
        quads = b' '.join(b'%.3f %.3f %.3f %.3f %.3f %.3f %.3f %.3f' % (x0, y1, x1, y1, x0, y0, x1, y0)
                          for x0, y0, x1, y1 in boxes)
        rgb = b'%.3f %.3f %.3f' % color
        draw = [b'/G gs %s rg' % rgb]
        for x0, y0, x1, y1 in boxes:
            line = (y1 - y0) * 0.08
            if subtype != 'Highlight':
                y0 = (y0 + y1) / 2 if subtype == 'StrikeOut' else y0
                y1 = y0 + line
            draw.append(b'%.3f %.3f %.3f %.3f re f' % (x0, y0, x1 - x0, y1 - y0))
        draw = b'\n'.join(draw)
        self._object(look, b'<< /Type /XObject /Subtype /Form /BBox [%s] /Resources << /ExtGState '
                           b'<< /G << /BM /Multiply >> >> >> /Length %d >>' % (area, len(draw)), draw)
        self._object(number, b'<< /Type /Annot /Subtype /%s /Rect [%s] /QuadPoints [%s] /C [%s] /F 4 '
                             b'/AP << /N %d 0 R >> >>' % (subtype.encode(), area, quads, rgb, look))
        return number

    def add_page(self, image, dpi, words, marks=()):
        """words: [(글자열, x0, 위, x1, 아래)] 단위는 pt, 원점은 쪽 왼쪽 위.
        marks: [(주석 종류, (r, g, b), [(x0, 위, x1, 아래)])]"""
        width, height = image.width * 72 / dpi, image.height * 72 / dpi
        number, stream, picture = self._new(), self._new(), self._new()
        self.pages.append(number)
        annots = b' '.join(b'%d 0 R' % self._mark(height, *mark) for mark in marks)

        content = [b'q %.3f 0 0 %.3f 0 0 cm /Im Do Q' % (width, height), b'BT 3 Tr /F 1 Tf']
        for text, x0, top, x1, bottom in words:
            code = text.encode('utf-16-be')
            size, units = bottom - top, len(code) // 2
            if not units or size <= 0 or x1 <= x0:
                continue
            content.append(b'%.3f 0 0 %.3f %.3f %.3f Tm <%s> Tj' % (
                (x1 - x0) / units, size, x0, height - bottom + size * 0.12, code.hex().encode()))
        content.append(b'ET')
        content = b'\n'.join(content)

        # [수정] 화질·용량: image.save 에 quality=값 (기본 75)
        jpeg = io.BytesIO()
        image.save(jpeg, 'JPEG')
        self._object(number, b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.3f %.3f] /Contents %d 0 R '
                             b'/Resources << /Font << /F 3 0 R >> /XObject << /Im %d 0 R >> >> /Annots [%s] >>'
                             % (width, height, stream, picture, annots))
        self._object(stream, b'<< /Length %d >>' % len(content), content)
        self._object(picture, b'<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace '
                                 b'/DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>'
                                 % (image.width, image.height, jpeg.tell()), jpeg.getvalue())

    # 글꼴·목록·위치표를 마지막에 쓴다. 이 함수를 부르지 않으면 열 수 없는 파일이 된다.
    def finish(self):
        for number, body in _FONT.items():
            self._object(number, body)
        kids = b' '.join(b'%d 0 R' % n for n in self.pages)
        self._object(2, b'<< /Type /Pages /Kids [%s] /Count %d >>' % (kids, len(self.pages)))
        self._object(1, b'<< /Type /Catalog /Pages 2 0 R >>')
        start, size = self.file.tell(), len(self.offsets) + 1
        self.file.write(b'xref\n0 %d\n0000000000 65535 f \n' % size)
        self.file.write(b''.join(b'%010d 00000 n \n' % self.offsets[n] for n in range(1, size)))
        self.file.write(b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (size, start))

    def close(self):
        self.file.close()
