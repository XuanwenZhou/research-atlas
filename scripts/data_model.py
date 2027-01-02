"""Shared canonical data operations. Python 3.10+, standard library only."""
import copy
import datetime as dt
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlparse, unquote

STATUS = {'verified', 'partial', 'pending', 'disputed'}
TYPES = {'direct', 'extension', 'borrow', 'theme'}
ID = re.compile(r'^[A-Za-z0-9_.:-]+$')

# Depth counts search hops from the seed, never generations of verified inheritance.
TRACE_LEVELS = {
    'quick': dict(label='快速', depth=1, width=0, pages=1, queries=1),
    'deep': dict(label='深度', depth=3, width=3, pages=2, queries=3),
    'extended': dict(label='扩展', depth=5, width=5, pages=4, queries=5),
}


def trace_sources(data):
    """Count mapped papers once, using a human comparison with the seed bibliography."""
    target = data['metadata']['target_method_id']
    seed = {p for m in data['methods'] if m['id'] == target for p in m['paper_ids']}
    included = {p for m in data['methods'] for p in m['paper_ids']} - seed
    flags = [p.get('seed_reference') for p in data['papers'] if p['id'] in included]
    return tuple(sum(flag is value for flag in flags) for value in (True, False, None))


def track_sources(data, track):
    """A bibliography check belongs to one starting paper, not to the whole atlas."""
    by_id = {m['id']: m['paper_ids'] for m in data['methods']}
    included = {p for mid in track['method_ids'] for p in by_id[mid]}
    included.difference_update(by_id[track['target_method_id']])
    flags = [track['reference_checks'].get(p) for p in included]
    return tuple(sum(flag is value for flag in flags) for value in (True, False, None))


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

def title_key(s):
    return ''.join(c for c in unicodedata.normalize('NFKC', str(s or '')).casefold() if c.isalnum())

def doi_key(s):
    s = unquote(str(s or '')).strip().lower()
    return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', s)

def arxiv_key(s):
    s = re.sub(r'^https?://arxiv\.org/(?:abs|pdf)/', '', str(s or '').strip(), flags=re.I)
    return re.sub(r'v\d+$', '', s.removesuffix('.pdf'), flags=re.I).lower()

def date_ok(s):
    if s is None or s == '':
        return True
    if not isinstance(s, str) or not re.fullmatch(r'\d{4}(?:-\d{2})?(?:-\d{2})?', s):
        return False
    try:
        dt.date.fromisoformat(s + ('-01-01' if len(s) == 4 else '-01' if len(s) == 7 else ''))
        return True
    except ValueError:
        return False

def valid_url(s):
    if not isinstance(s, str):
        return False
    try:
        p = urlparse(s)
        return p.scheme in {'http', 'https'} and bool(p.hostname) and not any(c.isspace() for c in s)
    except (ValueError, TypeError):
        return False

def duplicate_candidates(data):
    buckets = {}
    for p in data.get('papers', []):
        if not isinstance(p, dict) or not isinstance(p.get('id'), str):
            continue
        for kind, value in [('doi', doi_key(p.get('doi'))), ('arxiv', arxiv_key(p.get('arxiv_id'))), ('title', title_key(p.get('title')))]:
            if value:
                buckets.setdefault((kind, value), []).append(p['id'])
    return [{'kind': k, 'key': v, 'paper_ids': ids, 'action': 'review_required'}
            for (k, v), ids in sorted(buckets.items()) if len(ids) > 1]

def located(e):
    return (isinstance(e, dict) and (e.get('source_id') or valid_url(e.get('url') or ''))
            and e.get('locator') and e.get('checked_at') and date_ok(e['checked_at'])
            and (e.get('summary') or e.get('quote')))


def primary_text(e):
    return (located(e) and e.get('source_type') == 'primary_paper'
            and e.get('access_level') == 'full_text')


def support_evidence(kind, e):
    if kind == 'implementation':
        return (located(e) and e.get('source_type') == 'repository'
                and e.get('access_level') == 'full_text' and valid_url(e.get('url') or ''))
    return kind == 'evaluation' and primary_text(e)


def has_paper_evidence(method):
    entries = method.get('evidence')
    return isinstance(entries, list) and any(
        located(e) and e.get('source_type') == 'primary_paper'
        and e.get('access_level') in ('abstract', 'full_text') for e in entries)


def verified_technical(edge):
    return (edge.get('type') in ('direct', 'extension', 'borrow')
            and edge.get('verification') == 'verified' and edge.get('claim_basis') == 'fact'
            and isinstance(edge.get('evidence'), list)
            and any(primary_text(e) for e in edge['evidence']))


def source_key(e):
    url = e.get('url')
    if not valid_url(url):
        return str(e.get('source_id') or '')
    parsed = urlparse(url)
    if parsed.hostname in ('arxiv.org', 'www.arxiv.org'):
        return 'arxiv:' + arxiv_key(re.sub(r'^/(?:abs|pdf|html)/', '', parsed.path))
    return (parsed.hostname or '') + parsed.path.rstrip('/')


