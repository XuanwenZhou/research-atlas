"""Bounded literature discovery. All results are leads, never map nodes or evidence."""
import datetime as dt
import json
import re
import time
from collections import defaultdict
from itertools import zip_longest
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from data_model import TRACE_LEVELS, doi_key, title_key

OA = 'https://api.openalex.org/works'
CR = 'https://api.crossref.org/works'
PAGE = 50
FIELDS = 'id,title,publication_year,doi,is_retracted,authorships'


def fetch(url):
    for delay in (0.6, 2):
        time.sleep(delay)
        try:
            with urlopen(Request(url, headers={'User-Agent': 'ResearchAtlas/1.6'}), timeout=18) as response:
                return json.load(response)
        except OSError as exc:
            if delay == 2 or (isinstance(exc, HTTPError) and exc.code < 500):
                raise


def wid(value):
    key = str(value).rstrip('/').split('/')[-1]
    return key if re.fullmatch(r'W\d+', key) else None


def identifier(value):
    if re.fullmatch(r'(?:https://openalex.org/)?W\d+', value):
        return wid(value)
    if re.fullmatch(r'10\.\d{4,9}/\S+', doi_key(value)):
        return doi_key(value)
    raise ValueError('检索起点须为公开 DOI 或 OpenAlex 论文编号')


def candidate(work):
    entry = {k: work.get(k) for k in ('id', 'title', 'publication_year', 'doi', 'is_retracted')}
    entry['authors'] = [a['author']['display_name'] for a in work.get('authorships') or []
                        if (a.get('author') or {}).get('display_name')]
    return entry


def crossref(work):
    parts = [(work.get(k) or [''])[0] or '' for k in ('title', 'subtitle')]
    title = ': '.join(p.strip() for p in parts if p.strip())
    authors = [' '.join(filter(None, [a.get('given'), a.get('family') or a.get('name')]))
               for a in work.get('author') or []]
    date = (work.get('published') or {}).get('date-parts') or [[]]
    return dict(doi=work.get('DOI'), title=title, authors=authors,
                publication_year=date[0][0] if date[0] else None)


def reference(item):
    row = dict(doi=item.get('DOI'), title=item.get('article-title') or item.get('volume-title'),
               citation=item.get('unstructured'), publication_year=item.get('year'))
    # Unstructured references may contain only a preprint ID, no registered DOI.
    match = re.search(r'(?:arxiv:\s*(?:[\w.\-]+/)?|arxiv.org/(?:abs|pdf)/|CoRR abs/)(\d{4}\.\d{4,5})',
                      row['citation'] or row['title'] or '', re.I)
    if match and not row['doi']:
        row['doi'] = '10.48550/arxiv.' + match[1]
    return row


def tokens(text):
    return set(re.findall(r'\w{3,}', (text or '').casefold())) - {
        'and', 'the', 'via', 'with', 'for', 'using', 'from', 'based', 'towards', 'learning'}


