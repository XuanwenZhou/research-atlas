"""Build a self-contained HTML and a reviewable data/report bundle."""
import argparse
import datetime as dt
import json
from collections import Counter
from pathlib import Path
from data_model import (TRACE_LEVELS, read_json, write_json, validate, html_payload,
                        coverage_summary, trace_sources, track_sources)
from export_bibliography import export
from review_relations import review as review_relations


def recognition_notes(data):
    papers = data['papers']
    records = [p.get('recognition', {}) for p in papers]
    reviewed = sum(bool(r) for r in records)
    if not reviewed:
        return []
    honors = [a for r in records for a in r.get('awards', [])]
    wins = sum(a['kind'] == 'award' for a in honors)
    checks = sum(bool(r.get('award_sources') or r.get('awards')) for r in records)
    lines = ['', '## 发表与奖项', '',
             f"已核对 {reviewed}/{len(papers)} 篇的发表状态，{checks} 篇有获奖名单或结果记录。"
             f"确认获奖 {wins} 项、提名 {len(honors)-wins} 项。报告形式单独列出。", '',
             '未查到记录只表示所查名单没有对应条目。未能核对的论文保留待核状态。', '']
    for p, r in zip(papers, records):
        for a in r.get('awards', []):
            kind = '获奖' if a['kind'] == 'award' else '提名'
            lines.append(f"- {kind}　{p['title']} · [{a['issuer']} {a['year']} · {a['name']}]({a['award_url']})")
    return lines


def study_notes(data):
    rounds = data['metadata'].get('study_rounds', [])
    if not rounds:
        return []
    methods = {m['id']: m['name'] for m in data['methods']}
    groups = {g['id']: g['name'] for g in data['groups']}
    titles = {p['id']: p['title'] for p in data['papers']}
    lines = ['', '## 分支认识如何变化', '']
    for i, r in reversed(list(enumerate(rounds, 1))):
        lines += [f"### 第 {i} 次补充 · {r['date']}", '', '本轮材料包括 ' + '、'.join(titles[p] for p in r['inputs']), '']
        added = r.get('added', {})
        if added:
            lines += [f"本轮新增 {added.get('papers', 0)} 篇论文、{added.get('methods', 0)} 项方法、"
                      f"{added.get('groups', 0)} 个分类和 {added.get('edges', 0)} 条关系。", '']
        summary = r.get('assessment')
        if summary:
            tax = r['audit']['taxonomy']
            state = '已恢复上一版分类' if r.get('restored') else ('保留原分类' if tax['decision'] == 'keep' else '调整分类')
            reason = '' if r.get('restored') else tax['reason']
            lines += [f"全库复核 {summary['checked']} 项方法，{state}。{reason}", '',
                      '本轮检索与阅读范围', '']
            for b in summary['branches']:
                note = '连续两轮补查未改变判断。' if b['settled'] else '仍需补查。' + b['next']
                lines.append(f"- {b['name']} 核对 {b['compared']} 项对照。{note}")
            lines += ['', '以下为回退前的分支判断。' if r.get('restored') else '本轮分支判断', '']
        labels = r.get('archived_groups', groups)
        for entry in r['review']:
            names = '、'.join(methods[m] for m in entry['methods'])
            lines.append(f"- **{labels.get(entry['group_id'], entry['group_id'])}**　{entry['finding']}（{names}）")
            for question in entry.get('resolves', []):
                lines.append('  - 已回答的旧问题　' + question)
            if entry.get('question'):
                lines.append('  - 后续问题　' + entry['question'])
        lines.append('')
    for t in data['research_tracks']:
        if t.get('atlas_trace'):
            direct, outside, unknown = track_sources(data, t)
            lines.append(f"- {methods[t['target_method_id']]} 专题内，原文引用 {direct} 篇，书目外补入 {outside} 篇，尚未核对 {unknown} 篇。")
    if any(t.get('atlas_trace') for t in data['research_tracks']):
        lines += ['', '各专题分别排除起点并按论文去重。不同专题可以包含同一篇论文，数量不相加。']
    return lines


