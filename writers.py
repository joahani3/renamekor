"""File writers: apply anonymization replacements to output files.

원칙: 익명화하지 못한 원본은 출력 폴더에 절대 쓰지 않는다.
  - HWPX: 내용을 치환한 새 파일
  - PDF / HWP: 원본을 복사하지 않고 익명화한 텍스트본만 생성
"""
import base64
import os
import zipfile
from pathlib import Path, PurePath

from lxml import etree

from readers import read_pdf, read_hwp, read_hwpx
from textutil import apply_replacements, count_occurrences, find_spans

# 1x1 흰색 PNG (본문 미리보기 이미지 대체용)
_BLANK_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==')
_META_NAMES = {'creator', 'lastsaveby', 'subject', 'description', 'keyword', 'title'}


# ─────────────────────────────────────────────
# 출력 경로
# ─────────────────────────────────────────────
def output_name(rel: str, mapping: dict) -> str:
    """폴더·파일 이름에 들어 있는 개인정보도 치환한다. PDF/HWP는 텍스트본 이름."""
    p = PurePath(rel)
    parts = [apply_replacements(x, mapping) for x in p.parts[:-1]]
    stem = apply_replacements(p.stem, mapping)
    ext = p.suffix.lower()
    if ext == '.hwpx':
        name = stem + p.suffix
    else:
        name = f"{stem}_{ext[1:]}.anonymized.txt"
    return str(PurePath(*parts, name))


def plan_outputs(rels: list, mapping: dict) -> dict:
    """입력 상대경로 → 출력 상대경로. 치환 후 이름이 같아지면 번호를 붙인다."""
    plan, used = {}, set()
    for rel in rels:
        out = output_name(rel, mapping)
        base, n = PurePath(out), 2
        while out.lower() in used:
            head, dot, tail = base.name.partition('.')
            out = str(base.with_name(f"{head}({n}){dot}{tail}"))
            n += 1
        used.add(out.lower())
        plan[rel] = out
    return plan


# ─────────────────────────────────────────────
# HWPX
# ─────────────────────────────────────────────
def _local(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ''


def _paragraph_segments(p):
    """문단의 글자 조각 [(요소, 'text'|'tail'|None, 문자열)]. 중첩 문단(표 안)은 제외."""
    segs = []

    def walk_t(t):
        segs.append((t, 'text', t.text or ''))
        for c in t:
            tag = _local(c)
            virtual = {'tab': '\t', 'lineBreak': '\n', 'nbSpace': ' ', 'fwSpace': ' '}.get(tag)
            if virtual:
                segs.append((None, None, virtual))
            segs.append((c, 'tail', c.tail or ''))

    def walk(el):
        for c in el:
            tag = _local(c)
            if tag == 't':
                walk_t(c)
            elif tag != 'p':
                walk(c)

    walk(p)
    return segs


def _replace_paragraph(p, mapping, done: set) -> bool:
    """서식 때문에 여러 조각으로 나뉜 단어도 치환한다."""
    segs = _paragraph_segments(p)
    for el, attr, _ in segs:
        if el is not None:
            done.add((el, attr))
    spans = find_spans(''.join(s for _, _, s in segs), mapping)
    if not spans:
        return False
    pos = 0
    for el, attr, s in segs:
        start, end = pos, pos + len(s)
        pos = end
        if el is None or not s:
            continue
        out, cur = [], start
        for a, b, anon in spans:
            if b <= start or a >= end:
                continue
            if a >= start:                      # 단어가 시작하는 조각에 가명을 넣는다
                out.append(s[cur - start:a - start])
                out.append(anon)
            cur = min(b, end)
        out.append(s[cur - start:])
        setattr(el, attr, ''.join(out))
    # 글자 수가 달라졌으므로 줄 배치 캐시 삭제 (한글이 열 때 다시 계산)
    for c in list(p):
        if _local(c) == 'linesegarray':
            p.remove(c)
    return True


def _rewrite_xml(data: bytes, mapping: dict, is_meta: bool) -> bytes:
    root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, huge_tree=True))
    done, changed = set(), False

    if is_meta:  # 작성자·제목 등 문서 정보는 비운다
        for el in root.iter():
            tag = _local(el)
            key = (el.get('name') or '') if tag == 'meta' else tag
            if key.lower() in _META_NAMES:
                if el.text:
                    el.text, changed = '', True
                if tag == 'meta' and el.get('content') not in (None, 'text'):
                    el.set('content', '')
                    changed = True

    for el in root.iter():
        if _local(el) == 'p':
            changed |= _replace_paragraph(el, mapping, done)

    # 문단 밖의 글자·속성 (메모, 필드 값 등)
    for el in root.iter():
        for attr in ('text', 'tail'):
            val = getattr(el, attr)
            if val and (el, attr) not in done and (attr == 'tail' or isinstance(el.tag, str)):
                new = apply_replacements(val, mapping)
                if new != val:
                    setattr(el, attr, new)
                    changed = True
        if isinstance(el.tag, str):
            for k, v in el.attrib.items():
                new = apply_replacements(v, mapping)
                if new != v:
                    el.set(k, new)
                    changed = True

    if not changed:
        return data
    tree = root.getroottree()
    return etree.tostring(tree, encoding='UTF-8', xml_declaration=True,
                          standalone=tree.docinfo.standalone)


def write_hwpx(src_path: str, out_path: str, mapping: dict):
    tmp = out_path + '.tmp'
    try:
        with zipfile.ZipFile(src_path, 'r') as zin:
            with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    name = item.filename.lower()
                    if name.startswith('preview/'):   # 본문 원문이 그대로 든 미리보기
                        data = _BLANK_PNG if name.endswith('.png') else b''
                    elif name.endswith(('.xml', '.hpf', '.rdf')):
                        data = _rewrite_xml(data, mapping, name.endswith('.hpf'))
                    zout.writestr(item, data)
        # 검증: 원문이 남아 있으면 출력하지 않는다
        text = read_hwpx(tmp)
        left = sum(1 for o in mapping if count_occurrences(text, o))
        if left:
            raise RuntimeError(f"치환되지 않은 항목 {left}개가 남아 출력하지 않았습니다.")
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ─────────────────────────────────────────────
# PDF / HWP → 텍스트본
# ─────────────────────────────────────────────
def write_text(src_path: str, out_path: str, mapping: dict):
    reader = read_pdf if Path(src_path).suffix.lower() == '.pdf' else read_hwp
    text = reader(src_path)
    if not text.strip():
        raise RuntimeError("추출할 글자가 없습니다(스캔 이미지 등). 출력하지 않았습니다.")
    Path(out_path).write_text(apply_replacements(text, mapping), encoding='utf-8')


def write_file(src_path: str, out_path: str, mapping: dict):
    """익명화한 결과를 out_path(plan_outputs 로 정한 경로)에 쓴다."""
    src, out = Path(src_path), Path(out_path)
    if out.exists() and os.path.samefile(src, out):
        raise RuntimeError("출력 파일이 원본과 같습니다. 출력 폴더를 바꿔주세요.")
    out.parent.mkdir(parents=True, exist_ok=True)

    ext = src.suffix.lower()
    if ext == '.hwpx':
        write_hwpx(src_path, out_path, mapping)
    elif ext in ('.pdf', '.hwp'):
        write_text(src_path, out_path, mapping)
    else:
        raise ValueError(f"지원하지 않는 형식: {ext}")