class Search:
    def __init__(self, intensity, queries, get):
        self.level = TRACE_LEVELS[intensity]
        self.queries = list(dict.fromkeys(' '.join(q.split()).casefold() for q in queries if q.strip()))
        self.get = get
        self.out = dict(intensity=intensity, date=dt.date.today().isoformat(), queries=self.queries,
                        matches=[], references=[], related=[], citations=[], candidates=[],
                        expanded=[], requests=[], gaps=[])
        self.known = {}
        self.blocked = set()
        self.visited = set()

    def request(self, base, path='', **params):
        # A provider can rate-limit collection queries while single records still work.
        kind = base, bool(path)
        if kind in self.blocked:
            return {}
        url = base + path + ('?' + urlencode(params) if params else '')
        log = dict(url=url)
        self.out['requests'].append(log)
        try:
            result = self.get(url)
            if base == CR:
                result = result['message']
            if not isinstance(result, dict):
                raise ValueError('索引未返回对象')
            if not path:
                log['hits'] = len(result['items' if base == CR else 'results'])
            return result
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log['error'] = str(exc)
            if isinstance(exc, HTTPError) and exc.code in (401, 403, 429):
                self.blocked.add(kind)
            self.out['gaps'].append(f'{url} 查询未完成，{exc}')
            return {}

    def add(self, item, route, via, hop):
        keys = [key for key in (wid(item.get('id')), doi_key(item.get('doi'))) if key]
        if not keys:
            key = title_key(item.get('citation') or item.get('title'))
            if not key:
                return None
            keys = ['text:' + key]
        row = next((self.known[key] for key in keys if key in self.known), None)
        if row is None:
            row = dict(sources=[])
            self.out['candidates'].append(row)
        for key in keys:
            # A later lookup can tie a bare OpenAlex ID to a Crossref DOI.
            other = self.known.get(key)
            if other and other is not row:
                self.out['candidates'].remove(other)
                for alias, record in self.known.items():
                    if record is other:
                        self.known[alias] = row
                row['sources'].extend(s for s in other['sources'] if s not in row['sources'])
                self.fill(row, other)
            self.known[key] = row
        self.fill(row, item)
        origin = dict(route=route, via=via, hop=hop)
        if origin not in row['sources']:
            row['sources'].append(origin)
        return row

    @staticmethod
    def fill(row, item):
        for k, v in item.items():
            if v is not None and (not row.get(k) or (k == 'is_retracted' and v)):
                row[k] = v

    def pages(self, base, query):
        if (base, False) in self.blocked:
            self.out['gaps'].append(f'{query} 因索引限流或无权访问而跳过，需另行补查。')
            return
        for page in range(self.level['pages']):
            if base == OA:
                data = self.request(OA, filter='cites:' + query, per_page=PAGE, page=page+1, select=FIELDS)
                rows = [candidate(x) for x in data.get('results', [])]
                count = (data.get('meta') or {}).get('count')
            else:
                data = self.request(CR, **{'query.title': query}, rows=PAGE, offset=PAGE*page,
                                    select='DOI,title,subtitle,published,author')
                rows = [crossref(x) for x in data.get('items', [])]
                count = data.get('total-results')
            yield from rows
            if not data or (count is not None and count <= PAGE*page + len(rows)):
                return
            if len(rows) < PAGE:
                if count is not None:
                    self.out['gaps'].append(f'{query} 返回不完整，需核对剩余记录。')
                return
        self.out['gaps'].append(f'{query} 已到本轮 {page+1} 页上限，仍可能有遗漏。')

    def seed(self, ref):
        if ref.get('openalex_id'):
            return dict(id=identifier(ref['openalex_id']))
        title = ref.get('title')
        doi = '10.48550/arxiv.' + ref['arxiv_id'] if ref.get('arxiv_id') else ref.get('doi')
        if doi:
            return dict(doi=doi, title=title)
        if not title:
            self.out['gaps'].append('请先从原文提取公开题名或标识。')
            return None
        result = self.request(OA, search=title, per_page=5)
        works = result.get('results', [])
        matches = [candidate(x) for x in works]
        if not any(title_key(m['title']) == title_key(title) for m in matches):
            result = self.request(CR, **{'query.title': title}, rows=5)
            matches.extend(crossref(x) for x in result.get('items', []))
        self.out['matches'] = matches
        exact = [m for m in matches if title_key(m.get('title')) == title_key(title)]
        if len(exact) != 1:
            self.out['gaps'].append('题名未唯一匹配，请对照正文和作者核对候选。')
            return None
        row = exact[0].copy()
        index = matches.index(exact[0])
        if index < len(works):
            row['record'] = works[index]
        return row

    def lookup(self, row):
        key, doi = wid(row.get('id')), doi_key(row.get('doi'))
        if not (key or doi) or {key, doi} & self.visited:
            return {}, {}
        self.visited.add(key or doi)
        oa = row.get('record') or self.request(OA, '/' + (key or 'https://doi.org/' + quote(doi, safe='/')))
        doi = doi or doi_key(oa.get('doi'))
        cr = self.request(CR, '/' + quote(doi, safe='/')) if doi and not doi.startswith('10.48550/') else {}
        if oa or cr:
            self.visited.update(filter(None, (wid(oa.get('id')), doi)))
        return oa, cr

    def expand(self, row, depth, *, seed=False):
        oa, cr = self.lookup(row)
        if not oa and not cr:
            return []
        info = candidate(oa) if oa else crossref(cr)
        key = wid(info.get('id'))
        via = key or doi_key(info.get('doi'))
        if seed:
            self.out['match'] = info
            if row.get('title') and title_key(info.get('title')) != title_key(row['title']):
                self.out['gaps'].append('索引题名与输入不一致，请核对版本。')
                return []
            self.out['references'] = oa.get('referenced_works') or []
            self.out['related'] = oa.get('related_works') or []
        if info.get('is_retracted') or not via:
            if info.get('is_retracted'):
                row['is_retracted'] = True
            self.out['gaps'].append('索引标记撤回或缺少标识，停止展开该条记录。')
            return []
        if not seed:
            self.add(info, **row['sources'][0])
        hop = depth + 1
        self.out['expanded'].append(dict(id=via, title=info.get('title'), depth=depth))
        children = []
        if key:
            for item in self.pages(OA, key):
                if seed:
                    self.out['citations'].append(item)
                children.append(self.add(item, 'citation', via, hop))
        else:
            self.out['gaps'].append(f'{via} 未匹配 OpenAlex，前向引用需补查。')
        groups = {'reference': oa.get('referenced_works') or []}
        if seed:
            groups['related'] = self.out['related']
        for route, group in groups.items():
            ids = list(dict.fromkeys(wid(x) for x in group if wid(x)))
            for i in range(0, len(ids), PAGE):
                batch = ids[i:i+PAGE]
                data = self.request(OA, filter='ids.openalex:' + '|'.join(batch), per_page=PAGE, select=FIELDS)
                rows = {wid(x.get('id')): candidate(x) for x in data.get('results', [])}
                if set(batch) - rows.keys():
                    self.out['gaps'].append(f'{via} 有 {len(set(batch)-rows.keys())} 条 {route} 缺少 OpenAlex 题录。')
                for ident in batch:
                    children.append(self.add(rows.get(ident, {'id': ident}), route, via, hop))
        for item in cr.get('reference') or []:
            children.append(self.add(reference(item), 'reference', via, hop))
        return children

    def choose(self, rows, title):
        # Interleave questions. Impact and citation counts never set rank.
        terms = [tokens(q) for q in self.queries] or [tokens(title)]
        groups = defaultdict(list)
        seen = set()
        for row in rows:
            if not row or row.get('is_retracted') or id(row) in seen:
                continue
            seen.add(id(row))
            keys = {wid(row.get('id')), doi_key(row.get('doi'))} - {None, ''}
            if not keys or keys & self.visited:
                continue
            words = tokens(row.get('title') or row.get('citation'))
            scores = [len(words & t) / max(1, len(t)) for t in terms]
            score = max(scores)
            best = scores.index(score)
            if score and (len(terms[best]) < 3 or len(terms[best] & words) >= 2):
                groups[best].append((score, row))
        batches = [sorted(g, key=lambda item: -item[0]) for g in groups.values()]
        return [pair[1] for batch in zip_longest(*batches) for pair in batch if pair]