def build(data, output, strict=False, *, texts=None):
    report = validate(data)
    if report['errors'] or (strict and report['warnings']):
        raise ValueError(f"Validation failed: {len(report['errors'])} errors, {len(report['warnings'])} warnings: {report['errors'][:3]}")
    checks = review_relations(data, texts)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    template = (Path(__file__).resolve().parent.parent / 'assets' / 'evolution-map-template.html').read_text(encoding='utf-8')
    if template.count('__RESEARCH_DATA__') != 1:
        raise ValueError('Template must contain exactly one data marker')
    payload = json.dumps(html_payload(data), ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    output.write_text(template.replace('__RESEARCH_DATA__', payload), encoding='utf-8')
    out = output.parent
    write_json(out / 'project-data.json', data)
    write_json(out / 'groups.json', data['groups'])
    write_json(out / 'relation-review.json', checks)
    support = data.get('supporting_relations', [])
    write_json(out / 'edges.json', dict(edges=data['edges'], supporting_relations=support, research_tracks=[
        {k: t[k] for k in ('id', 'target_method_id', 'method_ids', 'global_edge_ids') if k in t}
        | {'edges': t.get('edges', [])} for t in data['research_tracks']]))
    write_json(out / 'validation.json', report)
    write_json(out / 'unresolved.json', dict(issues=report['warnings'], manual=data['metadata'].get('unresolved', [])))
    export(data, out)
    counts = report['counts']
    warning_counts = Counter(x['code'] for x in report['warnings'])
    cov = coverage_summary(data)
    ry = cov['recent_years']
    cov_lines = [
        f"| 一级方向 | 总计 | {ry[0]} 前 | {ry[0]} | {ry[1]} | {ry[2]} | 未知日期 |",
        '|---|---:|---:|---:|---:|---:|---:|',
        *[f"| {r['name']} | {r['total']} | {r['earlier']} | {r['recent'][ry[0]]} | {r['recent'][ry[1]]} | {r['recent'][ry[2]]} | {r['unknown']} |" for r in cov['rows']]
    ]
    marks = Counter(m['milestone']['kind'] for m in data['methods']
                    if (m.get('milestone') or {}).get('verification') == 'verified')
    resources = [m.get('reproduction') or {} for m in data['methods']]
    codes = [r.get('code') or {} for r in resources]
    statuses = Counter(c.get('status', 'unconfirmed') for c in codes)
    licenses = Counter(c.get('openness', 'unknown') for c in codes if c.get('status') == 'official')
    by_group = Counter(m['primary_group'] for m in data['methods'])
    marked = Counter(m['primary_group'] for m in data['methods']
                     if (m.get('milestone') or {}).get('verification') == 'verified')
    review = {}
    for entry in data['metadata'].get('search_log') or []:
        if isinstance(entry, dict) and isinstance(entry.get('milestone_review'), dict):
            review.update(entry['milestone_review'])
    branch_lines = ['| 主分类 | 方法数 | 已标注 | 复核进度 |', '|---|---:|---:|---|']
    for group in data['groups']:
        gid = group['id']
        if by_group[gid]:
            note = review.get(gid) or ('已有标注' if marked[gid] else '尚无复核记录')
            branch_lines.append(f"| {group['name']} | {by_group[gid]} | {marked[gid]} | {note} |")
    budgets = sum(any(r.get(k) for k in ('training', 'inference', 'calls', 'call_budget')) for r in resources)
    trace_notes = []
    if 'target_method_id' in data['metadata'] and 'trace_intensity' in data['metadata']:
        level = TRACE_LEVELS[data['metadata']['trace_intensity']]
        direct, outside, unknown = trace_sources(data)
        trace_notes = ['', '## 单篇回溯', '',
                       f"{level['label']}回溯。检索计划最多 {level['depth']} 层，实际范围见下方检索日志。",
                       f'除目标论文外，入图 {direct + outside + unknown} 篇。原文引用 {direct} 篇，书目外补入 {outside} 篇，尚未核对 {unknown} 篇。',
                       '按入图论文去重。是否被引用与是否存在技术继承分别核实。']
    md = ['# 文献检索与核验报告', '', f"领域：{data['metadata'].get('domain', '')}",
          f"检索截止：{data['metadata'].get('search_cutoff') or '未记录'}", f"构建时间（UTC）：{dt.datetime.now(dt.timezone.utc).isoformat()}",
          '', '## 实际数据', '', *[f'- {k}: {v}' for k, v in counts.items()],
          *trace_notes, *study_notes(data), *recognition_notes(data),
          '', '## 关系复核', '',
          f"实现依赖 {sum(e['type'] == 'implementation' for e in support)} 条，"
          f"评测借鉴 {sum(e['type'] == 'evaluation' for e in support)} 条，均不参与技术回溯。",
          (f"除项目文字外，扫描了 {len(checks['supplied_papers'])} 篇论文的 {checks['supplied_pages']} 页文本。"
           if checks['supplied_papers'] else '只扫描了项目文字，未提供逐页正文。'),
          f"发现 {len(checks['candidates'])} 对提及线索，"
          f"{len(checks['isolated'])} 个方法没有技术连线。详见[复核清单](relation-review.json)。",
          '自动检查只提示回读位置。需结合原文区分技术采用、评测、代码复用与实验对照。',
          '', '## 标注与复现资料', '',
          f"领域开创 {marks['field']} 项，分支开创 {marks['branch']} 项，关键突破 {marks['breakthrough']} 项。",
          f"官方仓库 {statuses['official']} 项，第三方复现 {statuses['third_party']} 项，作者明确未开源 {statuses['not_open']} 项，"
          f"未找到官方实现 {statuses['not_found']} 项，待核查 {statuses['unconfirmed']} 项。官方仓库的使用限制见卡片。",
          f"官方仓库中，开源许可 {licenses['open']} 项，限制用途 {licenses['restricted']} 项，混合许可 {licenses['mixed']} 项，许可未确认 {licenses['unknown']} 项。",
          f"含训练、推理或调用用量的方法有 {budgets} 项。",
          '', '## 各方向的关键论文标注', '', '按主分类计数。零项表示尚无已核标注，不能据此判断该方向缺少开创工作。', '', *branch_lines,
          '', '## 一级方向 × 近年覆盖', '', *cov_lines,
          '', '## 覆盖与限制', '', str(data['metadata'].get('coverage_limitations') or '未记录'),
          '', '结构检查通过；未在本次构建中进行在线链接访问、原文重读或浏览器交互测试。',
          '构建不会把 first_html_delivered 自动设为 true；实际向用户交付后由研究工作流记录。',
          '', '## 待核问题', '', *[f'- {k}: {v}' for k, v in sorted(warning_counts.items())],
          '', '完整问题见 unresolved.json；事实与推断分别保存在每条关系的 claim_basis。',
          '', '## 检索日志', '', '```json', json.dumps(data['metadata'].get('search_log', []), ensure_ascii=False, indent=2), '```',
          '', '## 用户确认记录', '', '```json', json.dumps(data['metadata'].get('review_decisions', []), ensure_ascii=False, indent=2), '```']
    (out / 'verification-report.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    return report

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input')
    p.add_argument('--output', required=True)
    p.add_argument('--strict', action='store_true')
    p.add_argument('--texts', type=Path, help='可选的本地正文，按论文 ID 提供逐页文本')
    a = p.parse_args()
    try:
        r = build(read_json(a.input), a.output, a.strict, texts=read_json(a.texts) if a.texts else None)
    except (ValueError, OSError, TypeError) as e:
        p.exit(1, str(e) + '\n')
    print(f"Built: {a.output}; warnings={len(r['warnings'])}")

if __name__ == '__main__':
    main()
