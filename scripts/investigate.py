"""Run one literature search per research question, alternating between branches."""
import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from data_model import TRACE_LEVELS, read_json, write_json
from trace_search import discover, fetch, identifier


def schedule(plan):
    """Round-robin scheduling. Each question receives an independent discovery budget."""
    queues = defaultdict(list)
    keys = set()
    for question in plan['questions']:
        branch = question['branch'].strip()
        label = question['question'].strip()
        if not isinstance(question.get('queries'), list) or not isinstance(question.get('anchors', []), list):
            raise ValueError('检索词和优先起点分别使用数组')
        queries = list(dict.fromkeys(' '.join(s.casefold().split()) for s in question['queries'] if s.strip()))
        seed = identifier(question['seed'])
        anchors = list(dict.fromkeys(identifier(a) for a in question.get('anchors', [])))
        intensity = question.get('intensity', plan.get('intensity', 'deep'))
        if not branch or not label or not queries or intensity not in TRACE_LEVELS:
            raise ValueError('请逐项提供分支、研究问题、公开起点和检索词')
        if len(anchors) > TRACE_LEVELS[intensity]['width']:
            raise ValueError('优先展开的论文过多，请按问题分开检索')
        task = dict(seed=seed, queries=queries, anchors=anchors, intensity=intensity)
        # Renaming a question or reordering identical queries is not a new search.
        spec = dict(task, queries=sorted(queries), anchors=sorted(anchors))
        key = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:24]
        if key in keys:
            raise ValueError('检索内容重复，请合并相同任务或更换起点和检索词')
        keys.add(key)
        queues[branch].append(dict(task, key=key, question=label, branch=branch))
    if not keys:
        raise ValueError('至少需要一个检索问题')
    for i in range(max(map(len, queues.values()))):
        for queue in queues.values():
            if i < len(queue):
                yield queue[i]


def run(plan, output, get=fetch, limit=None, retry_incomplete=False):
    """Persist completed searches individually, including any network gaps."""
    if limit is not None and limit < 1:
        raise ValueError('任务数必须为正')
    tasks = list(schedule(plan))
    # A failing branch must not indefinitely starve never-run questions under --limit.
    if retry_incomplete and limit is not None:
        tasks.sort(key=lambda task: (output / (task['key'] + '.json')).exists())
    completed = 0
    summary = []
    for task in tasks:
        path = output / (task['key'] + '.json')
        entry = dict(task, status='queued')
        result = None
        if path.exists():
            result = read_json(path)
            if result.get('key') != task['key']:
                raise ValueError('检索缓存不匹配')
        if (result is None or (retry_incomplete and result.get('gaps'))) and (
                limit is None or completed < limit):
            if result is not None:
                archive = output / 'history' / task['key']
                attempt = len(list(archive.glob('*.json'))) + 1
                while (archive / f'{attempt}.json').exists():
                    attempt += 1
                write_json(archive / f'{attempt}.json', result)
            result = discover({'doi': task['seed']} if not task['seed'].startswith('W')
                              else {'openalex_id': task['seed']}, get=get, queries=task['queries'],
                              anchors=task['anchors'], intensity=task['intensity'])
            result.update(key=task['key'])
            write_json(path, result)
            completed += 1
        if result is None:
            summary.append(entry)
            continue
        entry.update(status='incomplete' if result.get('gaps') else 'awaiting_review',
                     gaps=result.get('gaps', []), summary=result.get('summary', {}), file=path.name)
        summary.append(entry)
    write_json(output / 'queue.json', summary)
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('plan', type=Path)
    p.add_argument('--output-dir', type=Path, required=True)
    p.add_argument('--limit', type=int, help='Maximum new questions in this invocation')
    p.add_argument('--retry-incomplete', action='store_true', help='Archive and retry searches with gaps')
    a = p.parse_args()
    try:
        result = run(read_json(a.plan), a.output_dir, limit=a.limit, retry_incomplete=a.retry_incomplete)
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        p.exit(1, f'检索中断，已完成的任务可以复用。{exc}\n')
    print(f"检索问题 {len(result)} 项，待执行 {sum(r['status']=='queued' for r in result)} 项。候选仍需核对原文。")


if __name__ == '__main__':
    main()
