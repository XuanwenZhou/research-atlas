"""Start an independent paper trace. Optional search results stay outside the map."""
import argparse
import re
from pathlib import Path

from data_model import TRACE_LEVELS, arxiv_key, doi_key, valid_url, write_json
from trace_search import discover


def identify(seed, title=None):
    """Separate private files, web links, identifiers and titles without uploading files."""
    seed = seed.strip()
    if not seed:
        raise ValueError('请输入论文题名、链接或 PDF 路径')
    ref = {}
    arxiv = arxiv_key(seed.split('?', 1)[0].split('#', 1)[0].replace('/html/', '/abs/'))
    if seed.lower().endswith('.pdf') and not valid_url(seed) and '://' not in seed:
        path = Path(seed)
        with path.open('rb') as f:
            if b'%PDF-' not in f.read(1024):
                raise ValueError('无法识别 PDF 文件')
        # Keep private filenames and document contents out of bibliographic searches.
        ref['source_id'] = 'local-pdf'
    elif re.fullmatch(r'\d{4}\.\d{4,5}', arxiv):
        ref.update(arxiv_id=arxiv, url=seed if valid_url(seed) else 'https://arxiv.org/abs/' + seed)
    elif re.fullmatch(r'10\.\d{4,9}/\S+', doi_key(seed)):
        ref.update(doi=doi_key(seed), url='https://doi.org/' + doi_key(seed))
    elif valid_url(seed):
        ref['url'] = seed
    elif '://' in seed:
        raise ValueError('链接仅支持 HTTP 或 HTTPS')
    else:
        title = title or seed
    if title and title.strip():
        ref['title'] = title.strip()
    return ref


def start(ref, name=None, scope=None, intensity='deep'):
    title = ref.get('title')
    if not title:
        raise ValueError('尚未获得题名。请由 Skill 读取 PDF 或链接，用 --title 传入原文题名。')
    label = name or title
    topic = scope or label + ' · 论文回溯'
    paper = dict(ref, id='seed-paper', authors=[], verification='pending')
    if ref.get('source_id') or ref.get('url'):
        paper['provenance'] = [{k: ref[k] for k in ('source_id', 'url') if k in ref}]
    return dict(
        metadata=dict(schema_version='1.0', domain=topic, target_method_id='seed', trace_intensity=intensity,
                      search_cutoff=None, coverage_limitations=None, search_log=[]),
        papers=[paper], surveys=[], edges=[], research_tracks=[],
        groups=[dict(id='line', name=scope or '技术主线', representative_method_ids=[])],
        methods=[dict(id='seed', name=label, paper_ids=['seed-paper'], group_ids=['line'],
                      primary_group='line', tags=[], aliases=[], modules=[], verification='pending')])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('seed', help='Paper title, URL, DOI, arXiv ID or local PDF')
    parser.add_argument('--title', help='Title read from the paper, required for unresolved links and PDFs')
    parser.add_argument('--name', help='Short method name')
    parser.add_argument('--scope', help='Research question or branch')
    parser.add_argument('--intensity', choices=TRACE_LEVELS, default='deep', help='Search budget (default: deep)')
    parser.add_argument('--discover', action='store_true', help='Query OpenAlex and Crossref with public inputs')
    parser.add_argument('--query', action='append', default=[], help='Independent topic search, repeatable')
    parser.add_argument('--anchor', action='append', default=[], help='Priority paper DOI or OpenAlex ID, repeatable')
    parser.add_argument('--output', type=Path, required=True, help='New project JSON path')
    args = parser.parse_args()
    if (args.query or args.anchor) and not args.discover:
        parser.error('--query 和 --anchor 需显式启用 --discover')
    leads = args.output.with_suffix('.candidates.json')
    try:
        if args.output.exists() or (args.discover and leads.exists()):
            raise ValueError('输出文件已存在，请使用新的项目路径')
        ref = identify(args.seed, args.title)
        if args.discover:
            if ref.get('source_id') == 'local-pdf':
                raise ValueError('本地 PDF 保持离线。如论文已公开，请改用公开题名或 DOI 执行 --discover。')
            queue = discover(ref, intensity=args.intensity, queries=args.query, anchors=args.anchor)
            match_title = queue.get('match', {}).get('title')
            write_json(leads, queue)
            if not ref.get('title') and not match_title:
                raise ValueError(f'未获得题名，请从原文读取后使用 --title。检索记录已保留在 {leads}')
            stats = queue['summary']
            print(f"{TRACE_LEVELS[args.intensity]['label']}回溯，展开 {stats['expanded']} 篇，"
                  f"候选记录 {stats['records']} 条，其中 {stats['with_text']} 条含题名或引文。"
                  f"检索缺口 {len(queue['gaps'])} 项。详见 {leads}")
            for gap in queue['gaps'][:3]:
                print(gap)
            if not ref.get('title'):
                ref['title'] = match_title
        write_json(args.output, start(ref, args.name, args.scope, args.intensity))
        print(f'已建立独立调研项目 {args.output}。请继续核对原文与相关工作。')
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