def validate_recognition(paper, loc, issue):
    """A paper can receive multiple honors, including awards years after publication."""
    if 'recognition' not in paper:
        return
    rec = paper['recognition']
    def error(msg):
        issue('error', 'recognition', loc + '.recognition', msg)

    def text(x):
        return isinstance(x, str) and bool(x.strip())

    if not isinstance(rec, dict):
        error('发表与获奖核验记录应为对象')
        return
    checked = rec.get('checked_at')
    if not (isinstance(checked, str) and len(checked) == 10 and date_ok(checked)):
        error('请填写实际核验日期')
        return
    if not text(paper.get('venue')) or not valid_url(rec.get('venue_url')):
        error('请提供刊会或预印本平台及其来源')
    status = paper.get('publication_status')
    if status not in ('published', 'accepted', 'preprint', 'submitted', 'unknown'):
        error('发表状态无效')
    elif status in ('published', 'accepted') and re.match(r'^arxiv\b', str(paper.get('venue')), re.I):
        error('arXiv 收录不能证明正式发表或录用')
    if 'presentation' in rec or 'presentation_url' in rec:
        if not text(rec.get('presentation')) or not valid_url(rec.get('presentation_url')):
            error('展示形式须注明出处')
    sources = rec.get('award_sources', [])
    if not isinstance(sources, list) or not all(valid_url(u) for u in sources):
        error('核对过的获奖名单须为网址数组')
    awards = rec.get('awards', [])
    if not isinstance(awards, list):
        error('奖项须为数组')
        return
    seen = set()
    for a in awards:
        if (not isinstance(a, dict) or a.get('kind') not in ('award', 'nomination')
                or not all(text(a.get(k)) for k in ('name', 'issuer'))
                or type(a.get('year')) is not int or not 1000 <= a['year'] <= int(checked[:4])
                or not valid_url(a.get('award_url'))):
            error('奖项和提名须注明类型、正式名称、颁发方、年份及官方依据')
            continue
        if re.fullmatch(r'(?:(?:[A-Z-]+\s+)?\d{4}\s+)?(?:oral|spotlight|highlight|poster|口头报告|海报)(?: presentation)?',
                        a['name'].strip(), re.I):
            error('展示形式请单独填写')
        identity = (a['issuer'].strip().casefold(), a['year'], a['name'].strip().casefold())
        if identity in seen:
            error('同一奖项不能重复或同时列为提名与获奖')
        seen.add(identity)


def validate_details(method, loc, issue):
    """Optional fields. A verified landmark needs both original and independent work."""
    def error(code, msg):
        issue('error', code, loc, msg)

    def text(value):
        return isinstance(value, str) and bool(value.strip())

    mark = method.get('milestone')
    if mark is not None:
        if (not isinstance(mark, dict) or mark.get('kind') not in ('field', 'branch', 'breakthrough')
                or mark.get('verification') not in tuple(STATUS)
                or mark.get('paper_id') not in (method.get('paper_ids') or [])
                or not all(text(mark.get(k)) for k in ('scope', 'reason'))):
            error('milestone', '标注须明确类型、对应论文、范围、理由和核验状态')
        elif 'point' in mark and (not text(mark['point'])
                                  or re.search(r'[\r\n]|[。！？].*\w', mark['point'])):
            error('milestone_point', '开创点或突破点请用一句话说明')
        elif (not isinstance(mark.get('evidence', []), list)
              or any(not isinstance(e, dict) for e in mark.get('evidence', []))):
            error('milestone_evidence', '标注证据须为对象数组')
        elif mark['verification'] == 'verified':
            evidence = mark.get('evidence', [])

            def refs(role):
                return {source_key(e) for e in evidence if primary_text(e) and e.get('role') == role}

            if mark['kind'] == 'breakthrough':
                sufficient = refs('comparison') and refs('replication') - refs('comparison')
            else:
                origins = refs('origin')
                adopted = refs('adoption') - origins
                prior = {source_key(e) for e in evidence if located(e) and e.get('role') == 'prior_art'
                         and e.get('access_level') in ('full_text', 'abstract')}
                minimum = 2 if mark['kind'] == 'field' else 1
                sufficient = origins and prior - origins - adopted and len(adopted) >= minimum
            if not sufficient:
                error('milestone_evidence', '开创须回查前作与独立采用，突破须有可比实验和独立验证')
        else:
            issue('warning', 'milestone_pending', loc, '不展示待核或有争议的标注')

    r = method.get('reproduction')
    if r is None:
        return
    if not isinstance(r, dict):
        error('reproduction', '复现信息须为对象')
        return

    def number(row, key, *, integer=False, positive=False, required=False):
        v = row.get(key)
        if v is None and not required:
            return
        if (type(v) not in ((int,) if integer else (float, int))
                or not 0 <= v <= 2**53 - 1 or (positive and not v)):
            error('resource_number', f'{key} 缺失或数值无效')

    def rows(obj, key):
        items = obj.get(key, [])
        if not isinstance(items, list) or any(not isinstance(i, dict) for i in items):
            error('resource_rows', key + ' 须为对象数组')
            return []
        return items

    code = r.get('code')
    if code is not None:
        if not isinstance(code, dict) or code.get('status') not in ('official', 'third_party', 'not_open', 'not_found', 'unconfirmed'):
            error('code_status', '代码状态须为官方、第三方、未开源、未找到或未确认')
        else:
            url = code.get('url')
            if (url or code['status'] in ('official', 'third_party')) and not valid_url(url):
                error('code_url', '实现须有仓库链接')
            if code.get('license_url') and not valid_url(code['license_url']):
                error('unsafe_url', '许可链接无效')
            openness = code.get('openness')
            if openness is not None and (openness not in ('open', 'restricted', 'mixed', 'unknown')
                                         or code['status'] != 'official'):
                error('code_openness', '许可判断仅适用于官方仓库')
            if openness in ('open', 'restricted', 'mixed') and not (
                    text(code.get('license')) and valid_url(code.get('license_url'))):
                error('code_license', '请提供实际许可及原文链接')
            if code['status'] == 'not_open':
                if not (valid_url(code.get('source_url')) and text(code.get('note'))
                        and text(code.get('checked_at')) and len(code['checked_at']) == 10
                        and date_ok(code['checked_at'])):
                    error('code_statement', '未开源须附作者或官方声明链接、说明和核查日期')
                if url or code.get('stars') is not None:
                    error('code_statement', '未公开实现不能附带仓库或星标，请用 source_url 记录官方声明')
            if code.get('stars') is not None:
                number(code, 'stars', integer=True)
                if (not text(url) or not valid_url(url) or urlparse(url).hostname not in ('github.com', 'www.github.com')
                        or not text(code.get('checked_at')) or len(code['checked_at']) != 10
                        or not date_ok(code['checked_at'])):
                    error('star_snapshot', 'GitHub 星标须有仓库链接和完整查询日期')

    for key in ('training', 'inference', 'datasets'):
        for row in rows(r, key):
            if not text(row.get('name')) or not text(row.get('basis')):
                error('resource_basis', key + ' 需说明实验范围和数据依据')
            if key != 'datasets':
                for k in ('gpus', 'runs'):
                    number(row, k, integer=True, positive=True)
                number(row, 'minutes', positive=True)
                number(row, 'gpu_hour_cny')

    budget = r.get('call_budget')
    if budget is not None:
        if (not isinstance(budget, dict) or not text(budget.get('model'))
                or not text(budget.get('usage_source')) or not text(budget.get('price_scope'))
                or not budget.get('price_date') or not date_ok(budget['price_date'])):
            error('call_budget', '按总次数估价须记录模型、用量依据、价格日期及适用范围')
        else:
            for k in ('per_task', 'tasks'):
                number(budget, k, integer=True, positive=True, required=True)
            number(budget, 'input_limit', integer=True, positive=True)
            for k in ('input_usd_per_million', 'output_usd_per_million'):
                number(budget, k, required=True)
    calls = r.get('calls')
    if calls is not None:
        if not isinstance(calls, dict) or not text(calls.get('basis')) or not calls.get('models'):
            error('call_basis', '调用估算须注明模型及用量依据')
            return
        number(calls, 'tasks', integer=True, positive=True, required=True)
        number(calls, 'tool_usd')
        for row in rows(calls, 'models'):
            if not text(row.get('name')):
                error('model_name', '模型名称缺失')
            for k in ('agents', 'rounds', 'calls_per_round'):
                number(row, k, integer=True, positive=True)
            number(row, 'retries', integer=True)
            for k in ('input_tokens', 'output_tokens'):
                number(row, k, integer=True, required=True)
            for k in ('input_usd_per_million', 'output_usd_per_million'):
                number(row, k)


