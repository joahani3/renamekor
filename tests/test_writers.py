# [검사 대상] 출력 파일에 원문이 남지 않는지
import os, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import writers
from engine import AnonymizationEngine, folder_problem


def make_hwpx(path, body, extra=None):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('Contents/section0.xml', body)
        for name, data in (extra or {}).items():
            z.writestr(name, data)


class OutputNeverContainsOriginal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / 'in').mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_hwp_produces_text_only(self):
        for ext in ('.hwp',):
            src = self.d / 'in' / f'a{ext}'
            src.write_bytes(b'original')
            with mock.patch.object(writers, 'read_file', return_value='성명 김철수'):
                out = writers.write_file(str(src), str(self.d / 'out' / f'a{ext}'), {'김철수': '사람A'})
            self.assertFalse((self.d / 'out' / f'a{ext}').exists())
            self.assertEqual(out.name, f'a{ext}.anonymized.txt')
            self.assertEqual(out.read_text(encoding='utf-8'), '성명 사람A')

    def test_no_text_is_an_error(self):
        src = self.d / 'in' / 'scan.hwp'
        src.write_bytes(b'x')
        with mock.patch.object(writers, 'read_file', return_value=' \n'):
            with self.assertRaises(RuntimeError):
                writers.write_file(str(src), str(self.d / 'out' / 'scan.hwp'), {})

    def test_hwpx_preview_and_metadata(self):
        src = self.d / 'in' / 'a.hwpx'
        make_hwpx(src, '<t>김철수</t>', {'Preview/PrvText.txt': '김철수', 'Preview/PrvImage.png': b'img',
                                        'Contents/content.hpf': '<m>김철수</m>'})
        out = writers.write_file(str(src), str(self.d / 'out' / 'a.hwpx'), {'김철수': '사람A'})
        with zipfile.ZipFile(out) as z:
            for name in z.namelist():
                self.assertNotIn('김철수'.encode(), z.read(name), name)
            self.assertNotEqual(z.read('Preview/PrvImage.png'), b'img')

    def test_hwpx_split_word_falls_back_to_text(self):
        src = self.d / 'in' / 'a.hwpx'
        make_hwpx(src, '<p><t>김</t><t>철수</t></p>')
        out = writers.write_file(str(src), str(self.d / 'out' / 'a.hwpx'), {'김철수': '사람A'})
        self.assertFalse((self.d / 'out' / 'a.hwpx').exists())
        self.assertNotIn('김철수', out.read_text(encoding='utf-8'))

    def test_folder_guard(self):
        src = str(self.d / 'in')
        self.assertTrue(folder_problem(src, src))
        self.assertTrue(folder_problem(src, str(self.d / 'in' / 'out')))
        self.assertFalse(folder_problem(src, str(self.d / 'out')))
        with self.assertRaises(ValueError):
            AnonymizationEngine({}).run(src, src)


if __name__ == '__main__':
    unittest.main()
