"""Find possible missing links across a whole atlas. Never turn mentions into edges."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import unicodedata

from data_model import read_json, validate, verified_technical, write_json


def normal(text):
    return ' '.join(unicodedata.normalize('NFKC', text).split())


def review(data, texts=None, *, previous=None):
    """texts maps paper IDs to local text pages. Reports contain locations, not excerpts."""
    texts = {} if texts is None else texts
    titles = {p['id']: p['title'] for p in data['papers']}
    if not isinstance(texts, dict) or texts.keys() - titles.keys():
        raise ValueError('正文须按当前项目的论文 ID 提供')
    for pid, pages in texts.items():
        if (not isinstance(pages, list) or not pages or not all(isinstance(p, str) for p in pages)
                or not any(p.strip() for p in pages)):
            raise ValueError('请按页提供正文文本 ' + pid)
    methods = {m['id']: m for m in data['methods']}
    aliases = defaultdict(set)
    for mid, m in methods.items():
        for term in [m['name'], *m.get('aliases', []), *(titles[p] for p in m['paper_ids'])]:
            if isinstance(term, str) and len(normal(term)) >= 2:
                term = normal(term)
                # Short names like MATch can also be ordinary words. Preserve their spelling.
                exact = term if re.fullmatch('[a-zA-Z]{2,5}', term) else None
                aliases[term.casefold()].add((mid, exact))
    # Group alternatives by their first character to avoid trying every title at every offset.
    buckets = defaultdict(list)
    for term in sorted(aliases, key=lambda s: (-len(s), s)):
        boundary = '(?![a-z0-9])' if re.search('[a-z0-9]$', term) else ''
        buckets[term[0]].append(re.escape(term[1:]) + boundary)
    choices = []
    for first, rest in buckets.items():
        boundary = '(?<![a-z0-9])' if re.match('[a-z0-9]', first) else ''
        choices.append(boundary + re.escape(first) + '(?:' + '|'.join(rest) + ')')
    pattern = re.compile('|'.join(choices), re.IGNORECASE) if choices else None
    pairs = {(e['source'], e['target']) for e in data['edges'] if verified_technical(e)}
    connected = {mid for pair in pairs for mid in pair}
    supporting = defaultdict(set)
    for row in data.get('supporting_relations', []):
        supporting[row['source'], row['target']].add(row['type'])
    old = {m['id'] for m in previous['methods']} if previous is not None else None
    mentions = defaultdict(set)
    for target, m in methods.items():
        parts = [(key, m.get(key)) for key in ('mechanism', 'contributions', 'limitations', 'classification_basis')]
        parts.extend((f'evidence[{i}]', e.get('summary')) for i, e in enumerate(m.get('evidence', [])))
        for pid in m['paper_ids']:
            parts.extend((f'{pid} p.{i}', text) for i, text in enumerate(texts.get(pid, []), 1))
        for loc, body in parts:
            if not isinstance(body, str) or not pattern:
                continue
            for hit in pattern.finditer(normal(body)):
                for source, exact in aliases.get(hit.group().casefold(), ()):
                    if exact and exact != hit.group():
                        continue
                    if source != target and (source, target) not in pairs:
                        mentions[source, target].add(loc)
    candidates = []
    for (src, dst), hits in sorted(mentions.items()):
        row = dict(source=src, target=dst, locations=sorted(hits),
                   cross_branch=methods[src]['primary_group'] != methods[dst]['primary_group'],
                   recorded_uses=sorted(supporting[src, dst]))
        if old is not None:
            row['batch'] = ('old' if src in old else 'new') + '-' + ('old' if dst in old else 'new')
        candidates.append(row)
    outside = []
    for t in data['research_tracks']:
        if 'method_ids' in t or 'assignments' in t:
            members = set(t['method_ids']) if 'method_ids' in t else {a['method'] for a in t['assignments']}
            omitted = sorted(e['id'] for e in data['edges'] if verified_technical(e)
                             and e['target'] in members and e['source'] not in members)
            if omitted:
                outside.append(dict(track=t['id'], incoming_outside_scope=omitted))
    return dict(scope='提及只供回读。箭头方向和是否采用均须核实，专题外关系按范围单列。',
                methods=len(methods), supplied_papers=sorted(texts), supplied_pages=sum(map(len, texts.values())),
                missing_text=sorted(titles.keys() - texts.keys()),
                isolated=sorted(methods.keys() - connected), tracks=outside, candidates=candidates)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('project', type=Path)
    p.add_argument('--texts', type=Path)
    p.add_argument('--previous', type=Path)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    try:
        if args.output.exists():
            raise ValueError('请为本次复核选择新的输出文件')
        data = read_json(args.project)
        if validate(data)['errors']:
            raise ValueError('请先校验项目')
        report = review(data, read_json(args.texts) if args.texts else {},
                        previous=read_json(args.previous) if args.previous else None)
        write_json(args.output, report)
        print(f"已扫描 {report['methods']} 项方法，另有 {len(report['supplied_papers'])} 篇提供正文。"
              f"待核对 {len(report['candidates'])} 对提及。")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
