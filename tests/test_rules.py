# [검사 대상] 재판예규 제1709호 규칙
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from engine import AnonymizationEngine
from textutil import apply_replacements

# 모두 지어낸 내용. 대법원 재판예규 제1709호의 방식을 확인한다
DOC = """판 결
피 고 인  홍길동 (900101-1234567), 자영업
주거 경기 파주시 가나로 12, 901동 202호
검 사  최민호(기소)
변 호 인  변호사 한지영
주 문
피고인을 벌금에 처한다.
이 유
피고인은 서울 서초구 다라대로 34 앞에서 피해자 최○훈을 만났고, 주식회사 가온누리에서 일하였다.
의정부지방법원에서 용역을 받았다. 김영수 변호사에게 상담하였다. 그 뒤 서울 서초구로 갔다.
판사 강태윤"""


class CourtRule(unittest.TestCase):
    def setUp(self):
        self.engine = AnonymizationEngine({})
        self.engine._extract_entities(DOC)
        self.out = apply_replacements(DOC, self.engine.mapping)

    def test_letters_are_unique(self):
        # '주식회사 가온누리'와 '가온누리'는 한 대상이라 한 번만 센다
        targets = {k.replace('주식회사 ', ''): v.replace('주식회사 ', '') for k, v in self.engine.mapping.items() if v}
        labels = [v.split()[-1] for v in targets.values()]
        self.assertTrue(all(label.rstrip('호').isupper() for label in labels), self.engine.mapping)
        self.assertEqual(len(set(labels)), len(labels), self.engine.mapping)

    def test_header_address_and_rrn_are_deleted(self):
        header = self.out.split('주 문')[0]
        for gone in ['900101', '파주시', '가나로', '901동', '홍길동']:
            self.assertNotIn(gone, header, header)

    def test_body_address_keeps_region(self):
        self.assertRegex(self.out, r'서울 서초구 [A-Z]+ 앞에서')
        self.assertIn('서울 서초구로 갔다', self.out)

    def test_officials_and_public_bodies_stay(self):
        for kept in ['최민호', '한지영', '강태윤', '의정부지방법원']:
            self.assertIn(kept, self.out)

    def test_parties_and_others_are_replaced(self):
        for gone in ['홍길동', '최○훈', '가온누리', '김영수']:
            self.assertNotIn(gone, self.out)
        self.assertRegex(self.out, r'주식회사 [A-Z]+에서')

    def test_address_in_header_and_body(self):
        import tempfile
        from unittest import mock
        import writers
        doc = '주거 서울 서초구 다라대로 34\n주 문\n벌금\n이 유\n서울 서초구 다라대로 34 앞에서'
        e = AnonymizationEngine({})
        e._extract_entities(doc)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(writers, 'read_file', return_value=doc):
            out = writers.write_file(os.path.join(d, 'a.hwp'), os.path.join(d, 'o', 'a.hwp'), e.mapping, e.header_delete)
            text = out.read_text(encoding='utf-8')
        self.assertTrue(text.startswith('주거 \n주 문'), text)
        self.assertIn('서울 서초구 A 앞에서', text)

    def test_common_word_person_is_not_a_name(self):
        for ner_on in (False, True):
            e = AnonymizationEngine({'ner': ner_on and __import__('ner').available()})
            e.analyze('피고인 사람A은 업체를 운영하는 사람이다. 피고인 사람B은 직원인 사람이다.')
            self.assertFalse([k for k, t in e.type_map.items() if t == 'name'], e.type_map)

    def test_building_and_unit(self):
        e = AnonymizationEngine({})
        e._extract_entities('서울 서초구 방배동 101 우성아파트 5동 201호에 산다')
        out = apply_replacements('서울 서초구 방배동 101 우성아파트 5동 201호에 산다', e.mapping)
        self.assertRegex(out, r'^서울 서초구 [A-Z]아파트 [A-Z]호에 산다$')


if __name__ == '__main__':
    unittest.main()
