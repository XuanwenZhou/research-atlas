"""Start an independent paper trace. Optional OpenAlex results stay outside the map."""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlencode, urlparse, quote
from urllib.request import Request, urlopen

from data_model import arxiv_key, doi_key, title_key, valid_url, write_json

API = 'https://api.openalex.org/works'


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


def fetch(url):
    with urlopen(Request(url, headers={'User-Agent': 'ResearchAtlas/1.2'}), timeout=15) as r:
        return json.load(r)


def candidate(work):
    entry = {k: work.get(k) for k in ('id', 'title', 'publication_year', 'doi', 'is_retracted')}
    entry['authors'] = [a['author']['display_name'] for a in work.get('authorships') or []
                        if (a.get('author') or {}).get('display_name')]
    return entry


def discover(ref, get=fetch):
    """Retrieve leads only. Accept a unique exact title match or a persistent identifier."""
    queue = dict(matches=[], references=[], citations=[], related=[], gaps=[])
    doi = ref.get('doi')
    if ref.get('arxiv_id'):
        doi = '10.48550/arXiv.' + ref['arxiv_id']
    try:
        if doi:
            work = get(API + '/https://doi.org/' + quote(doi, safe='/'))
        elif ref.get('title'):
            results = get(API + '?' + urlencode({'search': ref['title'], 'per_page': 5}))['results']
            queue['matches'] = [candidate(r) for r in results]
            exact = [r for r in results if title_key(r.get('title')) == title_key(ref['title'])]
            if len(exact) != 1:
                queue['gaps'].append('题名未唯一匹配，请对照正文和作者核对候选。')
                return queue
            work = exact[0]
        else:
            queue['gaps'].append('请先阅读原文，提取题名或公开标识后再查索引。')
            return queue
        queue['match'] = candidate(work)
        if ref.get('title') and title_key(work.get('title')) != title_key(ref['title']):
            queue['gaps'].append('索引题名与输入不一致，请核对版本。')
            return queue
        queue['references'] = work.get('referenced_works') or []
        queue['related'] = work.get('related_works') or []
        wid = urlparse(work['id']).path.strip('/')
        if not re.fullmatch(r'W\d+', wid):
            raise ValueError('无效的 OpenAlex 记录')
        result = get(API + '?' + urlencode({'filter': 'cites:' + wid, 'per_page': 50}))
        queue['citations'] = [candidate(r) for r in result['results']]
        if result.get('meta', {}).get('count', 0) > len(queue['citations']):
            queue['gaps'].append('前向引用仅取首页，需继续分页或按机制补检。')
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        queue['gaps'].append(f'索引查询未完成，请从论文和其他来源补查。{exc}')
    return queue


def start(ref, name=None, scope=None):
    title = ref.get('title')
    if not title:
        raise ValueError('尚未获得题名。请由 Skill 读取 PDF 或链接，用 --title 传入原文题名。')
    label = name or title
    topic = scope or label + ' · 论文回溯'
    paper = dict(ref, id='seed-paper', authors=[], verification='pending')
    if ref.get('source_id') or ref.get('url'):
        paper['provenance'] = [{k: ref[k] for k in ('source_id', 'url') if k in ref}]
    return dict(
        metadata=dict(schema_version='1.0', domain=topic, target_method_id='seed',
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
    parser.add_argument('--discover', action='store_true', help='Query OpenAlex by public identifier or title')
    parser.add_argument('--output', type=Path, required=True, help='New project JSON path')
    args = parser.parse_args()
    leads = args.output.with_suffix('.candidates.json')
    try:
        if args.output.exists() or (args.discover and leads.exists()):
            raise ValueError('输出文件已存在，请使用新的项目路径')
        ref = identify(args.seed, args.title)
        if args.discover:
            queue = discover(ref)
            match_title = queue.get('match', {}).get('title')
            if not ref.get('title') and not match_title:
                raise ValueError('未获得题名，请从原文读取后使用 --title。' + ' '.join(queue['gaps']))
            write_json(leads, queue)
            print(f"候选文件 {leads}，参考文献 {len(queue['references'])}，前向引用 {len(queue['citations'])}，相近工作 {len(queue['related'])}")
            for gap in queue['gaps']:
                print(gap)
            if not ref.get('title'):
                ref['title'] = match_title
        write_json(args.output, start(ref, args.name, args.scope))
        print(f'已建立独立调研项目 {args.output}。请继续核对原文与相关工作。')
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