def validate(data):
    errors, warnings = [], []
    def issue(level, code, location, message):
        (errors if level == 'error' else warnings).append(dict(code=code, location=location, message=message))
    if not isinstance(data, dict):
        return dict(ok=False, errors=[dict(code='root', location='$', message='顶层必须为对象')], warnings=[], counts={})
    tables = {}
    for name in ('papers', 'methods', 'groups', 'edges', 'surveys', 'research_tracks'):
        rows = data.get(name)
        if not isinstance(rows, list) or any(not isinstance(x, dict) for x in rows):
            issue('error', 'table', name, '必需为对象数组')
            rows = []
        tables[name] = {}
        for n, row in enumerate(rows):
            ident = row.get('id')
            if not isinstance(ident, str) or not ID.fullmatch(ident):
                issue('error', 'id', f'{name}[{n}]', 'ID 缺失或包含不支持字符')
            elif ident in tables[name]:
                issue('error', 'duplicate_id', f'{name}.{ident}', 'ID 重复')
            else:
                tables[name][ident] = row
    meta = data.get('metadata')
    if not isinstance(meta, dict):
        issue('error', 'metadata', 'metadata', 'metadata 必需为对象')
        meta = {}
    if meta.get('schema_version') != '1.0':
        issue('error', 'schema_version', 'metadata', '仅支持 schema_version=1.0')
    for key in ('domain', 'search_cutoff', 'coverage_limitations'):
        if not meta.get(key):
            issue('warning', 'metadata_missing', f'metadata.{key}', '缺少范围或覆盖说明')
    if not date_ok(meta.get('search_cutoff')):
        issue('error', 'date', 'metadata.search_cutoff', '日期格式或日历值无效')
    if not meta.get('search_log'):
        issue('warning', 'search_log', 'metadata', '无实际检索日志，不得宣称穷尽或最新')
    def ref(ids, table, loc):
        if not isinstance(ids, list):
            issue('error', 'array', loc, '引用必须为数组')
            return
        for ident in ids:
            if not isinstance(ident, str) or ident not in table:
                issue('error', 'dangling_reference', loc, f'无效引用: {ident}')
    def sources(row, loc):
        ev = row.get('evidence', [])
        prov = row.get('provenance', [])
        if not isinstance(ev, list) or any(not isinstance(e, dict) for e in ev):
            issue('error', 'evidence', loc, 'evidence 必须为对象数组')
            ev = []
        if not isinstance(prov, list) or any(not isinstance(e, dict) for e in prov):
            issue('error', 'provenance', loc, 'provenance 必须为对象数组')
            prov = []
        if not ev and not prov:
            issue('warning', 'no_source', loc, '缺少来源')
        for s in ev + prov:
            if not s.get('url') and not s.get('source_id'):
                issue('warning', 'source_missing', loc, '来源缺少 URL 或本地材料键')
            if s.get('survey_id') and s['survey_id'] not in tables['surveys']:
                issue('error', 'survey_reference', loc, '来源综述不存在')
        for e in ev:
            if row.get('verification') == 'verified' and not e.get('checked_at'):
                issue('warning', 'evidence_date', loc, '已核证据缺少核验日期')
        return ev
    def state(row, loc):
        if row.get('verification') not in STATUS:
            issue('error', 'verification', loc, 'verification 状态缺失或无效')
        elif row['verification'] != 'verified':
            issue('warning', 'unverified', loc, '信息仍有待核或争议')
    for ident, p in tables['papers'].items():
        loc = 'papers.' + ident
        validate_recognition(p, loc, issue)
        if not p.get('title'):
            issue('error', 'title', loc, '缺少论文标题')
        if p.get('seed_reference') is not None and not isinstance(p['seed_reference'], bool):
            issue('error', 'seed_reference', loc, '是否列入目标论文的参考文献须为 true、false 或 null')
        if not isinstance(p.get('authors'), list) or any(not isinstance(a, str) for a in p.get('authors', [])):
            issue('error', 'authors', loc, 'authors 必须为姓名数组')
        elif not p['authors']:
            issue('warning', 'authors_missing', loc, '作者待核')
        for key in ('first_public_date', 'publication_date'):
            if not date_ok(p.get(key)):
                issue('error', 'date', loc + '.' + key, '日期格式或日历值无效')
        if not p.get('first_public_date'):
            issue('warning', 'date_missing', loc, '首次公开日期待核')
        if isinstance(p.get('first_public_date'), str) and isinstance(p.get('publication_date'), str) and p['first_public_date'][:4] > p['publication_date'][:4]:
            issue('warning', 'date_order', loc, '首次公开年晚于发表年，需回查')
        if p.get('doi') and not re.fullmatch(r'10\.\d{4,9}/\S+', doi_key(p['doi'])):
            issue('error', 'doi', loc, 'DOI 语法无效')
        state(p, loc)
        sources(p, loc)
    for ident, m in tables['methods'].items():
        loc = 'methods.' + ident
        if not m.get('name'):
            issue('error', 'name', loc, '缺少方法名')
        if not m.get('paper_ids'):
            issue('error', 'paper_missing', loc, '至少关联一篇论文')
        ref(m.get('paper_ids'), tables['papers'], loc + '.paper_ids')
        ref(m.get('group_ids'), tables['groups'], loc + '.group_ids')
        if m.get('primary_group') not in tables['groups']:
            issue('error', 'primary_group', loc, '主分类不存在')
        elif m['primary_group'] not in (m.get('group_ids') or []):
            issue('error', 'primary_membership', loc, 'group_ids 必须包含主分类')
        for key in ('tags', 'aliases', 'modules'):
            if not isinstance(m.get(key), list) or any(not isinstance(x, str) for x in m.get(key, [])):
                issue('error', 'array', loc + '.' + key, '必须为字符串数组')
        if m.get('featured') and not m.get('featured_reason'):
            issue('warning', 'featured_reason', loc, '代表性推荐依据缺失')
        if not m.get('classification_basis'):
            issue('warning', 'classification_basis', loc, '分类依据待补')
        if m.get('problem') and m.get('mechanism') and title_key(m['problem']) == title_key(m['mechanism']):
            issue('warning', 'problem_equals_mechanism', loc, 'problem 与 mechanism 内容重复；无独立问题陈述时请置 null')
        state(m, loc)
        ev = sources(m, loc)
        validate_details(m, loc, issue)
        if (not meta.get('is_synthetic') and ev
                and all(e.get('access_level') in ('metadata', 'metadata_only') for e in ev)
                and (m.get('mechanism') or m.get('contributions') or m.get('limitations'))):
            issue('warning', 'metadata_only_method', loc, '当前只有索引证据，请移回候选队列核对原文')
        seen_text = set()
        for key in ('mechanism', 'contributions', 'limitations'):
            content = title_key(m.get(key))
            if not content:
                continue
            if content in seen_text:
                issue('warning', 'repeated_analysis', loc + '.' + key, '机制、贡献或局限内容重复')
            seen_text.add(content)
            support = [e for e in ev if e.get('field') == key]
            if support and not any(e.get('access_level') in ('abstract', 'full_text') and located(e) for e in support):
                issue('warning', 'analysis_source', loc + '.' + key, '请定位原文或摘要，无法支持时留空')
            if m.get('verification') == 'verified' and not any(primary_text(e) for e in support):
                issue('warning', 'unsupported_analysis', loc + '.' + key, '已核结论须有对应的原文位置')
    def group_check(groups, loc):
        gm = {g.get('id'): g for g in groups}
        if len(gm) != len(groups) or any(not isinstance(k, str) or not ID.fullmatch(k) for k in gm):
            issue('error', 'group_id', loc, '分类 ID 缺失或重复')
        seen_roots, current_root, seen_ids = set(), None, set()
        fragmented = False
        for g in groups:
            gid = g.get('id')
            parent = g.get('parent_id')
            if parent:
                if parent not in gm or parent == gid or gm.get(parent, {}).get('parent_id'):
                    issue('error', 'hierarchy', loc + '.' + str(gid), '仅允许无环的一二级分类')
                elif parent not in seen_ids:
                    fragmented = True
            root = parent if (parent and parent in gm) else gid
            if root != current_root:
                if root in seen_roots:
                    fragmented = True
                if current_root is not None:
                    seen_roots.add(current_root)
                current_root = root
            if isinstance(gid, str):
                seen_ids.add(gid)
            ref(g.get('representative_method_ids', []), tables['methods'], loc)
            if not g.get('name'):
                issue('error', 'group_name', loc, '分类名称缺失')
            if not g.get('definition') or not g.get('rationale'):
                issue('warning', 'taxonomy_basis', loc + '.' + str(gid), '分类定义或依据待补')
        if fragmented:
            issue('warning', 'group_order_fragmented', loc, '二级分类未紧随所属一级分类连续排列，建议保持同父分组相邻')
        return gm
    group_check(list(tables['groups'].values()), 'groups')
    seen_edges = set()
    def earliest_year(mid):
        m = tables['methods'].get(mid)
        if not m:
            return None
        ys = [tables['papers'][pid]['first_public_date'][:4]
              for pid in m.get('paper_ids', [])
              if pid in tables['papers'] and isinstance(tables['papers'][pid].get('first_public_date'), str)
              and len(tables['papers'][pid]['first_public_date']) >= 4]
        return min(ys) if ys else None
    def edge_check(edges, loc):
        pair_seen = {}
        for e in edges:
            el = loc + '.' + str(e.get('id'))
            if not isinstance(e.get('id'), str) or not ID.fullmatch(e['id']) or e['id'] in seen_edges:
                issue('error', 'edge_id', el, '边 ID 缺失、非法或全局重复')
            seen_edges.add(e.get('id'))
            src, tgt, etype = e.get('source'), e.get('target'), e.get('type')
            ref([src, tgt], tables['methods'], el)
            if src == tgt:
                issue('error', 'self_edge', el, '不允许自环')
            if etype not in TYPES:
                issue('error', 'edge_type', el, '关系类型无效')
            if isinstance(src, str) and isinstance(tgt, str) and src != tgt and etype in TYPES:
                ukey = frozenset((src, tgt))
                prev = pair_seen.setdefault(ukey, [])
                if any((p_s == src and p_t == tgt) or p_ty == 'theme' or etype == 'theme' for p_s, p_t, p_ty in prev):
                    issue('warning', 'duplicate_edge_pair', el, '同一对方法存在重复边或与技术边重叠的同方向边')
                prev.append((src, tgt, etype))
                if etype != 'theme':
                    sy, ty = earliest_year(src), earliest_year(tgt)
                    if sy and ty and sy > ty:
                        issue('warning', 'reverse_date_edge', el, f'起点首次公开年({sy})晚于终点({ty})，请核查预印本与发表日期')
            if e.get('claim_basis') not in {'fact', 'inference'}:
                issue('error', 'claim_basis', el, '必须区分事实与推断')
            c = e.get('confidence')
            if c is None:
                if not verified_technical(e):
                    issue('warning', 'confidence_missing', el, '置信度尚未校准')
            elif not isinstance(c, (int, float)) or isinstance(c, bool) or not 0 <= c <= 1:
                issue('error', 'confidence', el, '置信度必须在 0–1')
            if not e.get('description') or not e.get('basis'):
                issue('warning', 'edge_basis', el, '关系说明或判断依据缺失')
            state(e, el)
            ev = sources(e, el)
            primary = any(primary_text(x) for x in ev)
            if etype != 'theme' and e.get('verification') == 'verified' and (e.get('claim_basis') != 'fact' or not primary):
                issue('error', 'unsupported_verified_edge', el, '已核技术边必须是事实并有原始全文证据、位置和核验日')
            elif etype != 'theme' and not primary:
                issue('warning', 'edge_evidence_pending', el, '技术关系缺少已定位的原始全文证据')
            if etype != 'theme' and e.get('claim_basis') == 'fact' and ev and all(x.get('access_level') in {'metadata', 'metadata_only'} for x in ev):
                issue('warning', 'title_only_fact_edge', el, '仅凭题名/元数据记录不得标为 fact，请核对摘要或全文后确认')
    edge_check(list(tables['edges'].values()), 'edges')
    # Keep reproducibility and evaluation references out of lineage traversal.
    extra = data.get('supporting_relations', [])
    if not isinstance(extra, list) or not all(isinstance(e, dict) for e in extra):
        issue('error', 'supporting_relations', 'supporting_relations', '补充关系须为对象数组')
        extra = []
    support_pairs = set()
    for i, row in enumerate(extra):
        loc = f'supporting_relations[{i}]'
        ident, kind = row.get('id'), row.get('type')
        if not isinstance(ident, str) or not ID.fullmatch(ident) or ident in seen_edges:
            issue('error', 'edge_id', loc, '补充关系需要全局唯一的 ID')
        else:
            seen_edges.add(ident)
        src, dst = row.get('source'), row.get('target')
        ref([src, dst], tables['methods'], loc)
        if src == dst:
            issue('error', 'self_edge', loc, '补充关系不能指向自身')
        if kind not in ('implementation', 'evaluation'):
            issue('error', 'support_type', loc, '仅支持实现依赖和评测借鉴')
        elif isinstance(src, str) and isinstance(dst, str):
            key = (src, dst, kind)
            if key in support_pairs:
                issue('error', 'duplicate_support', loc, '请合并同一用途的依据')
            support_pairs.add(key)
        ev = sources(row, loc)
        if (row.get('verification') != 'verified' or row.get('claim_basis') != 'fact'
                or not all(isinstance(row.get(k), str) and row[k].strip() for k in ('basis', 'description'))
                or not any(support_evidence(kind, x) for x in ev)):
            issue('error', 'support_evidence', loc, '实现依赖须定位官方代码，评测借鉴须定位论文正文')
    if 'target_method_id' in meta:
        target = meta['target_method_id']
        loc = 'metadata.target_method_id'
        if not isinstance(target, str) or target not in tables['methods']:
            issue('error', 'trace_target', loc, '单篇回溯的目标方法不存在')
        elif not has_paper_evidence(tables['methods'][target]):
            issue('error', 'trace_seed', loc, '请先核对目标论文并记录摘要或正文依据')
        if 'trace_intensity' in meta:
            level = meta['trace_intensity']
            if not isinstance(level, str) or level not in TRACE_LEVELS:
                issue('error', 'trace_intensity', 'metadata', '回溯强度须为 quick、deep 或 extended')
            elif not errors:
                direct, outside, unknown = trace_sources(data)
                if unknown:
                    issue('warning', 'trace_sources', 'papers', f'有 {unknown} 篇入图论文尚未与目标论文的文末书目核对')
                if direct and not outside and not unknown and level != 'quick':
                    issue('warning', 'trace_scope', 'papers', '入图论文均在原文书目内，请复查独立检索结果并说明取舍')
        for mid, method in tables['methods'].items():
            if mid != target and not has_paper_evidence(method):
                issue('error', 'trace_candidate', 'methods.' + mid, '未核对原文或摘要的工作请保留在候选文件中')
            elif ('trace_intensity' in meta and (mid != target or len(tables['methods']) > 1)
                  and not any(primary_text(e) for e in method.get('evidence') or [])):
                issue('error', 'trace_full_text', 'methods.' + mid, '多篇回溯图中的每个方法须有正文依据，仅读摘要的工作保留在候选中')
        if any(not verified_technical(e) for e in tables['edges'].values()):
            issue('error', 'trace_edge', 'edges', '独立回溯仅画有原文依据的技术关系，其他线索保留在候选文件中')
        if not any(target in (e.get('source'), e.get('target')) for e in tables['edges'].values()):
            issue('warning', 'trace_gap', loc, '目标尚无可核实的关系，请说明检索范围和缺口')
    if len(tables['methods']) >= 20:
        connected = {nid for e in tables['edges'].values() for nid in (e.get('source'), e.get('target')) if nid in tables['methods']}
        isolated = len(tables['methods']) - len(connected)
        if isolated > len(tables['methods']) * 0.5:
            issue('warning', 'isolated_methods_high', 'edges', f'孤立方法占比偏高（{isolated}/{len(tables["methods"])}），请核查新增批次是否遗漏有依据的关系，勿无依据强连')
    if not meta.get('is_synthetic') and len(tables['methods']) >= 15 and isinstance(meta.get('search_cutoff'), str) and len(meta['search_cutoff']) >= 4 and meta['search_cutoff'][:4].isdigit():
        cov = coverage_summary(data)
        empty_recent = [r['name'] for r in cov['rows'] if r['total'] > 0 and sum(r['recent'].values()) == 0]
        if empty_recent:
            issue('warning', 'recent_coverage_gap', 'methods', f"以下一级方向在近三年({cov['recent_years'][0]}–{cov['recent_years'][-1]})收录为 0，请核查是否遗漏近年补检：{', '.join(empty_recent)}")
    rounds = meta.get('study_rounds', [])
    if not isinstance(rounds, list):
        issue('error', 'study_round', 'metadata', '调研轮次须为数组')
        rounds = []
    seen_rounds = set()
    for index, r in enumerate(rounds):
        loc = f'metadata.study_rounds[{index}]'
        if (not isinstance(r, dict) or not isinstance(r.get('id'), str) or not r['id'].strip()
                or r['id'] in seen_rounds or not r.get('date') or not date_ok(r['date'])
                or not isinstance(r.get('inputs'), list) or not r['inputs']
                or not isinstance(r.get('review'), list) or not r['review']
                or not isinstance(r.get('added', {}), dict)):
            issue('error', 'study_round', loc, '须记录本轮批次、日期、输入论文和分支判断')
            continue
        seen_rounds.add(r['id'])
        if 'assessment' in r or 'audit' in r:
            try:
                from review_atlas import assess
                record, summary = r['audit'], r['assessment']
                tax = record['taxonomy']
                if (tax['decision'] not in ('keep', 'revise') or not isinstance(tax['reason'], str)
                        or not isinstance(summary['checked'], int) or not isinstance(summary['moved'], list)
                        or not record['branches'] or summary['branches'] != [
                            assess(b, tables['methods']) for b in record['branches']]):
                    raise ValueError('复审摘要不匹配')
            except (AttributeError, KeyError, TypeError, ValueError):
                issue('error', 'assessment', loc, '复审记录不完整或与核验摘要不符')
        if ('archived_groups' in r and not isinstance(r['archived_groups'], dict)
                or r.get('restored') and not r.get('archived_groups')):
            issue('error', 'archive', loc, '旧分类快照无效')
        ref(r['inputs'], tables['papers'], loc)
        covered = set()
        for entry in r['review']:
            if (not isinstance(entry, dict) or not isinstance(entry.get('finding'), str)
                    or not entry['finding'].strip() or not isinstance(entry.get('methods'), list)
                    or not entry['methods'] or not isinstance(entry.get('question', ''), str)
                    or not isinstance(entry.get('resolves', []), list)
                    or any(not isinstance(q, str) or not q.strip() for q in entry.get('resolves', []))):
                issue('error', 'branch_review', loc, '分支判断须说明依据哪些工作修订了什么认识')
                continue
            archived = r.get('archived_groups', {}) if r.get('restored') else {}
            if not isinstance(archived, dict):
                archived = {}
            ref([entry.get('group_id')], {**tables['groups'], **archived}, loc)
            ref(entry['methods'], tables['methods'], loc)
            for mid in entry['methods']:
                m = tables['methods'].get(mid) if isinstance(mid, str) else None
                if m and isinstance(m.get('paper_ids'), list):
                    covered.update(pid for pid in m['paper_ids'] if isinstance(pid, str))
        if any(not isinstance(p, str) or p not in covered for p in r['inputs']):
            issue('error', 'branch_review', loc, '每篇补充论文须参与至少一项判断')
    targets = set()
    for tid, t in tables['research_tracks'].items():
        loc = 'research_tracks.' + tid
        ref(t.get('method_ids', []), tables['methods'], loc)
        if t.get('atlas_trace'):
            checks = t.get('reference_checks')
            target = t.get('target_method_id')
            if (not isinstance(target, str) or target in targets or not isinstance(checks, dict)
                    or not isinstance(t.get('method_ids'), list)
                    or any(not isinstance(v, bool) for v in checks.values())
                    or t.get('intensity', 'deep') not in tuple(TRACE_LEVELS)):
                issue('error', 'track_checks', loc, '起点、强度或逐篇书目核对记录无效')
            else:
                targets.add(target)
                ref(list(checks), tables['papers'], loc)
            ref(t.get('parallel', []), tables['methods'], loc)
            if not errors and target in tables['methods']:
                unknown = track_sources(data, t)[2]
                if unknown:
                    issue('warning', 'trace_sources', loc, f'本专题有 {unknown} 篇尚未核对起点书目')
                for mid in t['method_ids']:
                    if not any(primary_text(e) for e in (tables['methods'][mid].get('evidence') or [])):
                        issue('error', 'trace_full_text', loc, '回溯成员须有正文依据 ' + mid)
        if 'target_method_id' in t:
            target = t['target_method_id']
            if not isinstance(target, str) or not isinstance(t.get('method_ids'), list) or target not in t['method_ids']:
                issue('error', 'track_target', loc, '目标方法必须是专题成员')
        if 'global_edge_ids' in t:
            ref(t['global_edge_ids'], tables['edges'], loc + '.global_edge_ids')
            if t.get('target_method_id') and isinstance(t['global_edge_ids'], list):
                for eid in t['global_edge_ids']:
                    edge = tables['edges'].get(eid) if isinstance(eid, str) else None
                    if edge and not verified_technical(edge):
                        issue('warning', 'trace_edge_omitted', loc, '专题自动隐藏非技术关系或未核关系')
                    if edge and isinstance(t.get('method_ids'), list) and any(
                            edge[k] not in t['method_ids'] for k in ('source', 'target') if k in edge):
                        issue('error', 'track_edge_membership', loc, '专题关系两端须在专题内')
        gs = t.get('groups', [])
        assignments, edges = t.get('assignments', []), t.get('edges', [])
        if not all(isinstance(a, list) and all(isinstance(x, dict) for x in a) for a in (gs, assignments, edges)):
            issue('error', 'track_shape', loc, '专题分类、归属及边必须为对象数组')
            continue
        gm = group_check(gs, loc + '.groups')
        assigned = set()
        for a in assignments:
            ref([a.get('method')], tables['methods'], loc)
            ref(a.get('memberships', []), gm, loc)
            if a.get('method') in assigned or a.get('method') not in t.get('method_ids', []):
                issue('error', 'track_assignment', loc, '专题归属重复或不属于专题成员')
            assigned.add(a.get('method'))
            if a.get('primary') not in gm or a.get('primary') not in a.get('memberships', []):
                issue('error', 'track_primary', loc, '专题主归属无效')
        if gm and assigned != set(t.get('method_ids', [])):
            issue('error', 'track_coverage', loc, '专题路线未覆盖所有成员')
        edge_check(edges, loc + '.edges')
        for e in edges:
            if any(e.get(k) not in t.get('method_ids', []) for k in ('source', 'target')):
                issue('error', 'track_edge_membership', loc, '专题边端点不在专题成员中')
    for candidate in duplicate_candidates(data):
        issue('warning', 'duplicate_candidate', 'papers', f"{candidate['kind']}: {candidate['paper_ids']}")
    def scan(x, loc):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == 'legacy':
                    continue
                if isinstance(v, str) and k in {'url', 'source_url'} and v:
                    if not valid_url(v):
                        issue('error', 'unsafe_url', loc + '.' + k, '只允许有效 http/https URL')
                    elif x.get('url_status') != 'verified':
                        issue('warning', 'url_unchecked', loc + '.' + k, '未记录实际链接访问核验')
                if k == 'checked_at' and not date_ok(v):
                    issue('error', 'date', loc + '.' + k, '核验日期无效')
                scan(v, loc + '.' + k)
        elif isinstance(x, list):
            for i, v in enumerate(x):
                scan(v, f'{loc}[{i}]')
    scan(data, '$')
    return dict(ok=not errors, errors=errors, warnings=warnings,
                counts={k: len(v) for k, v in tables.items()},
                scope='结构和证据字段校验；未进行在线链接访问或学术真实性复核')

