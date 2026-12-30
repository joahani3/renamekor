# [검사 대상] 띄어 쓴 라벨·이름
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from engine import AnonymizationEngine
from textutil import apply_replacements


def run(text):
    e = AnonymizationEngine({})
    e._extract_entities(text)
    return e


def names(text):
    return {''.join(k.split()) for k, v in run(text).type_map.items() if v == 'name'}


class LabelledNames(unittest.TestCase):
    def test_spaced_label(self):
        for t in ["피 고 인    홍길동", "피 고 인\n홍길동 (90-1)", "피  고  인   홍 길 동\n주 거  서울",
                  "피 고 인 홍 길 동 (회사원)", "피 고 인 홍 길 동 주 거 서울", "피 고 인 홍 길 동 회사원",
                  "피 고 인   1. 가. 홍길동", "피고인(선정당사자) 홍길동", "원　　고　　홍 길 동",
                  "성 명   홍길동", "피고인 홍길동, 무직", "피고인 홍길동.", "피고인 홍길동에게"]:
            self.assertEqual(names(t), {'홍길동'}, repr(t))

    def test_spaced_and_joined_share_alias(self):
        t = "피 고 인   홍 길 동\n피고인 홍길동은 출석하였다."
        out = apply_replacements(t, run(t).mapping)
        self.assertNotIn('홍 길 동', out)
        self.assertNotIn('홍길동', out)
        self.assertEqual(len(set(run(t).mapping.values())), 1)

    def test_not_names(self):
        for t in ["피 고 인\n주 거  서울", "피고인 진술에 의하면", "피고인 신문을 마치고", "피고인 주장에 대하여",
                  "피고인 이 법정에서", "지원 고 객 안내", "피고인에게 유죄", "담당자 정보"]:
            self.assertEqual(names(t), set(), repr(t))


if __name__ == '__main__':
    unittest.main()
