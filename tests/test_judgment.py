# [검사 대상] 판결문 특유 표기(동·호수, 차량, 출력자 ID, 둥근 따옴표)
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from engine import AnonymizationEngine
from textutil import apply_replacements

# 판결문 표기를 본뜬 가짜 문장
TEXT = """주거 경기 파주시 가나로 1, 901동 202호 (가람마을)
등록기준지 경기 파주시 남면 다라리 53
버스는 경기72
자1234호였고 경기72자1234호 버스
[abcd-2030.03.05(10:11:12) 판결문검색시스템에서 출력]
가람마을5단지 아파트 앞에서 경사 박서준으로부터"""


class JudgmentItems(unittest.TestCase):
    def test_all_removed(self):
        e = AnonymizationEngine({})
        e._extract_entities(TEXT)
        out = apply_replacements(TEXT, e.mapping)
        for secret in ['901동', '202호', '가람마을', '다라리', '53\n', '1234', 'abcd', '박서준']:
            self.assertNotIn(secret, out, out)

    def test_curly_quoted_business_name(self):
        for text in ["개인사업자인 ‘가온누리’를 설립하였다.", "개인사업자 ‘가온누리’를 운영하면서",
                     "업체 “가온누리”를 설립"]:
            e = AnonymizationEngine({})
            e._extract_entities(text)
            self.assertEqual(e.type_map, {'가온누리': 'company'}, text)

    def test_no_false_positive(self):
        e = AnonymizationEngine({})
        e._extract_entities("위 아파트 단지 안에서 사건을 처리 3회 하였다. 우리 마을 이야기. 경사 때문에")
        self.assertEqual(e.type_map, {})


if __name__ == '__main__':
    unittest.main()
