"""Apply one reviewed literature batch to a copy of an atlas, without network access."""
import argparse
from copy import deepcopy
from pathlib import Path

from data_model import (duplicate_candidates, primary_text, read_json, validate,
                        support_evidence, verified_technical, write_json)
from trace_paper import trace
from review_atlas import audit
from review_relations import review


def update_tracks(data, focus, original):
    """Refresh only managed traces. Preserve manually curated tracks and parallel readings."""
    meta = data['metadata']
    managed = {t['target_method_id']: t for t in data['research_tracks'] if t.get('atlas_trace')}
    if original:
        target = meta.pop('target_method_id')
        managed[target] = dict(parallel=original, reference_checks={
            p['id']: p['seed_reference'] for p in data['papers'] if p.get('seed_reference') is not None})
        if 'trace_intensity' in meta:
            managed[target]['intensity'] = meta.pop('trace_intensity')
    names = {m['id']: m['name'] for m in data['methods']}
    for spec in focus:
        mid = spec['method_id']
        if mid not in names:
            raise ValueError('回溯起点不在项目中 ' + mid)
        t = managed.setdefault(mid, {})
        for field in ('name', 'definition', 'intensity'):
            if field in spec:
                t[field] = spec[field]
        if 'parallel' in spec:
            if not isinstance(spec['parallel'], list):
                raise ValueError('并列工作请用方法 ID 数组')
            t['parallel'] = list(dict.fromkeys(t.get('parallel', []) + spec['parallel']))
        checks = t.setdefault('reference_checks', {})
        for pid, value in spec.get('reference_checks', {}).items():
            if pid in checks and checks[pid] != value:
                raise ValueError('书目核对结果冲突，请先核对版本 ' + pid)
            checks[pid] = value
    for target, t in managed.items():
        if not t.get('atlas_trace'):
            t.update(id='atlas-' + target, atlas_trace=True)
            data['research_tracks'].append(t)
        route = trace(data, target, name=t.get('name') or names[target], scope=t.get('definition'),
                      parallel=t.get('parallel', []))
        t.update({k: v for k, v in route.items() if k != 'id'})