def discover(ref, get=fetch, *, intensity='deep', queries=(), anchors=()):
    """Breadth-first discovery with a fixed per-layer budget and separate topic searches."""
    search = Search(intensity, queries, get)
    out, level = search.out, search.level
    if ref.get('source_id') == 'local-pdf':
        out['gaps'].append('本地 PDF 保持离线，请使用公开标识检索。')
        return out
    anchors = list(dict.fromkeys(identifier(a) for a in anchors))
    if len(anchors) > level['width']:
        raise ValueError(f"{level['label']}回溯最多指定 {level['width']} 篇扩展起点")
    seed = search.seed(ref)
    frontier = search.expand(seed, 0, seed=True) if seed else []
    title = ref.get('title') or out.get('match', {}).get('title') or ''
    if not search.queries and title and out['expanded']:
        # Drop the method name before a subtitle. The Skill supplies problem-specific terms.
        terms = title.rsplit(':', 1)[-1].strip().casefold()
        if terms == title.casefold():
            words = re.findall(r'\w{3,}', terms)
            terms = ' '.join(words[-5:])
        if len(tokens(terms)) >= 2:
            search.queries.append(terms)
    if not queries or len(search.queries) < level['queries']:
        out['gaps'].append(f"{level['label']}回溯建议提供 {level['queries']} 组独立检索词，请补查缺少的方向。")
    # A failed or ambiguous seed lookup must not prevent explicit independent searches.
    for query in search.queries:
        for item in search.pages(CR, query):
            frontier.append(search.add(item, 'topic', query, 1))
    for depth in range(1, level['depth']):
        selected = []
        if depth == 1:
            for key in anchors:
                row = search.add({'id': key} if key.startswith('W') else {'doi': key}, 'anchor', key, 1)
                if key not in search.visited and row not in selected and not row.get('is_retracted'):
                    selected.append(row)
        for row in search.choose(frontier, title):
            if len(selected) >= level['width']:
                break
            if row not in selected:
                selected.append(row)
        if not selected:
            out['gaps'].append(f'第 {depth} 层未找到可继续展开的相关题录，请核对原文或更换检索词。')
            break
        frontier = [child for row in selected for child in search.expand(row, depth)]
    match = out.get('match', {})
    seed_keys = {wid(match.get('id')), doi_key(match.get('doi'))} - {None, ''}
    out['candidates'] = [row for row in out['candidates']
                         if not seed_keys.intersection((wid(row.get('id')), doi_key(row.get('doi'))))]
    out['summary'] = dict(records=len(out['candidates']),
                          with_text=sum(bool(r.get('title') or r.get('citation')) for r in out['candidates']),
                          expanded=len(out['expanded']),
                          max_hop=max((s['hop'] for r in out['candidates'] for s in r['sources']), default=0),
                          topic_hits=sum(r.get('hits', 0) for r in out['requests']
                                         if 'query.title=' in r['url'] and 'offset=' in r['url']))
    return out
