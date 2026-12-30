# [검사 대상] 생년월일·여권·면허·주민번호 변형·줄임말
import unittest

from engine import AnonymizationEngine
from textutil import apply_replacements


def run(text):
    engine = AnonymizationEngine({})
    engine.analyze(text)
    return engine, apply_replacements(text, engine.mapping)


class Identifiers(unittest.TestCase):
    def assertGone(self, text, *values):
        out = run(text)[1]
        for value in values:
            self.assertNotIn(value, out)

    def test_birth_date(self):
        self.assertGone('홍길동(1985. 3. 12.생) 생년월일 1990년 7월 1일', '1985. 3. 12', '1990년 7월 1일')
        self.assertIn('2024. 5. 1.', run('2024. 5. 1. 선고하였다.')[1])

    def test_passport_and_license(self):
        self.assertGone('여권번호 M12345678, 면허번호 11-19-123456-78', 'M12345678', '11-19-123456-78')

    def test_resident_number_variants(self):
        for value in ('850312 - 1234567', '850312-1******', '8503121234567', '850312-1234567'):
            self.assertGone(f'번호는 {value} 이다.', value)

    def test_company_abbreviation_shares_the_letter(self):
        engine, out = run("주식회사 가온누리테크(이하 '가온누리'라 한다)에 근무하며 가온누리의 자금을 썼다.")
        self.assertNotIn('가온누리', out)
        self.assertEqual(engine.mapping['가온누리'], engine.mapping['가온누리테크'])

    def test_generic_abbreviation_is_kept(self):
        self.assertIn('피해회사', run("주식회사 가온누리(이하 '피해회사'라 한다)의 돈")[1])

    def test_name_short_forms_share_the_letter(self):
        engine, out = run('피고인 홍길동은 출석하였다. 길동 씨와 홍씨라고 불렀다.')
        self.assertNotIn('길동', out)
        self.assertNotIn('홍씨', out)
        self.assertEqual(engine.mapping['길동'], engine.mapping['홍길동'])


if __name__ == '__main__':
    unittest.main()
