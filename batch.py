"""판결문 PDF 일괄처리기 (명령줄). 폐쇄망 PC에서 대량 처리용.

  renamekor-batch 입력폴더 출력폴더 [--workers 8] [--dpi 150]

- 문서마다 가명표를 새로 시작한다 (A, B, C …)
- 끝난 문서는 기록해 두고, 다시 실행하면 건너뛴다
- 원본 개인정보는 어떤 기록에도 남기지 않는다
"""
import argparse
import csv
import os
import shutil
import sqlite3
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import freeze_support
from pathlib import Path

import ner
import userdict
from engine import AnonymizationEngine, folder_problem

# 결과 상태. 값이 곧 결과 폴더 이름이자 확인목록의 상태 열이다.
DONE, REVIEW, SCAN, FAILED = '완료', '확인필요', '스캔본', '실패'
STATE_DIR = '_작업기록'
REPORT = '확인목록.csv'
# [수정] 저장 공간이 이보다 적으면 멈춘다.
MIN_FREE_BYTES = 2 * 1024 ** 3

_settings = {}


# ------------------------------------------------------------------ 작업 프로세스
# 작업 프로세스마다 한 번 실행. 프로세스가 여럿이라 AI 모델은 스레드 1개로 돌린다.
def _init_worker(settings: dict):
    _settings.update(settings)
    ner.THREADS = 1
    if settings['ner']:
        ner.load()


# 문서 1건 처리. [주의] 오류 메시지·기록에 원문 개인정보가 섞이지 않게 할 것
# (그래서 예상 밖 오류는 예외 종류 이름만 남긴다).
def process_one(rel: str) -> tuple:
    """(상대경로, 상태, 사유, 가린 항목 수, 걸린 초). 예외를 밖으로 던지지 않는다."""
    from readers import read_file
    from redact import ScannedPage, redact_pdf
    from rules import body_offset

    started = time.time()
    src = Path(_settings['input']) / rel
    out_root = Path(_settings['output'])

    def result(status, reason='', count=0):
        return rel, status, reason, count, time.time() - started

    try:
        for folder in (DONE, REVIEW):                      # 다시 처리할 때 이전 결과를 남기지 않는다
            (out_root / folder / rel).unlink(missing_ok=True)
        text = read_file(str(src))
        if not text.strip():
            return result(SCAN, '글자가 없는 PDF')

        engine = AnonymizationEngine({'ner': _settings['ner'],
                                      'user_include': _settings['include'],
                                      'user_exclude': _settings['exclude']})
        engine.analyze(text)
        mapping = engine.mapping

        # [수정] '확인필요'로 보내는 조건을 늘리려면 여기에 추가
        notes = []
        if not mapping:
            notes.append('탐지 0건')
        if body_offset(text) is None:
            notes.append("'주문'이 없어 당사자란을 구분하지 못함")
        status = REVIEW if notes else DONE

        target = out_root / status / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        redact_pdf(str(src), str(target), mapping, engine.header_delete, dpi=_settings['dpi'],
                   searchable=_settings.get('searchable', False))
        return result(status, ', '.join(notes), len(mapping))
    except ScannedPage as e:
        return result(SCAN, str(e))
    except RuntimeError as e:                              # 우리가 만든 오류: 쪽 번호·건수만 담겨 있다
        return result(FAILED, str(e)[:200])
    except Exception as e:                                 # 그 밖의 오류 메시지에는 본문이 섞일 수 있다
        return result(FAILED, type(e).__name__)