def view_model(data):
    papers = {p['id']: p for p in data['papers']}
    methods = []
    for m in data['methods']:
        ps = [papers[i] for i in m['paper_ids']]
        p = ps[0]
        dates = sorted(x['first_public_date'] for x in ps if x.get('first_public_date'))
        legacy = m.get('legacy', {})
        row = dict(legacy)
        row.update(m)
        row.update(title=p['title'], authors=p.get('authors', []), papers=ps,
                   date=dates[0] if dates else '时间待核', group=m['primary_group'],
                   url=p.get('url'), tech=m.get('mechanism'), limit=m.get('limitations'),
                   references=m.get('provenance', []), dateBasis=p.get('date_basis', ''),
                   dateAudit=legacy.get('dateAudit'), publication=legacy.get('publication'))
        methods.append(row)
    groups = [dict(g, desc=g.get('definition', ''), index=g.get('index', i)) for i, g in enumerate(data['groups'])]
    def edge(e):
        return dict(e, label=e.get('description', ''), evidenceText='；'.join(x.get('summary', '') for x in e.get('evidence', [])),
                    url=next((x.get('url') for x in e.get('evidence', []) if x.get('url')), ''), origin=e.get('claim_basis'))
    tracks = []
    for t in data['research_tracks']:
        if t.get('enabled', True):
            tracks.append(dict(t, groups=[dict(g, desc=g.get('definition', ''), index=g.get('index', i)) for i,g in enumerate(t.get('groups', []))],
                               edges=[edge(e) for e in t.get('edges', [])]))
    return dict(methods=methods, groups=groups, edges=[edge(e) for e in data['edges']],
                surveys=data['surveys'], tracks=tracks, metadata=data['metadata'], canonical=data)