def extend(project, batch, *, preview=False):
    """Batch rows are read and classified by the researcher, never inferred from titles."""
    if validate(project)['errors']:
        raise ValueError('请先校验原项目')
    data = deepcopy(project)
    batch = deepcopy(batch)
    if not batch.get('search') or not batch.get('inputs') or not batch.get('review'):
        raise ValueError('请记录本轮输入、实际检索范围和分支判断')
    if set(batch) - {'id', 'date', 'search', 'inputs', 'review', 'groups', 'methods', 'papers',
                     'edges', 'supporting_relations', 'focus', 'edits', 'unresolved', 'domain', 'description',
                     'coverage_limitations', 'version', 'audit'}:
        raise ValueError('无法识别的批次字段，请核对格式')
    meta = data['metadata']
    rounds = meta.setdefault('study_rounds', [])
    if any(r['id'] == batch['id'] for r in rounds):
        raise ValueError('该批已处理，请使用最新项目继续')
    if meta.get('search_cutoff') and batch['date'] < meta['search_cutoff']:
        raise ValueError('本轮日期早于上轮检索日期')
    original = [m['id'] for m in data['methods']] if 'target_method_id' in meta else []
    if original:
        # A standalone title would otherwise remain on the browser tab after promotion.
        meta.setdefault('original_scope', {k: meta[k] for k in ('domain', 'title', 'description',
                                             'coverage_limitations', 'target_method_id') if k in meta})
        if 'domain' in batch:
            meta.pop('title', None)
    additions = {}
    for table in ('papers', 'methods', 'groups', 'edges'):
        rows = batch.get(table, [])
        additions[table] = [row['id'] for row in rows]
        data[table].extend(rows)
    if batch.get('supporting_relations') or 'supporting_relations' in data:
        support = batch.get('supporting_relations', [])
        additions['supporting_relations'] = [row['id'] for row in support]
        data.setdefault('supporting_relations', []).extend(support)
    new_papers = set(additions['papers'])
    for change in batch.get('edits', []):
        table = change['table']
        before, after = change['before'], change['after']
        if (table not in additions or 'id' in after or not after or set(before) != set(after)
                or (table in ('edges', 'supporting_relations') and {'source', 'target'} & after.keys())
                or change['id'] in additions[table]):
            raise ValueError('修改须逐字段列明旧值与新值，保留原 ID')
        row = next((x for x in data[table] if x['id'] == change['id']), None)
        if row is None or any(row.get(k) != v for k, v in before.items()):
            raise ValueError('原记录已改变，请重新比较 ' + change['id'])
        if table == 'methods':
            changed = {k for k in ('mechanism', 'contributions', 'limitations')
                       if after.get(k) and before[k] != after[k]}
            for field in changed:
                if not any(primary_text(e) and e.get('field') == field and e not in row.get('evidence', [])
                           for e in after.get('evidence', [])):
                    raise ValueError('改写结论须同时更新原文依据 ' + field)
        if table == 'edges' and {'type', 'basis'} & after.keys() and not any(
                primary_text(e) and e not in row.get('evidence', []) for e in after.get('evidence', [])):
            raise ValueError('修改技术关系时请同时更新依据')
        if table == 'supporting_relations' and not any(
                support_evidence(after.get('type', row['type']), e) and e not in row.get('evidence', [])
                for e in after.get('evidence', [])):
            raise ValueError('修订实现或评测关系时请补充新依据')
        row.update(after)
    if batch.get('edits'):
        meta.setdefault('change_log', []).append(dict(action='review', batch=batch['id'], edits=batch['edits']))
    # Keep each new child next to its parent, retaining sibling order.
    for gid in additions['groups']:
        row = next(g for g in data['groups'] if g['id'] == gid)
        parent = row.get('parent_id')
        if parent:
            data['groups'].remove(row)
            pos = max((i for i, g in enumerate(data['groups'])
                       if g['id'] == parent or g.get('parent_id') == parent), default=-1)
            data['groups'].insert(pos + 1, row)
    touched = {k: set(v) for k, v in additions.items()}
    for edit in batch.get('edits', []):
        touched[edit['table']].add(edit['id'])
    for match in duplicate_candidates(data):
        if touched['papers'].intersection(match['paper_ids']):
            raise ValueError('相同标识或题名，请先核对并复用已有论文 ID ' + str(match['paper_ids']))
    for entry in batch['review']:
        touched['methods'].update(entry['methods'])
    for spec in batch.get('focus', []):
        touched['methods'].add(spec['method_id'])
    for m in data['methods']:
        if m['id'] not in touched['methods']:
            continue
        fields = {e.get('field') for e in m.get('evidence', []) if primary_text(e)}
        required = {'mechanism'} | {k for k in ('contributions', 'limitations') if m.get(k)}
        if not m.get('mechanism') or not required <= fields:
            raise ValueError('新增或修订方法需要逐项正文依据 ' + m['id'])
    if any(not verified_technical(e) for e in data['edges'] if e['id'] in touched['edges']):
        raise ValueError('新增连线须有技术采用的原文依据，并行工作可以并列阅读')
    pairs = set()
    for edge in data['edges']:
        pair = (edge['source'], edge['target'])
        if pair in pairs and edge['id'] in additions['edges']:
            raise ValueError('已有同向关系，请修订原记录 ' + edge['id'])
        pairs.add(pair)
    if new_papers - {p for m in data['methods'] for p in m['paper_ids']}:
        raise ValueError('尚未纳入的方法请保留在候选中')
    meta.update(search_cutoff=batch['date'])
    for field in ('domain', 'description', 'coverage_limitations', 'version'):
        if field in batch:
            meta[field] = batch[field]
    meta.setdefault('search_log', []).append(dict(batch['search'], date=batch['date']))
    pending = meta.setdefault('unresolved', [])
    for entry in batch['review']:
        for question in entry.get('resolves', []):
            if question not in pending:
                raise ValueError('待核问题已变化或已解决，请核对原项目')
            pending.remove(question)
    if not isinstance(batch.get('unresolved', []), list):
        raise ValueError('本轮待核问题请用数组')
    for question in batch.get('unresolved', []):
        if question not in pending:
            pending.append(question)
    rounds.append(dict(id=batch['id'], date=batch['date'], inputs=batch['inputs'],
                       review=batch['review'], added={k: len(v) for k, v in additions.items()}))
    update_tracks(data, batch.get('focus', []), original)
    if not preview and 'audit' in batch:
        rounds[-1]['assessment'] = audit(project, data, batch['audit'])
        rounds[-1]['audit'] = batch['audit']
    elif not preview and any('audit' in r for r in rounds[:-1]):
        raise ValueError('请延续全库复审，包含保留原分类的判断')
    report = validate(data)
    if report['errors']:
        raise ValueError('更新校验失败 ' + str(report['errors'][:3]))
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('project', type=Path)
    p.add_argument('batch', type=Path, help='Reviewed changes and branch findings in JSON')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--texts', type=Path, help='可选的本地正文，按论文 ID 提供逐页文本')
    p.add_argument('--replay-legacy', action='store_true', help='Replay a pre-1.5 batch without an audit')
    args = p.parse_args()
    try:
        if args.output.exists():
            raise ValueError('请使用新的输出路径，保留原项目')
        batch = read_json(args.batch)
        if 'audit' not in batch and not args.replay_legacy:
            raise ValueError('缺少全库分类复审和检索覆盖记录。重放旧版批次可使用 --replay-legacy')
        project = read_json(args.project)
        result = extend(project, batch)
        checks = review(result, read_json(args.texts) if args.texts else {}, previous=project)
        pending = args.output.with_suffix('.relations.json')
        if pending.exists():
            raise ValueError('请保留已有关系复核文件，选择新输出路径')
        write_json(pending, checks)
        write_json(args.output, result)
        print(f"全库复核候选 {len(checks['candidates'])} 对，待回读原文。见 {pending}")
        print(f"已更新 {len(result['papers'])} 篇论文，{len(result['groups'])} 个分类。请构建新目录。")
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        p.exit(1, f'未能更新项目 {exc}\n')


if __name__ == '__main__':
    main()
