# [검사 대상] 중지 버튼, 오류 표시, HWPX 당사자란 삭제 (고친 결함의 재발 방지)
import os, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import app
from engine import AnonymizationEngine

NS = 'xmlns:hp="urn:test"'


def paragraphs(*lines):
    return ''.join(f'<hp:p><hp:run><hp:t>{line}</hp:t></hp:run></hp:p>' for line in lines)


def make_hwpx(path, *sections):
    with zipfile.ZipFile(path, 'w') as z:
        for i, lines in enumerate(sections):
            z.writestr(f'Contents/section{i}.xml', f'<hs:sec xmlns:hs="urn:s" {NS}>{paragraphs(*lines)}</hs:sec>')


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src, self.out = Path(self.tmp.name) / 'in', Path(self.tmp.name) / 'out'
        self.src.mkdir()

    def tearDown(self):
        self.tmp.cleanup()


class Stop(Folder):
    def setUp(self):
        super().setUp()
        for name in ('a', 'b', 'c'):
            make_hwpx(self.src / f'{name}.hwpx', ['성명: 김철수'])

    def outputs(self):
        return sorted(p.name for p in self.out.iterdir())

    def run_engine(self, **callbacks):
        return AnonymizationEngine({}).run(str(self.src), str(self.out), **callbacks)

    def test_stop_while_writing_keeps_finished_files_only(self):
        done = []
        result = self.run_engine(file_done_cb=done.append, should_stop=lambda: bool(done))
        self.assertTrue(result['stopped'])
        self.assertEqual(self.outputs(), ['a.hwpx'])
        self.assertEqual([f['status'] for f in result['files']], ['ok', 'error', 'error'])
        self.assertIn('중지', result['files'][1]['error'])

    def test_stop_while_scanning_writes_nothing(self):
        scanned = []
        result = self.run_engine(progress_cb=lambda i, n, name, phase: scanned.append(phase),
                                 should_stop=lambda: 'scan' in scanned)
        self.assertEqual(self.outputs(), [])
        self.assertEqual([f['status'] for f in result['files']], ['error'] * 3)

    def test_without_stop_all_files_are_written(self):
        self.assertFalse(self.run_engine()['stopped'])
        self.assertEqual(self.outputs(), ['a.hwpx', 'b.hwpx', 'c.hwpx'])


class ErrorMessage(unittest.TestCase):
    def test_worker_error_is_shown(self):
        window, later = mock.Mock(), []
        window.after = lambda _delay, callback: later.append(callback)
        with mock.patch.object(app, 'AnonymizationEngine', side_effect=RuntimeError('모델 오류')):
            app.RenamekorApp._run_worker(window, 'in', 'out', {}, 1)
        for callback in later:          # 화면 스레드처럼 except 블록이 끝난 뒤에 실행
            callback()
        window._log_msg.assert_called_once_with('❌ 오류: 모델 오류')


class HwpxHeader(Folder):
    ADDRESS = '서울 서초구 다라대로 34'

    def convert(self, *sections):
        make_hwpx(self.src / 'a.hwpx', *sections)
        AnonymizationEngine({}).run(str(self.src), str(self.out))
        with zipfile.ZipFile(self.out / 'a.hwpx') as z:
            return [z.read(f'Contents/section{i}.xml').decode('utf-8') for i in range(len(sections))]

    def test_deleted_in_header_but_aliased_in_body(self):
        [xml] = self.convert([f'주거 {self.ADDRESS}', '주 문', f'{self.ADDRESS} 앞에서'])
        self.assertIn(paragraphs('주거 '), xml)
        self.assertIn(paragraphs('서울 서초구 A 앞에서'), xml)

    def test_header_spans_sections(self):
        first, second = self.convert([f'주거 {self.ADDRESS}'], ['주 문', f'{self.ADDRESS} 앞에서'])
        self.assertIn(paragraphs('주거 '), first)
        self.assertIn(paragraphs('서울 서초구 A 앞에서'), second)

    def test_sections_are_read_in_number_order(self):
        lines = [[f'{n}쪽'] for n in range(11)]
        lines[2], lines[10] = ['주 문'], [f'{self.ADDRESS} 앞에서']
        lines[0] = [f'주거 {self.ADDRESS}']
        result = self.convert(*lines)
        self.assertIn(paragraphs('서울 서초구 A 앞에서'), result[10])

    def test_no_order_line_means_no_header(self):
        [xml] = self.convert([f'주거 {self.ADDRESS}'])
        self.assertIn(paragraphs('주거 서울 서초구 A'), xml)


if __name__ == '__main__':
    unittest.main()