def html_payload(data):
    """Slim single-source payload embedded in HTML; the viewer hydrates view models client-side."""
    return dict(canonical=data)

def coverage_summary(data):
    """Compute top-level group x recent 3-year method coverage (by primary group)."""
    meta = data.get('metadata') if isinstance(data, dict) else {}
    cutoff = meta.get('search_cutoff') if isinstance(meta, dict) else None
    cutoff_year = int(cutoff[:4]) if isinstance(cutoff, str) and len(cutoff) >= 4 and cutoff[:4].isdigit() else None
    papers = {p['id']: p for p in data.get('papers', []) if isinstance(p, dict) and isinstance(p.get('id'), str)}
    groups = [g for g in data.get('groups', []) if isinstance(g, dict) and isinstance(g.get('id'), str)]
    gmap = {g['id']: g for g in groups}
    roots = [g for g in groups if not g.get('parent_id') or g.get('parent_id') not in gmap]
    if cutoff_year is None:
        ys = [int(p['first_public_date'][:4]) for p in papers.values()
              if isinstance(p.get('first_public_date'), str) and len(p['first_public_date']) >= 4 and p['first_public_date'][:4].isdigit()]
        cutoff_year = max(ys) if ys else dt.date.today().year
    recent = [str(cutoff_year - 2), str(cutoff_year - 1), str(cutoff_year)]
    rows = {r['id']: dict(id=r['id'], name=r.get('name', r['id']), total=0, earlier=0, unknown=0, recent={y: 0 for y in recent}) for r in roots}
    for m in data.get('methods', []):
        if not isinstance(m, dict):
            continue
        gid = m.get('primary_group')
        if gid not in gmap:
            continue
        root_id = gmap[gid].get('parent_id') if gmap[gid].get('parent_id') in rows else gid
        if root_id not in rows:
            continue
        row = rows[root_id]
        ys = [papers[pid]['first_public_date'] for pid in (m.get('paper_ids') or [])
              if pid in papers and isinstance(papers[pid].get('first_public_date'), str) and len(papers[pid]['first_public_date']) >= 4]
        if ys and isinstance(cutoff, str) and cutoff and min(ys)[:len(cutoff)] > cutoff:
            continue
        row['total'] += 1
        y = min(ys)[:4] if ys else None
        if not y:
            row['unknown'] += 1
        elif y in row['recent']:
            row['recent'][y] += 1
        elif y < recent[0]:
            row['earlier'] += 1
    return dict(recent_years=recent, rows=list(rows.values()))

