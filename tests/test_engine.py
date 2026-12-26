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
        self.assertEqual(e.mapping['주식회사 한빛상사'], e.mapping['한빛상사'])  # 같은 업체는 같은 가명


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


class CourtAndCaseNumber(unittest.TestCase):
    def test_courts(self):
        e = AnonymizationEngine({})
        e._extract_entities("수원지방법원 안산지원, 수원지법, 수원지방법원, 서울고등법원, 대법원, 안산지원")
        m = e.mapping
        self.assertEqual(m['수원지법'], m['수원지방법원'])
        self.assertTrue({'수원지방법원 안산지원', '서울고등법원', '대법원', '안산지원'} <= set(m))
        self.assertEqual(set(e.type_map.values()), {'court'})

    def test_case_numbers(self):
        for s in ['2024가단12345', '2023고합7', '2022다1234', '2024 나 2001234', '2020헌바123', '2024재가합10']:
            self.assertEqual(detect(f"사건 {s}호를"), {s: 'caseno'}, s)
        for s in ['2024년 5월', '2024 주 3회', '2024. 1. 5.']:
            self.assertEqual(detect(s), {}, s)

    def test_no_partial_number(self):
        from textutil import apply_replacements
        self.assertEqual(apply_replacements("2024가단1234", {'2024가단123': 'X'}), "2024가단1234")


def _hwpx(path, section, **extra):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('Contents/section0.xml', section)
        for name, data in extra.items():
            z.writestr(name.replace('__', '/').replace('_', '.'), data)


class NoLeak(unittest.TestCase):
    def test_hwpx_split_runs_preview_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            inp, out = os.path.join(d, 'in'), os.path.join(d, 'out')
            os.makedirs(inp)
            sec = ('<s xmlns:hp="u"><hp:p><hp:run><hp:t>성명: 홍</hp:t></hp:run><hp:run><hp:t>길동</hp:t></hp:run>'
                   '</hp:p><hp:p><hp:run><hp:t>홍길동에게는 2024가단123</hp:t></hp:run><hp:linesegarray/></hp:p></s>')
            _hwpx(os.path.join(inp, '2024가단123 홍길동.hwpx'), sec,
                  Preview__PrvText_txt='홍길동', Contents__content_hpf='<p><meta name="creator">아무개</meta></p>')
            res = AnonymizationEngine({}).run(inp, out)
            self.assertEqual(res['files'][0]['status'], 'ok', res['files'][0].get('error'))
            self.assertEqual(os.listdir(out), ['[사건A] 사람A.hwpx'])
            with zipfile.ZipFile(os.path.join(out, os.listdir(out)[0])) as z:
                body = ''.join(z.read(n).decode() for n in z.namelist())
            for leaked in ('홍', '길동', '아무개', '2024가단123'):
                self.assertNotIn(leaked, body)

    def test_text_only_for_hwp_and_no_original_copy(self):
        with tempfile.TemporaryDirectory() as d:
            inp, out = os.path.join(d, 'in'), os.path.join(d, 'out')
            os.makedirs(inp)
            _hwpx(os.path.join(inp, 'a.hwp'), '<s><p><t>성명: 홍길동</t></p></s>')  # hwp 확장자의 hwpx
            open(os.path.join(inp, 'bad.hwp'), 'wb').write(b'junk')
            res = AnonymizationEngine({}).run(inp, out)
            self.assertEqual([f['status'] for f in res['files']], ['ok', 'error'])
            self.assertEqual(os.listdir(out), ['a_hwp.anonymized.txt'])

    def test_folder_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, 'a.hwpx')
            _hwpx(src, '<s><p><t>성명: 홍길동</t></p></s>')
            before = open(src, 'rb').read()
            for out in (d, os.path.join(d, 'out'), os.path.dirname(d)):
                with self.assertRaises(ValueError):
                    AnonymizationEngine({}).run(d, out)
            self.assertEqual(open(src, 'rb').read(), before)

    def test_suffixes(self):
        from textutil import apply_replacements
        for s in ['홍길동에게는', '홍길동씨가', '홍길동측', '홍길동입니다', '홍길동처럼']:
            self.assertNotIn('홍길동', apply_replacements(s, {'홍길동': 'A'}))


