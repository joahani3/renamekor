# [검사 대상] 일괄처리 분류·이어하기·확인목록
import csv, os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pdfplumber

import batch
from test_redact import make_pdf


class Batch(unittest.TestCase):
    def test_classify_resume_and_report(self):
        with tempfile.TemporaryDirectory() as d:
            source, output = Path(d) / 'in', Path(d) / 'out'
            (source / 'sub').mkdir(parents=True)
            make_pdf(source / 'sub' / 'a.pdf')                      # 전화번호 있음, '주문' 없음
            (source / 'broken.pdf').write_bytes(b'not a pdf')
            settings = {'input': str(source), 'output': str(output), 'dpi': 100, 'ner': False,
                        'include': [], 'exclude': []}
            log = []
            totals = batch.run(settings, workers=2, say=log.append)
            self.assertEqual(totals, {batch.REVIEW: 1, batch.FAILED: 1}, log)

            result = output / batch.REVIEW / 'sub' / 'a.pdf'
            with pdfplumber.open(result) as pdf:
                self.assertEqual(pdf.pages[0].chars, [])
            report = (output / batch.REPORT).read_text(encoding='utf-8-sig')
            self.assertIn('broken.pdf', report)
            self.assertNotIn('010-1234', report)
            state = (output / batch.STATE_DIR / 'state.db').read_bytes()
            self.assertNotIn(b'010-1234', state)

            log.clear()
            batch.run(settings, workers=2, say=log.append)          # 다시 실행하면 건너뛴다
            self.assertTrue(any('처리할 문서 0건' in line for line in log), log)
            log.clear()
            batch.run(settings, workers=2, retry_failed=True, say=log.append)
            self.assertTrue(any('처리할 문서 1건' in line for line in log), log)


if __name__ == '__main__':
    unittest.main()
