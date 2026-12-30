# [검사 대상] 탐지 정확도·오탐·치환 규칙. 실제로 틀렸던 사례를 여기에 쌓는다.
# [실행] py -3.14 -m pytest tests
import os, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from engine import AnonymizationEngine


def detect(text, **opts):
    e = AnonymizationEngine(opts)
    e._extract_entities(text)
    return e.type_map


class FalsePositives(unittest.TestCase):
    def test_generic_nouns_not_company_or_name(self):
        for t in ["업체 직원이 견적서를 제출", "피고인 명의로 계약", "견적서에서 용역", "'견적서'를 등록",
                  "피해자에서 납품", "법인 피고인", "사업자등록번호 업체명"]:
            self.assertEqual(detect(t), {}, t)

    def test_digits_not_company(self):
        self.assertNotIn('220', detect("사업자 220-81-62517"))

    def test_bare_name_collisions(self):
        t = "이상한 장애인 이상한 장애인 이사회 이사회"
        self.assertEqual(detect(t, bare_name=True), {})


class RealWorldRegressions(unittest.TestCase):
    def test_log_false_positives(self):
        for s in ["2026. 12.사법인공지능대제목중제목본문", "개발사업자 착수계 제출", "점검 사업자 출입 및 인터넷",
                  "중계업체 조사 및 서비스", "이디스를 거래처로 등록할 테니", "'AI 사피엔스' 등 직원들이",
                  "수원지법 안산지원 부장판사가 맡았다"]:
            self.assertFalse([k for k, v in detect(s).items() if v in ('company', 'name')], s)

    def test_company_label_still_works(self):
        self.assertIn('대성건설', detect("업체명: 대성건설"))
        self.assertIn('대성건설', detect("상호 대성건설"))
        self.assertIn('㈜바심', detect("소재 ㈜바심에서 로봇"))


class Detection(unittest.TestCase):
    def test_labeled_names(self):
        self.assertEqual(detect("성명: 김철수"), {'김철수': 'name'})
        self.assertEqual(detect("원고 홍길동 피고 박민수"), {'홍길동': 'name', '박민수': 'name'})

    def test_role_name(self):
        self.assertEqual(detect("직원 박민수는 출근"), {'박민수': 'name'})

    def test_bare_name_needs_repeat(self):
        self.assertEqual(detect("김영희가 말했다", bare_name=True), {})
        self.assertEqual(detect("김영희가 말했다. 김영희를 만났다", bare_name=True), {'김영희': 'name'})

    def test_identifiers(self):
        r = detect("010-1234-5678 a.b@x.co.kr 220-81-62517 12가3456 900101-1234567 국민은행 110-234-567890")
        self.assertEqual(r['010-1234-5678'], 'phone')
        self.assertEqual(r['a.b@x.co.kr'], 'email')
        self.assertEqual(r['220-81-62517'], 'bizno')
        self.assertEqual(r['12가3456'], 'car')
        self.assertEqual(r['900101-1234567'], 'rrn')
        self.assertEqual(r['110-234-567890'], 'account')

    def test_address_without_city(self):
        self.assertEqual(detect("강남구 테헤란로 123"), {'강남구 테헤란로 123': 'address'})

    def test_company(self):
        r = detect("주식회사 한빛상사에서 용역 ㈜바심으로서 계약")
        self.assertEqual(set(r), {'주식회사 한빛상사', '한빛상사', '㈜바심'})
        e = AnonymizationEngine({}); e._extract_entities("주식회사 한빛상사 계약. 한빛상사에서 납품")
        self.assertEqual(e.mapping['주식회사 한빛상사'], '주식회사 ' + e.mapping['한빛상사'])  # 같은 업체는 같은 알파벳


class UserDict(unittest.TestCase):
    def test_include_and_exclude(self):
        r = detect("특수어 성명: 김철수", user_include=[{'word': '특수어', 'type': 'company'}], user_exclude=['김철수'])
        self.assertEqual(r, {'특수어': 'company'})


class Replacement(unittest.TestCase):
    def test_word_boundary(self):
        from textutil import apply_replacements
        out = apply_replacements("이영희 이영은 경이영향", {'이영': 'A', '이영희': 'B'})
        self.assertEqual(out, "B A은 경이영향")

    def test_no_chained_replacement(self):
        from textutil import apply_replacements
        # '김철수'→'사람A' 로 바뀐 글자를 '사람'→'업체Z' 가 다시 건드리면 안 된다
        self.assertEqual(apply_replacements("김철수 사람", {'김철수': '사람A', '사람': '업체Z'}), "사람A 업체Z")

    def test_hwpx_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, 'a.hwpx'); out = os.path.join(d, 'out')
            os.makedirs(os.path.join(d, 'in'))
            src = os.path.join(d, 'in', 'a.hwpx')
            with zipfile.ZipFile(src, 'w') as z:
                z.writestr('Contents/section0.xml', '<t>성명: 김철수 전화 010-1234-5678</t>')
            res = AnonymizationEngine({}).run(os.path.join(d, 'in'), out)
            self.assertEqual(res['files'][0]['status'], 'ok')
            xml = zipfile.ZipFile(os.path.join(out, 'a.hwpx')).read('Contents/section0.xml').decode()
            self.assertNotIn('김철수', xml); self.assertNotIn('010-1234', xml)


if __name__ == '__main__':
    unittest.main()


class TitleNames(unittest.TestCase):
    def test_name_with_job_title(self):
        r = detect("AI 개발 1팀\n(김새롬 사무관)\n(곽규태 사무관)")
        self.assertEqual(set(r), {'김새롬', '곽규태'})


class GivenNameEndings(unittest.TestCase):
    def test_names_ending_like_particles(self):
        self.assertEqual(set(detect("정다은 계장, 성명: 이지은")), {'정다은', '이지은'})
        self.assertEqual(set(detect("성명: 김철수는 출석")), {'김철수'})
        self.assertEqual(set(detect("김새롬 주무관, 이영희 실무관, 박민수 공무원, 최강훈 군무원, 한지우 담당관, 오세훈 계장")),
                         {'김새롬', '이영희', '박민수', '최강훈', '한지우', '오세훈'})