class BoostedRules(unittest.TestCase):
    def test_rrn_variants(self):
        for s in ['9001011234567', '900101-1******', '900101-*******', '900101 - 1234567']:
            self.assertEqual(detect(f"주민번호 {s} 끝"), {s: 'rrn'}, s)
        self.assertEqual(detect("문서번호 1234567890123"), {})

    def test_unit_and_birth_and_id(self):
        self.assertIn('101동 1203호', detect("서울 서초구 서초대로 219, 101동 1203호"))
        self.assertIn('래미안아파트 101동 1203호', detect("래미안아파트 101동 1203호"))
        self.assertEqual(detect("생년월일 1990. 1. 1."), {'1990. 1. 1.': 'birth'})
        self.assertEqual(detect("여권번호 M12345678"), {'M12345678': 'idno'})
        self.assertEqual(detect("계약일 2024. 1. 5."), {})

    def test_strong_role_rare_syllables(self):
        self.assertEqual(detect("대표이사 정몽구"), {'정몽구': 'name'})
        self.assertNotIn('주장은', detect("원고 주장은 이유 없다"))


class Review(unittest.TestCase):
    def test_candidates_are_not_replaced_until_selected(self):
        with tempfile.TemporaryDirectory() as d:
            inp, out = os.path.join(d, 'in'), os.path.join(d, 'out')
            os.makedirs(inp)
            _hwpx(os.path.join(inp, 'a.hwpx'),
                  '<s><p><t>홍길동은 테헤란로 152 에서 만났다. 성명: 김철수 특이어</t></p></s>')
            e = AnonymizationEngine({})
            items = {i['word']: i for i in e.scan(inp, out)}
            self.assertFalse(items['홍길동']['checked'])
            self.assertFalse(items['테헤란로 152']['checked'])
            self.assertTrue(items['김철수']['checked'])
            self.assertFalse(os.path.exists(out))                      # 스캔만으로는 쓰지 않음
            self.assertEqual(e.describe('특이어', 'company', True)['count'], 1)
            e.select([('홍길동', 'name'), ('특이어', 'company')])      # 김철수는 해제
            e.process(out)
            body = zipfile.ZipFile(os.path.join(out, 'a.hwpx')).read('Contents/section0.xml').decode()
            self.assertIn('사람A은 테헤란로 152', body)
            self.assertIn('성명: 김철수 업체A', body)


class CaseDocuments(unittest.TestCase):
    def test_no_split_of_role(self):
        self.assertEqual(detect("고소인은 피고소인을 사기죄로"), {})

    def test_headers_and_table_cells(self):
        r = detect("피 고 인 마동훈 (830214)\n원 고 윤서준\n판사 길태현\n1\n\t고영민\n\t2022. 3. 2.")
        self.assertTrue({'마동훈', '윤서준', '길태현', '고영민'} <= set(r))

    def test_company_short_form_and_agency(self):
        e = AnonymizationEngine({}); e._extract_entities("주식회사 다온테크 대표. 다온테크는 법무법인 한결에 맡겼다")
        self.assertEqual(e.mapping['다온테크'], e.mapping['주식회사 다온테크'])
        self.assertIn('법무법인 한결', e.mapping)
        self.assertEqual(detect("대전지방검찰청 천안지청, 2024형제12345"),
                         {'대전지방검찰청 천안지청': 'agency', '2024형제12345': 'caseno'})

    def test_region_is_not_company(self):
        self.assertNotIn('마포구', [k for k, v in detect("사업장: 마포구 월드컵북로 396").items() if v == 'company'])

    def test_given_name_and_surname_forms(self):
        with tempfile.TemporaryDirectory() as d:
            inp, out = os.path.join(d, 'in'), os.path.join(d, 'out')
            os.makedirs(inp)
            _hwpx(os.path.join(inp, 'a.hwpx'),
                  '<s><p><t>피고인 마동훈</t></p><p><t>동훈 씨와 마씨는 1,000만 원을 변제하였다</t></p></s>')
            AnonymizationEngine({}).run(inp, out)
            body = zipfile.ZipFile(os.path.join(out, 'a.hwpx')).read('Contents/section0.xml').decode()
            self.assertIn('사람A 씨와 사람A는 1,000만 원', body)


if __name__ == '__main__':
    unittest.main()
