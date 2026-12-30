"""한국어 개체명 인식(NER). 내 PC에서만 돌며 문서를 밖으로 보내지 않는다.

모델: Leo97/KoELECTRA-small-v3-modu-ner 를 ONNX로 변환한 것 (models/ner/).
정규식이 놓치는 '라벨 없는 이름'과 업체명을 보태는 용도이며, 정규식을 대신하지 않는다.
"""
import json
from functools import lru_cache
from pathlib import Path

MODEL_DIR = Path(__file__).parent / 'models' / 'ner'
FILES = ('model.onnx', 'tokenizer.json', 'config.json')

WINDOW = 300    # 한 번에 읽는 글자 수. 글자당 토큰이 1개를 넘지 않아 모델 한도(512) 안에 든다
STRIDE = 200    # 창을 겹쳐서, 경계에 걸린 이름도 온전히 한 번은 보게 한다
THREADS = 0     # 0은 자동. 여러 프로세스로 돌릴 때는 1로 둔다


# 모델 파일 3개가 모두 있어야 사용 가능. models/ 는 git에 없으므로 따로 복사해야 한다.
def available() -> bool:
    return all((MODEL_DIR / name).exists() for name in FILES)


# 처음 한 번만 읽고 재사용한다.
@lru_cache(maxsize=1)
def _load():
    if not available():
        raise RuntimeError(f"이름 인식 모델이 없습니다: {MODEL_DIR}")
    import onnxruntime
    from tokenizers import Tokenizer

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = THREADS
    session = onnxruntime.InferenceSession(str(MODEL_DIR / 'model.onnx'), options,
                                           providers=['CPUExecutionProvider'])
    tokenizer = Tokenizer.from_file(str(MODEL_DIR / 'tokenizer.json'))
    config = json.loads((MODEL_DIR / 'config.json').read_text(encoding='utf-8'))
    labels = {int(k): v for k, v in config['id2label'].items()}
    return session, tokenizer, labels


def load():
    """모델을 미리 읽는다. 실패하면 예외."""
    _load()


# 글 한 조각을 모델에 넣고 B-/I- 표시를 이어 붙여 [종류, 시작, 끝]을 만든다.
def _window_entities(chunk: str):
    import numpy as np

    session, tokenizer, labels = _load()
    enc = tokenizer.encode(chunk)
    ids = np.array([enc.ids], dtype=np.int64)
    logits = session.run(None, {'input_ids': ids, 'attention_mask': np.ones_like(ids),
                                'token_type_ids': np.zeros_like(ids)})[0][0]
    found = []   # [kind, start, end]
    previous = None
    for index, (start, end) in zip(logits.argmax(-1), enc.offsets):
        label = labels[int(index)]
        if start == end or label == 'O':
            previous = None
            continue
        prefix, kind = label.split('-', 1)
        if previous == kind and prefix == 'I':
            found[-1][2] = end
        else:
            found.append([kind, start, end])
        previous = kind
    return found


# 긴 글은 WINDOW 글자씩 STRIDE 만큼 옮기며 겹쳐 읽는다.
def find_entities(text: str):
    """[(종류, 원문 그대로의 글자)]. 종류: 'PS' 사람, 'OG' 기관, 'LC' 장소 등."""
    flat = text.replace('\n', ' ').replace('\r', ' ')   # 길이를 바꾸지 않아 위치가 유지된다
    spans = set()
    for offset in range(0, max(len(flat), 1), STRIDE):
        chunk = flat[offset:offset + WINDOW]
        if chunk.strip():
            for kind, start, end in _window_entities(chunk):
                # 창 가장자리에서 잘린 조각은 버린다 (겹친 이웃 창에서 온전히 잡힌다)
                if (start == 0 and offset > 0) or (end == len(chunk) and offset + WINDOW < len(flat)):
                    continue
                spans.add((offset + start, offset + end, kind))
        if offset + WINDOW >= len(flat):
            break

    # 겹치는 창에서 나온 부분 문자열은 긴 것만 남긴다
    kept = []
    for start, end, kind in sorted(spans, key=lambda s: (s[0], -s[1])):
        if kept and start >= kept[-1][0] and end <= kept[-1][1]:
            continue
        kept.append((start, end, kind))
    return [(kind, text[start:end].strip()) for start, end, kind in kept]
