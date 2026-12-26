"""사용자 사전: 항상 치환할 단어(include)와 치환에서 제외할 단어(exclude)."""
import json
from pathlib import Path

PATH = Path.home() / ".renamekor" / "userdict.json"
TYPES = ['name', 'company', 'address', 'phone', 'email', 'account', 'bizno', 'car', 'rrn', 'court', 'caseno', 'birth', 'idno', 'agency']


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
