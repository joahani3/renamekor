# [검사 대상] AI 이름 인식. 모델이 없으면 일부를 건너뛴다.
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import ner
from engine import AnonymizationEngine

# 모두 지어낸 문장과 이름
TEXT = """검  사   최민호(기소), 정수진(공판)
변 호 인   변호사 한지영(국선)
그날 저녁 박준형은 친구 오세라와 함께 식당에 갔다가 이도현을 우연히 만났다.
판사 강태윤"""


def names(engine):
    return {''.join(k.split()) for k, v in engine.type_map.items() if v == 'name'}


@unittest.skipUnless(ner.available(), "models/ner 없음")
class Model(unittest.TestCase):
    def test_finds_unlabelled_names_but_keeps_officials(self):
        plain = AnonymizationEngine({})
        plain._extract_entities(TEXT)
        engine = AnonymizationEngine({'ner': True})
        engine._extract_entities(TEXT)
        self.assertTrue({'박준형', '오세라', '이도현'} <= names(engine), names(engine))
        self.assertFalse({'최민호', '정수진', '한지영', '강태윤'} & (names(engine) - names(plain)))


class Fragment(unittest.TestCase):
    def test_piece_of_a_known_name_is_not_a_new_person(self):
        text = '피 고 인 홍 길 동 (회사원)'
        with mock.patch.object(ner, 'load'), mock.patch.object(ner, 'find_entities', return_value=[('PS', '홍 길')]):
            engine = AnonymizationEngine({'ner': True})
            engine.analyze(text)
        self.assertEqual(names(engine), {'홍길동'})


class Failure(unittest.TestCase):
    def test_model_error_fails_the_file(self):
        with mock.patch.object(ner, 'load'), mock.patch.object(ner, 'find_entities', side_effect=RuntimeError('boom')), \
                mock.patch('engine.read_file', return_value='본문'):
            engine = AnonymizationEngine({'ner': True})
            engine.scan_files(['a.pdf'])
            with self.assertRaisesRegex(RuntimeError, '탐지 오류'):
                engine.process_file('a.pdf', 'o.pdf')


if __name__ == '__main__':
    unittest.main()