# ------------------------------------------------------------------ 작업 기록
# 이어하기용 SQLite 기록. 파일 크기:수정시각(stamp)이 같으면 다시 처리하지 않는다.
class State:
    def __init__(self, output: Path):
        (output / STATE_DIR).mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(output / STATE_DIR / 'state.db')
        self.db.execute('CREATE TABLE IF NOT EXISTS docs (path TEXT PRIMARY KEY, stamp TEXT, '
                        'status TEXT, reason TEXT, count INTEGER, seconds REAL)')

    def finished(self, retry_failed: bool) -> dict:
        query = 'SELECT path, stamp FROM docs' + (f" WHERE status != '{FAILED}'" if retry_failed else '')
        return dict(self.db.execute(query))

    def save(self, rel, stamp, status, reason, count, seconds):
        self.db.execute('INSERT OR REPLACE INTO docs VALUES (?,?,?,?,?,?)',
                        (rel, stamp, status, reason, count, seconds))
        self.db.commit()

    def totals(self) -> dict:
        return dict(self.db.execute('SELECT status, COUNT(*) FROM docs GROUP BY status'))

    def report(self, path: Path):
        with path.open('w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['상태', '파일', '사유', '가린 항목 수'])
            writer.writerows(self.db.execute(
                'SELECT status, path, reason, count FROM docs WHERE status != ? ORDER BY status, path', (DONE,)))


def _stamp(path: Path) -> str:
    info = path.stat()
    return f'{info.st_size}:{int(info.st_mtime)}'


def find_pdfs(root: Path):
    for folder, _, names in os.walk(root):
        for name in names:
            if name.lower().endswith('.pdf'):
                yield str((Path(folder) / name).relative_to(root))


# ------------------------------------------------------------------ 실행
# 프로세스 풀로 병렬 처리. 작업 프로세스가 죽으면(BrokenProcessPool)
# 처리 중이던 문서를 하나씩 다시 돌려 원인 문서만 실패 처리한다.
def run(settings: dict, workers: int, retry_failed=False, limit=0, say=print) -> dict:
    source, output = Path(settings['input']), Path(settings['output'])
    state = State(output)
    finished = state.finished(retry_failed)

    say('입력 폴더를 읽는 중…')
    queue = []
    for rel in sorted(find_pdfs(source)):
        stamp = _stamp(source / rel)
        if finished.get(rel) != stamp:
            queue.append((rel, stamp))
    skipped = len(finished)
    if limit:
        queue = queue[:limit]
    total = len(queue)
    say(f'처리할 문서 {total:,}건 (이미 끝난 기록 {skipped:,}건), 동시 처리 {workers}개')

    queue.reverse()
    suspects = []          # 작업 프로세스가 죽었을 때 처리 중이던 문서: 하나씩 다시 돌려 범인을 가린다
    done_count, started, last_shown = 0, time.time(), 0.0

    def record(item, outcome):
        nonlocal done_count
        state.save(outcome[0], item[1], *outcome[1:])
        done_count += 1

    def new_pool(size):
        return ProcessPoolExecutor(max_workers=size, initializer=_init_worker, initargs=(settings,))

    pool, running = new_pool(workers), {}
    try:
        while queue or suspects or running:
            if shutil.disk_usage(output).free < MIN_FREE_BYTES:
                say('저장 공간이 2GB 아래로 남아 멈춥니다. 공간을 확보한 뒤 다시 실행하세요.')
                break
            alone = bool(suspects)
            source_list, window = (suspects, 1) if alone else (queue, workers * 2)
            while source_list and len(running) < window:
                item = source_list.pop()
                running[pool.submit(process_one, item[0])] = item

            completed, _ = wait(running, timeout=5, return_when=FIRST_COMPLETED)
            broken = []
            for future in completed:
                item = running.pop(future)
                try:
                    record(item, future.result())
                except BrokenProcessPool:
                    broken.append(item)
            if broken:
                broken += running.values()
                running.clear()
                pool.shutdown(wait=False, cancel_futures=True)
                if alone:                       # 혼자 돌려도 죽었으면 그 문서가 원인
                    for item in broken:
                        record(item, (item[0], FAILED, '처리 중 프로그램이 비정상 종료', 0, 0.0))
                else:
                    suspects += broken
                pool = new_pool(workers)

            if time.time() - last_shown >= 10 and done_count:
                last_shown = time.time()
                rate = done_count / (last_shown - started)
                left = (total - done_count) / rate
                counts = ' '.join(f'{k} {v:,}' for k, v in sorted(state.totals().items()))
                say(f'{done_count:,}/{total:,}  초당 {rate:.1f}건  남은 시간 약 {left / 3600:.1f}시간 | {counts}')
    except KeyboardInterrupt:
        say('중단합니다. 다시 실행하면 이어서 처리합니다.')
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        state.report(output / REPORT)

    totals = state.totals()
    say('결과: ' + ', '.join(f'{k} {v:,}건' for k, v in sorted(totals.items())))
    say(f'확인할 문서 목록: {output / REPORT}')
    state.db.close()
    return totals


# [수정] 명령줄 옵션 추가: add_argument → settings → process_one 순으로 연결. 일괄처리_사용법.txt 도 갱신.
def main(argv=None) -> int:
    default_workers = max(1, (os.cpu_count() or 2) // 2)
    parser = argparse.ArgumentParser(prog='renamekor-batch', description='판결문 PDF 일괄 비실명 처리')
    parser.add_argument('input', help='PDF가 있는 폴더 (하위 폴더 포함)')
    parser.add_argument('output', help='결과 폴더 (입력 폴더 바깥)')
    parser.add_argument('--workers', type=int, default=default_workers, help=f'동시 처리 수 (기본 {default_workers})')
    parser.add_argument('--dpi', type=int, default=150, help='결과 PDF 해상도 (기본 150, 높을수록 크고 선명)')
    parser.add_argument('--searchable', action='store_true', help='글자를 검색·복사할 수 있는 PDF로 만들기')
    parser.add_argument('--limit', type=int, default=0, help='이번에 처리할 최대 건수 (시험용)')
    parser.add_argument('--retry-failed', action='store_true', help='실패한 문서를 다시 처리')
    parser.add_argument('--no-ner', action='store_true', help='AI 이름 인식 끄기')
    parser.add_argument('--userdict', help='사용자 사전 JSON 파일')
    args = parser.parse_args(argv)

    if not Path(args.input).is_dir():
        parser.error(f'입력 폴더가 없습니다: {args.input}')
    problem = folder_problem(args.input, args.output)
    if problem:
        parser.error(problem)
    if args.userdict:
        if not Path(args.userdict).is_file():
            parser.error(f'사용자 사전이 없습니다: {args.userdict}')
        userdict.PATH = Path(args.userdict)
    if not args.no_ner and not ner.available():
        parser.error(f'이름 인식 모델이 없습니다: {ner.MODEL_DIR}  (없이 돌리려면 --no-ner)')

    words = userdict.load() if args.userdict else {'include': [], 'exclude': []}
    settings = {'input': str(Path(args.input).resolve()), 'output': str(Path(args.output).resolve()),
                'dpi': args.dpi, 'searchable': args.searchable, 'ner': not args.no_ner,
                'include': words['include'], 'exclude': words['exclude']}
    totals = run(settings, max(1, args.workers), args.retry_failed, args.limit)
    return 1 if totals.get(FAILED) else 0


if __name__ == '__main__':
    freeze_support()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors='replace', line_buffering=True)
    sys.exit(main())
