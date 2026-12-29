"""Extract a track from an existing project. For one paper without an atlas, use start_trace.py."""
import argparse
from collections import defaultdict, deque
from pathlib import Path

from data_model import read_json, validate, verified_technical, write_json


def trace(data, target, *, parallel=(), depth=None, name=None, scope=None):
    """Walk ancestors and descendants separately. Do not cross into siblings."""
    methods = {m['id']: m for m in data['methods']}
    if target not in methods or set(parallel) - methods.keys():
        raise ValueError('目标或平行方法不在项目中')
    if depth is not None and depth < 1:
        raise ValueError('追溯层数须为正整数')
    edges = [e for e in data['edges'] if verified_technical(e)]
    members = {target, *parallel}
    for src, dst in [('source', 'target'), ('target', 'source')]:
        adjacent = defaultdict(list)
        for edge in edges:
            adjacent[edge[src]].append(edge[dst])
        seen = {target}
        queue = deque([(target, 0)])
        while queue:
            node, distance = queue.popleft()
            if depth is not None and distance >= depth:
                continue
            for other in adjacent[node]:
                if other not in seen:
                    seen.add(other)
                    queue.append((other, distance + 1))
        members.update(seen)
    return dict(id='trace-' + target, name=name or methods[target]['name'] + ' · 论文回溯',
                definition=scope or '仅展示项目中已有原文支持的技术关系。独立路线可以并列阅读。',
                target_method_id=target, method_ids=[m for m in methods if m in members],
                global_edge_ids=[e['id'] for e in edges if {e['source'], e['target']} <= members])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--method')
    choice.add_argument('--paper', help='Project paper ID, for papers with one method')
    parser.add_argument('--parallel', action='append', default=[], help='Additional method ID, repeatable')
    parser.add_argument('--depth', type=int)
    parser.add_argument('--name')
    parser.add_argument('--scope')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        data = read_json(args.input)
        if validate(data)['errors']:
            raise ValueError('请先用 validate_data.py 修正输入项目')
        if args.output.exists() or args.input.resolve() == args.output.resolve():
            raise ValueError('请为新项目选择未使用的输出路径')
        target = args.method
        if args.paper:
            ids = [m['id'] for m in data['methods'] if args.paper in m['paper_ids']]
            if len(ids) != 1:
                raise ValueError('论文未收录或有多个方法，请指定 --method。候选为 ' + ', '.join(ids))
            target = ids[0]
        track = trace(data, target, parallel=args.parallel, depth=args.depth,
                      name=args.name, scope=args.scope)
        if any(t['id'] == track['id'] for t in data['research_tracks']):
            raise ValueError('该专题已存在，请先核对已有专题中的人工补充')
        data['research_tracks'].append(track)
        if validate(data)['errors']:
            raise ValueError('专题引用无效')
        write_json(args.output, data)
        print(f"{track['name']}  {len(track['method_ids'])} 个方法，{len(track['global_edge_ids'])} 条有据关系")
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
