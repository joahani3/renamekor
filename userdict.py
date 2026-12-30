"""사용자 사전: 항상 치환할 단어(include)와 치환에서 제외할 단어(exclude)."""
import json
from pathlib import Path

PATH = Path.home() / ".renamekor" / "userdict.json"
# [수정] 새 항목 유형을 추가하면 여기와 app.TYPE_LABELS 에 함께 넣는다. 빠지면 사전에서 조용히 무시된다.
TYPES = ['name', 'company', 'address', 'phone', 'email', 'account', 'bizno', 'car', 'rrn', 'birth', 'idno', 'stamp']


# 파일이 없거나 깨졌으면 빈 사전
def load() -> dict:
    try:
        d = json.loads(PATH.read_text(encoding='utf-8'))
    except Exception:
        d = {}
    return {
        'include': [x for x in d.get('include', []) if x.get('word') and x.get('type') in TYPES],
        'exclude': [w for w in d.get('exclude', []) if w],
    }


def save(data: dict):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
