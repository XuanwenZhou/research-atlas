"""Check literature coverage separately from schema validation. Never infer paper content."""
import argparse
import hashlib
import json
from copy import deepcopy
from pathlib import Path

from data_model import primary_text, read_json, validate, write_json

FIELDS = ('primary_group', 'group_ids', 'classification_basis')
ACTIONS = {'included', 'excluded', 'pending'}


def required(row, *keys):
    if any(not isinstance(row.get(k), str) or not row[k].strip() for k in keys):
        raise ValueError('请补充 ' + '、'.join(keys))


def key(mid):
    return hashlib.sha256(mid.encode()).hexdigest()[:16]


def blind(data, reverse=False):
    """Stable pseudonyms let two readers compare judgments without seeing group labels."""
    rows = [dict(key=key(m['id']), **{k: m.get(k) for k in
                 ('problem', 'mechanism', 'contributions', 'limitations')}) for m in data['methods']]
    return sorted(rows, key=lambda row: row['key'], reverse=reverse)


def classification(data):
    return {m['id']: {k: m[k] for k in FIELDS if k in m} for m in data['methods']}


def fingerprint(data):
    raw = json.dumps([data['groups'], classification(data)], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def assess(branch, methods):
    required(branch, 'name', 'source')
    expected = branch['expected']
    decisions = branch['baselines']
    if not isinstance(expected, list) or not isinstance(decisions, list):
        raise ValueError('对照名单和判断应为列表')
    names = [d['name'] for d in decisions]
    if not expected:
        required(branch, 'no_comparisons')
    if len(names) != len(set(names)) or sorted(expected) != sorted(names):
        raise ValueError('实验对照清单存在遗漏或重复 ' + branch['name'])
    pending = []
    for row in decisions:
        required(row, 'name', 'reason')
        action = row['decision']
        if action not in ACTIONS:
            raise ValueError('未知的实验对照处理方式')
        if action == 'included':
            m = methods.get(row.get('method_id'))
            if not m or not any(primary_text(e) and e.get('field') == 'mechanism'
                                for e in m.get('evidence', [])):
                raise ValueError('已收录对照须指向有原文依据的方法 ' + row['name'])
        if action == 'pending':
            pending.append(row['name'])
    seen = set()
    quiet = 0
    if not isinstance(branch.get('rounds'), list) or not branch['rounds']:
        raise ValueError('请记录实际补查或受阻的检索')
    for r in branch['rounds']:
        required(r, 'query', 'source', 'finding')
        if type(r.get('changed')) is not bool or type(r.get('blocked')) is not bool:
            raise ValueError('须明确本次补查是否改变判断，是否受阻')
        signature = tuple(' '.join(r[k].casefold().split()) for k in ('query', 'source'))
        if r['blocked'] or r['changed']:
            quiet = 0
        elif signature not in seen:
            quiet += 1
        if not r['blocked']:
            seen.add(signature)
    gaps = branch.get('gaps', [])
    if not isinstance(gaps, list) or any(not isinstance(g, str) or not g.strip() for g in gaps):
        raise ValueError('待查线索应为文本数组')
    checks = branch.get('checks', {})
    if (not isinstance(checks, dict) or set(checks) != {'prior', 'parallel', 'followup'}
            or any(type(v) is not bool for v in checks.values())):
        raise ValueError('请说明前作、平行路线和后续是否已核对')
    settled = quiet >= 2 and not (pending or gaps) and all(checks.values())
    if not settled:
        required(branch, 'next')
    return dict(name=branch['name'], compared=len(names), pending=pending,
                quiet=quiet, settled=settled, next='' if settled else branch['next'])


def audit(previous, data, record):
    """Compare the whole collection. A disagreement requires a concrete explanation."""
    methods = {m['id']: m for m in data['methods']}
    groups = {g['id']: g for g in data['groups']}
    old = classification(previous)
    now = classification(data)
    if old.keys() - now.keys():
        raise ValueError('复审缺少既有方法')
    moved = sorted(i for i in old if old[i]['primary_group'] != now[i]['primary_group'])
    changed = previous['groups'] != data['groups'] or any(old[i] != now[i] for i in old)
    tax = record['taxonomy']
    required(tax, 'criterion', 'reason', 'counterexample')
    if tax['decision'] != ('revise' if changed else 'keep'):
        raise ValueError('复审决定与实际分类变化不一致')
    expected = {key(i): i for i in methods}
    disagreements = set()
    for field in (('independent', 'reordered') if changed else ('independent',)):
        result = tax[field]
        if set(result) != set(expected) or not set(result.values()) <= groups.keys():
            raise ValueError('独立分类须覆盖全库，且对应有效分支')
        disagreements.update(i for k, i in expected.items() if result[k] != now[i]['primary_group'])
    reasons = tax.get('exceptions', {})
    for mid in disagreements:
        required(reasons, mid)
    if changed:
        required(tax, 'tradeoff')
        checks = tax['holdout']
        if (not isinstance(checks, list) or not checks or not set(checks) <= old.keys()
                or len(checks) != len(set(checks))):
            raise ValueError('请用未参与拟定规则的旧方法检验新分类')
        earlier = {mid for r in previous['metadata'].get('study_rounds', []) if not r.get('restored')
                   for mid in r.get('assessment', {}).get('moved', [])}
        prior = {m['id']: m.get('evidence', []) for m in previous['methods']}
        for mid in moved:
            required(tax['moves'], mid)
            evidence = [e for e in methods[mid].get('evidence', []) if primary_text(e)]
            if not evidence:
                raise ValueError('改动归属需要原文依据 ' + mid)
            if mid in earlier:
                known = {(e.get('url'), e.get('locator')) for e in prior[mid] if primary_text(e)}
                if not any((e.get('url'), e.get('locator')) not in known for e in evidence):
                    raise ValueError('重复调整归属需要补充此前遗漏的原文位置 ' + mid)
        for gid, g in groups.items():
            if any(gid not in methods[i]['group_ids'] for i in g.get('representative_method_ids', [])):
                raise ValueError('调整后代表作不在对应分类 ' + gid)
    branches = [assess(b, methods) for b in record['branches']]
    if not branches or len({b['name'] for b in branches}) != len(branches):
        raise ValueError('至少需要一条独立分支记录，分支名不能重复')
    return dict(previous=fingerprint(previous), current=fingerprint(data), moved=moved,
                disagreements=sorted(disagreements), checked=len(now), branches=branches)


def restore(previous, current, placements):
    """Restore taxonomy only. Explicitly rehome new methods from removed groups."""
    data = deepcopy(current)
    if validate(previous)['errors'] or validate(data)['errors']:
        raise ValueError('请先校验项目')
    latest = data['metadata']['study_rounds'][-1]
    summary = latest['assessment']
    if latest['audit']['taxonomy']['decision'] != 'revise':
        raise ValueError('最近一批沿用原分类，无需回退')
    if (latest.get('restored') or fingerprint(previous) != summary['previous']
            or fingerprint(current) != summary['current']):
        raise ValueError('与最近批次的分类快照不符，请核对版本')
    old = classification(previous)
    data['groups'] = deepcopy(previous['groups'])
    valid = {g['id'] for g in data['groups']}
    needed = {m['id'] for m in data['methods'] if m['id'] not in old and set(m['group_ids']) - valid}
    if set(placements) != needed:
        raise ValueError('请逐项指定新增方法在旧分类中的位置 ' + str(sorted(needed)))
    for m in data['methods']:
        mid = m['id']
        if mid in old:
            for k in FIELDS:
                m.pop(k, None)
            m.update(deepcopy(old[mid]))
        elif mid in needed:
            row = placements[mid]
            required(row, 'primary_group', 'classification_basis')
            m.update(primary_group=row['primary_group'], group_ids=[row['primary_group']],
                     classification_basis=row['classification_basis'])
    # Keep the round for provenance, without showing superseded findings on the map.
    latest['restored'] = True
    latest['archived_groups'] = {g['id']: g['name'] for g in current['groups']}
    data['metadata'].setdefault('change_log', []).append(
        dict(action='restore_taxonomy', batch=latest['id'], placements=deepcopy(placements)))
    if validate(data)['errors']:
        raise ValueError('回退后项目引用失效，请检查分类映射')
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='mode', required=True)
    b = sub.add_parser('blind')
    b.add_argument('project', type=Path)
    b.add_argument('--batch', type=Path)
    b.add_argument('--reverse', action='store_true')
    r = sub.add_parser('restore')
    r.add_argument('previous', type=Path)
    r.add_argument('current', type=Path)
    r.add_argument('--placements', type=Path)
    for cmd in (b, r):
        cmd.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    try:
        if args.output.exists():
            raise ValueError('请使用新的输出文件')
        if args.mode == 'blind':
            d = read_json(args.project)
            if args.batch:
                from extend_atlas import extend
                batch = read_json(args.batch)
                batch.pop('audit', None)
                d = extend(d, batch, preview=True)
            result = blind(d, args.reverse)
        else:
            result = restore(read_json(args.previous), read_json(args.current),
                             read_json(args.placements) if args.placements else {})
        write_json(args.output, result)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        p.exit(1, f'未能完成复审操作。{exc}\n')


if __name__ == '__main__':
    main()
