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


class NameWithAge(unittest.TestCase):
    def test_name_followed_by_age(self):
        for text, name in [('피해자 최O영(52세)', '최O영'), ('최○영(52세)은', '최○영'), ('최OO (여, 52세)', '최OO'),
                           ('최*영（52세）', '최*영'), ('최O(17세)', '최O'), ('그때 최민영(52세)을 만났다', '최민영'),
                           ('박민수(52)', '박민수'), ('이영희(만 9세)', '이영희'), ('김철수(1970년생)', '김철수'),
                           ('정다은(52세, 남)', '정다은')]:
            self.assertEqual(names(text), {name}, text)

    def test_every_occurrence_is_replaced(self):
        text = '피해자 최O영(52세)은 신고하였다. 최O영의 진술'
        out = apply_replacements(text, run(text).mapping)
        self.assertNotIn('최O영', out)
        self.assertIn('(52세)', out)

    def test_not_names_before_age(self):
        for text in ['피해자(52세)', '남성(52세)', '아들(12세)', '배우자(52세)', '당시(52세)', '진술서(12)',
                     '견적서(52)', '별지(12)', '제3항(52)', '피고인(52세)']:
            self.assertEqual(names(text), set(), text)


if __name__ == '__main__':
    unittest.main()