def merge_papers(data, plan):
    result = copy.deepcopy(data)
    by_id = {p['id']: p for p in result['papers']}
    if not isinstance(plan, dict) or not plan or any(not isinstance(k, str) or not isinstance(v, str) for k, v in plan.items()):
        raise ValueError('合并计划必须为非空 old_id: retained_id 对象')
    if any(k not in by_id or v not in by_id or k == v or v in plan for k, v in plan.items()):
        raise ValueError('合并计划有无效 ID、自合并或链式映射；请直接映射至保留 ID')
    # Do not silently resolve conflicting metadata; user resolves it before planning.
    clusters = {}
    for old, kept in plan.items():
        clusters.setdefault(kept, [by_id[kept]]).append(by_id[old])
    for kept, cluster in clusters.items():
        reviewed = [p for p in cluster if p.get('recognition')]
        if reviewed and any(p.get('recognition') != reviewed[0]['recognition']
                            or p.get('venue') != reviewed[0].get('venue') for p in reviewed):
            raise ValueError(f'{kept}: 发表或获奖依据不同，先核对版本及奖项')
        if reviewed and cluster[0].get('venue') and cluster[0]['venue'] != reviewed[0].get('venue'):
            raise ValueError(f'{kept}: 请保留与发表证据一致的版本')
        if len({p['seed_reference'] for p in cluster if p.get('seed_reference') is not None}) > 1:
            raise ValueError(f'{kept}: 目标论文书目核对结论冲突，先人工核对')
        for field, normalizer in [('doi', doi_key), ('arxiv_id', arxiv_key)]:
            values = {normalizer(p.get(field)) for p in cluster if p.get(field)}
            if len(values) > 1:
                raise ValueError(f'{kept}: {field} 存在冲突，先人工核对')
    for old, kept in plan.items():
        a, b = by_id[old], by_id[kept]
        b.setdefault('merged_records', []).append(copy.deepcopy(a))
        b['previous_ids'] = list(dict.fromkeys(b.get('previous_ids', []) + [old] + a.get('previous_ids', [])))
        for key, value in a.items():
            if key == 'seed_reference' and b.get(key) is None:
                b[key] = value
            elif key != 'id' and not b.get(key) and value:
                b[key] = value
        for key in ('provenance', 'evidence', 'aliases'):
            vals = b.get(key, []) + a.get(key, [])
            b[key] = list({json.dumps(x, sort_keys=True, ensure_ascii=False): x for x in vals}.values())
        if a.get('verification') != b.get('verification'):
            b['verification'] = 'pending'
    result['papers'] = [p for p in result['papers'] if p['id'] not in plan]
    for survey in result.get('surveys', []):
        for item in survey.get('references') or []:
            if isinstance(item, dict) and item.get('paper_id') in plan:
                item['paper_id'] = plan[item['paper_id']]
    for m in result['methods']:
        m['paper_ids'] = list(dict.fromkeys(plan.get(i, i) for i in m['paper_ids']))
        mark = m.get('milestone')
        if mark:
            mark['paper_id'] = plan.get(mark['paper_id'], mark['paper_id'])
    for r in result['metadata'].get('study_rounds', []):
        r['inputs'] = list(dict.fromkeys(plan.get(pid, pid) for pid in r['inputs']))
    for t in result['research_tracks']:
        if t.get('atlas_trace'):
            checks = {}
            for pid, flag in t['reference_checks'].items():
                key = plan.get(pid, pid)
                if key in checks and checks[key] != flag:
                    raise ValueError('同一专题的书目核对结果冲突 ' + key)
                checks[key] = flag
            t['reference_checks'] = checks
    result['metadata'].setdefault('paper_id_redirects', {}).update(plan)
    result['metadata'].setdefault('change_log', []).append(dict(action='merge_papers', redirects=plan))
    return result
