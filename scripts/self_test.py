"""Offline regression checks with synthetic and standalone examples."""
import copy
import csv
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from data_model import trace_sources, track_sources
from extend_atlas import extend
from review_relations import review
from investigate import run, schedule
from review_atlas import assess, blind, key, restore
from trace_paper import trace
from start_trace import identify, discover, start
from data_model import coverage_summary, read_json, validate, duplicate_candidates, merge_papers, arxiv_key
from build_html import build, recognition_notes
from export_bibliography import export, bib_escape

ROOT = Path(__file__).resolve().parent.parent

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.data = read_json(ROOT / 'assets' / 'example-data.json')
    def codes(self):
        return {e['code'] for e in validate(self.data)['errors']}
    def warn_codes(self):
        return {w['code'] for w in validate(self.data)['warnings']}
    def paper_honors(self):
        p = self.data['papers'][0]
        rec = dict(checked_at='2026-09-02', venue_url='https://example.org/proceedings',
                   presentation='Oral', presentation_url='https://example.org/program',
                   award_sources=['https://example.org/awards'],
                   awards=[dict(kind='award', name='Best Paper', year=2025, issuer='Example',
                                award_url='https://example.org/winner'),
                           dict(kind='nomination', name='Technical Prize', year=2026, issuer='Example',
                                award_url='https://example.org/nominee')])
        p.update(venue='Example 2025', publication_status='published', recognition=rec)
        return rec

    def test_paper_honors_exports_and_counts(self):
        rec = self.paper_honors()
        self.assertFalse(self.codes())
        notes = '\n'.join(recognition_notes(self.data))
        self.assertIn('确认获奖 1 项、提名 1 项', notes)
        with tempfile.TemporaryDirectory() as d:
            export(self.data, d)
            with open(Path(d)/'bibliography.csv', encoding='utf-8-sig', newline='') as fp:
                row = next(csv.DictReader(fp))
            self.assertEqual(row['presentation'], 'Oral')
            self.assertEqual(row['awards'], 'Example 2025 · Best Paper')
            self.assertEqual(row['nominations'], 'Example 2026 · Technical Prize')
            bib = (Path(d)/'bibliography.bib').read_text(encoding='utf8')
            self.assertIn('Nominated: Example 2026 · Technical Prize', bib)
        rec['awards'] = []
        self.assertIn('确认获奖 0 项', '\n'.join(recognition_notes(self.data)))

    def test_publication_cannot_imply_an_award(self):
        for change in [dict(name='Highlight'), dict(name='Oral Presentation'), dict(name='ICCV 2025 Highlight'), dict(kind='poster'),
                       dict(award_url=''), dict(issuer=''), dict(year=2030)]:
            rec = self.paper_honors()
            rec['awards'][0].update(change)
            self.assertIn('recognition', self.codes())
        rec = self.paper_honors()
        rec['awards'].append(dict(rec['awards'][0], kind='nomination'))
        self.assertIn('recognition', self.codes())

    def test_recognition_requires_sources_and_date(self):
        for change in [dict(checked_at=''), dict(checked_at='2026'), dict(presentation_url=None),
                       dict(venue_url='file:///test'), dict(award_sources=['bad']), dict(awards={})]:
            self.paper_honors().update(change)
            self.assertIn('recognition', self.codes())
        self.paper_honors()
        self.data['papers'][0]['venue'] = 'arXiv 2025'
        self.assertIn('recognition', self.codes())

    def test_merge_does_not_drop_paper_awards(self):
        self.paper_honors()
        a, b = self.data['papers'][:2]
        b.update(copy.deepcopy(a), id='duplicate')
        b['recognition']['awards'] = []
        with self.assertRaisesRegex(ValueError, '获奖依据'):
            merge_papers(self.data, {'duplicate':a['id']})

    def test_example_is_structurally_valid(self):
        self.assertFalse(validate(self.data)['errors'])
        self.assertTrue(self.data['metadata']['is_synthetic'])
    def test_missing_id(self):
        del self.data['papers'][0]['id']
        self.assertIn('id', self.codes())
    def test_duplicate_id(self):
        self.data['methods'].append(copy.deepcopy(self.data['methods'][0]))
        self.assertIn('duplicate_id', self.codes())
    def test_broken_reference(self):
        self.data['edges'][0]['target'] = 'missing'
        self.assertIn('dangling_reference', self.codes())
    def test_invalid_relation(self):
        self.data['edges'][0]['type'] = 'similar'
        self.assertIn('edge_type', self.codes())
    def test_no_verified_inference(self):
        self.data['edges'][0]['verification'] = 'verified'
        self.assertIn('unsupported_verified_edge', self.codes())
    def test_verified_edge_requires_original_fulltext(self):
        e = self.data['edges'][0]
        e.update(verification='verified', claim_basis='fact')
        self.assertIn('unsupported_verified_edge', self.codes())
        e['evidence'] = [dict(source_type='primary_paper', access_level='full_text', source_id='test-only-primary', locator='Sec 3', summary='TEST FIXTURE', checked_at='2026-11-11')]
        self.assertNotIn('unsupported_verified_edge', self.codes())
    def test_calendar_date(self):
        self.data['papers'][0]['first_public_date'] = '2025-02-29'
        self.assertIn('date', self.codes())
    def test_unsafe_url(self):
        self.data['papers'][0]['url'] = 'javascript:alert(1)'
        self.assertIn('unsafe_url', self.codes())
    def test_group_cycle(self):
        self.data['groups'][0]['parent_id'] = 'adaptive'
        self.assertIn('hierarchy', self.codes())
    def test_wrong_primary_membership(self):
        self.data['methods'][0]['group_ids'] = ['optimization']
        self.assertIn('primary_membership', self.codes())
    def test_arxiv_versions_share_identity(self):
        self.assertEqual(arxiv_key('https://arxiv.org/abs/2301.12345v2'), arxiv_key('2301.12345v1'))
    def test_deduplicate_does_not_mutate(self):
        p = copy.deepcopy(self.data['papers'][0]); p['id'] = 'p-copy'
        self.data['papers'].append(p)
        before = copy.deepcopy(self.data)
        self.assertTrue(duplicate_candidates(self.data))
        self.assertEqual(before, self.data)
    def test_merge_keeps_id_and_retargets_methods(self):
        p = copy.deepcopy(self.data['papers'][0]); p['id'] = 'p-copy'
        self.data['papers'].append(p)
        self.data['methods'][1]['paper_ids'] = ['p-copy']
        merged = merge_papers(self.data, {'p-copy': 'p-alpha'})
        self.assertEqual(merged['methods'][1]['paper_ids'], ['p-alpha'])
        self.assertEqual(merged['papers'][0]['id'], 'p-alpha')
        self.assertEqual(merged['papers'][0]['merged_records'][0]['id'], 'p-copy')
        self.assertFalse(validate(merged)['errors'])
        self.assertEqual(len(self.data['papers']), 5)
    def test_merge_rejects_conflicting_identifiers(self):
        self.data['papers'][0]['doi'] = '10.1234/a'
        self.data['papers'][1]['doi'] = '10.1234/b'
        with self.assertRaises(ValueError):
            merge_papers(self.data, {'p-beta': 'p-alpha'})
    def test_strict_rejects_unverified_example(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                build(self.data, Path(d) / 'map.html', strict=True)
    def test_html_embed_does_not_execute_data(self):
        payload = '</script><script>window.INJECTED=1</script>'
        self.data['methods'][0]['name'] = payload
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / 'map.html'; build(self.data, target)
            self.assertNotIn(payload, target.read_text(encoding='utf-8'))
            embedded = target.read_text(encoding='utf-8').split('type="application/json">', 1)[1].split('</script>', 1)[0]
            self.assertEqual(json.loads(embedded)['canonical']['methods'][0]['name'], payload)
            self.assertTrue((Path(d) / 'unresolved.json').exists())
    def test_bibliography_safe_and_paper_level(self):
        self.data['papers'][0]['title'] = '=1+2'
        with tempfile.TemporaryDirectory() as d:
            export(self.data, d)
            with open(Path(d) / 'bibliography.csv', encoding='utf-8-sig', newline='') as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[0]['title'], "'=1+2")
            bib = (Path(d) / 'bibliography.bib').read_text(encoding='utf-8')
            self.assertEqual(bib.count('@misc{'), 4)
            self.assertIn(r'\&', bib_escape('A&B'))
    def test_rebuild_preserves_canonical(self):
        with tempfile.TemporaryDirectory() as d:
            build(self.data, Path(d) / 'map.html')
            self.assertEqual(read_json(Path(d) / 'project-data.json'), self.data)
    def test_build_rejects_bad_data(self):
        self.data['edges'][0]['source'] = 'missing'
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                build(self.data, Path(d) / 'map.html')
    def test_problem_equals_mechanism_warns(self):
        self.data['methods'][0]['problem'] = self.data['methods'][0]['mechanism']
        self.assertIn('problem_equals_mechanism', self.warn_codes())
    def test_duplicate_edge_pair_warns(self):
        dup = copy.deepcopy(self.data['edges'][0])
        dup['id'] = 'e-dup-theme'
        dup['type'] = 'theme'
        self.data['edges'].append(dup)
        self.assertIn('duplicate_edge_pair', self.warn_codes())
    def test_group_order_fragmented_warns(self):
        self.data['groups'].append(dict(
            id='rep-sub-2', name='二级分散子类', parent_id='representation',
            definition='测试', problem='测试', rationale='测试', representative_method_ids=[], index=3
        ))
        self.assertIn('group_order_fragmented', self.warn_codes())
    def test_reverse_date_edge_warns(self):
        self.data['edges'][0]['source'], self.data['edges'][0]['target'] = 'm-gamma', 'm-alpha'
        self.assertIn('reverse_date_edge', self.warn_codes())
    def test_title_only_fact_edge_warns(self):
        self.data['edges'][0]['claim_basis'] = 'fact'
        self.assertIn('title_only_fact_edge', self.warn_codes())
    def test_html_payload_is_slim_canonical(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / 'map.html'; build(self.data, target)
            embedded = json.loads(target.read_text(encoding='utf-8').split('type="application/json">', 1)[1].split('</script>', 1)[0])
            self.assertEqual(set(embedded.keys()), {'canonical'})
            self.assertEqual(embedded['canonical'], self.data)
    def test_bibtex_protects_title_case(self):
        self.data['papers'][0]['title'] = '3DGS-SLAM via NeRF'
        with tempfile.TemporaryDirectory() as d:
            export(self.data, d)
            bib = (Path(d) / 'bibliography.bib').read_text(encoding='utf-8')
            self.assertIn('title = {{3DGS-SLAM via NeRF}}', bib)
    def test_recent_coverage_gap_and_report_table(self):
        d = copy.deepcopy(self.data)
        d['metadata']['is_synthetic'] = False
        d['metadata']['search_cutoff'] = '2026-11-22'
        # Expand to 15 older methods (2018) so recent 3-year window (2024-2026) is empty for representation
        for i in range(12):
            m = copy.deepcopy(d['methods'][0])
            m['id'] = f'm-old-{i}'
            d['methods'].append(m)
        warns = {w['code'] for w in validate(d)['warnings']}
        self.assertIn('recent_coverage_gap', warns)
        with tempfile.TemporaryDirectory() as tmp:
            build(d, Path(tmp) / 'map.html')
            report_md = (Path(tmp) / 'verification-report.md').read_text(encoding='utf-8')
            self.assertIn('## 一级方向 × 近年覆盖', report_md)
            self.assertIn('| 表示机制 |', report_md)

    def test_cutoff_excludes_future_work(self):
        rows = coverage_summary(self.data)['rows']
        self.assertEqual(sum(x['total'] for x in rows), 4)
        self.assertEqual(sum(x['recent']['2026'] for x in rows), 0)
        self.data['papers'][2]['first_public_date'] = '2026-11-12'
        self.assertEqual(sum(x['total'] for x in coverage_summary(self.data)['rows']), 4)

    def test_legacy_project_accepts_missing_options(self):
        for m in self.data['methods']:
            m.pop('reproduction', None)
            m.pop('milestone', None)
        self.assertFalse(self.codes())

    def test_milestone_point_must_be_one_nonempty_line(self):
        mark = self.data['methods'][0]['milestone']
        for bad in (None, [], ' ', '两行\n说明', '一句。另一句。'):
            with self.subTest(point=bad):
                mark['point'] = bad
                self.assertIn('milestone_point', self.codes())
        mark['point'] = '模拟实验的平均误差从 7.64 降至 3.53。'
        self.assertFalse(self.codes())

    def test_legacy_milestone_retains_reason_and_evidence(self):
        mark = self.data['methods'][0]['milestone']
        del mark['point']
        self.assertFalse(self.codes())
        with tempfile.TemporaryDirectory() as folder:
            build(self.data, Path(folder) / 'index.html')
            saved = read_json(Path(folder) / 'project-data.json')
            self.assertEqual(mark, saved['methods'][0]['milestone'])

    def test_published_milestones_have_consistent_points(self):
        points = {}
        for example in ('3dgs', 'scaffold-gs'):
            data = read_json(ROOT / 'examples' / example / 'project-data.json')
            titles = {p['id']: p['title'] for p in data['papers']}
            for method in data['methods']:
                mark = method.get('milestone') or {}
                if mark.get('verification') != 'verified':
                    continue
                title = titles[mark['paper_id']]
                point = mark['point']
                with self.subTest(example=example, title=title):
                    self.assertEqual(point.count('。'), 1)
                    self.assertTrue(point.endswith('。'))
                    self.assertNotIn(point, (mark['reason'], method.get('mechanism')))
                    self.assertEqual(points.setdefault(title, point), point)

    def test_mark_references_a_method_paper(self):
        self.data['methods'][0]['milestone']['paper_id'] = 'p-beta'
        self.assertIn('milestone', self.codes())

    def test_origin_requires_prior_work_and_independent_adoption(self):
        mark = self.data['methods'][0]['milestone']
        mark['evidence'].pop()
        self.assertIn('milestone_evidence', self.codes())
        mark['kind'] = 'branch'
        self.assertFalse(self.codes())
        mark['evidence'] = [e for e in mark['evidence'] if e['role'] != 'prior_art']
        self.assertIn('milestone_evidence', self.codes())

    def test_same_paper_cannot_replicate_itself(self):
        mark = self.data['methods'][2]['milestone']
        for e, path in zip(mark['evidence'], ('html/2401.00001v1#S1', 'pdf/2401.00001v2.pdf')):
            e['url'] = 'https://arxiv.org/' + path
        self.assertIn('milestone_evidence', self.codes())
        mark.update(verification='disputed', evidence=[])
        self.assertFalse(self.codes())
        self.assertIn('milestone_pending', self.warn_codes())

    def test_abstract_cannot_confirm_breakthrough(self):
        self.data['methods'][2]['milestone']['evidence'][0]['access_level'] = 'abstract'
        self.assertIn('milestone_evidence', self.codes())

    def test_merge_retargets_mark_and_survey(self):
        merged = merge_papers(self.data, {'p-alpha': 'p-beta'})
        self.assertEqual(merged['methods'][0]['milestone']['paper_id'], 'p-beta')
        self.assertEqual(merged['surveys'][0]['references'][0]['paper_id'], 'p-beta')
        self.assertFalse(validate(merged)['errors'])

    def test_star_count_needs_dated_github_source(self):
        code = dict(status='official', url='https://github.com/example/demo', stars=0)
        self.data['methods'][0]['reproduction'] = dict(code=code)
        self.assertIn('star_snapshot', self.codes())
        code['checked_at'] = '2026-11-11'
        self.assertFalse(self.codes())
        code['url'] = 'https://example.org'
        self.assertIn('star_snapshot', self.codes())
        code['stars'] = -1
        self.assertIn('resource_number', self.codes())

    def test_optional_prices_and_invalid_counts(self):
        r = self.data['methods'][2]['reproduction']
        model = r['calls']['models'][0]
        del model['input_usd_per_million']
        r['training'] = [dict(name='trial', basis='synthetic', gpus=2, minutes=12.5)]
        self.assertFalse(self.codes())
        for row, field, value in [(model,'retries',-1), (model,'agents',1.1), (model,'rounds',False),
                                  (model,'output_tokens',None), (r['calls'],'tasks',0),
                                  (r['training'][0],'gpu_hour_cny',-2)]:
            saved = row.get(field)
            row[field] = value
            self.assertIn('resource_number', self.codes())
            row[field] = saved

    def test_metadata_only_and_repeated_analysis(self):
        self.data['metadata']['is_synthetic'] = False
        m = self.data['methods'][0]
        m['contributions'] = m['mechanism']
        m['evidence'] = [dict(field='mechanism', source_id='x', access_level='metadata')]
        self.assertTrue({'metadata_only_method','repeated_analysis','analysis_source'} <= self.warn_codes())
        m['verification'] = 'verified'
        self.assertIn('unsupported_analysis', self.warn_codes())

    def verify_edge(self, index):
        e = self.data['edges'][index]
        e.update(verification='verified', claim_basis='fact',
                 evidence=[dict(source_type='primary_paper', access_level='full_text',
                                source_id='test', locator='§2', summary='fixture', checked_at='2026-11-11')])
        return e

    def test_trace_does_not_cross_pending_edge(self):
        self.verify_edge(1)
        self.assertEqual(trace(self.data,'m-alpha')['method_ids'], ['m-alpha'])
        e = self.verify_edge(0)
        e['evidence'][0]['access_level'] = 'abstract'
        self.assertEqual(trace(self.data,'m-alpha')['global_edge_ids'], [])
        self.assertEqual(trace(self.data,'m-beta')['global_edge_ids'], ['e-2'])

    def test_trace_directions_depth_and_parallel(self):
        for i in range(4):
            self.verify_edge(i)
        before = copy.deepcopy(self.data)
        t = trace(self.data, 'm-beta', parallel=['m-delta'])
        self.assertEqual(t['global_edge_ids'], ['e-1', 'e-2'])
        self.assertNotIn('m-alpha-module', t['method_ids'])
        self.assertIn('m-delta', t['method_ids'])
        self.assertEqual(trace(self.data,'m-alpha',depth=1)['global_edge_ids'], ['e-1'])
        self.assertEqual(before,self.data)
        self.data['research_tracks'].append(t)
        self.assertFalse(self.codes())
        t['target_method_id'] = 'm-alpha-module'
        self.assertIn('track_target', self.codes())

    def test_trace_cycle_stops_and_theme_is_not_a_path(self):
        for i in (0,1,3):
            self.verify_edge(i)
        self.data['edges'].append(dict(self.data['edges'][1], id='cycle', source='m-gamma', target='m-alpha'))
        t = trace(self.data,'m-alpha')
        self.assertEqual(t['method_ids'], ['m-alpha','m-beta','m-gamma'])
        with self.assertRaises(ValueError):
            trace(self.data,'unknown')

    def test_seed_needs_no_existing_project_but_requires_a_read(self):
        data = start(identify('A single paper'), name='Seed')
        self.assertEqual(data['metadata']['target_method_id'], 'seed')
        self.assertEqual(data['edges'], [])
        self.assertEqual(data['metadata']['search_log'], [])
        self.assertIn('trace_seed', {e['code'] for e in validate(data)['errors']})
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                build(data, Path(folder) / 'index.html')
        data['methods'][0]['evidence'] = [dict(source_type='primary_paper', access_level='abstract',
            source_id='fixture', checked_at='2026-12-29', locator='Abstract', summary='Fixture')]
        report = validate(data)
        self.assertTrue(report['ok'])
        self.assertIn('trace_gap', {w['code'] for w in report['warnings']})

    def test_seed_inputs_and_private_pdf(self):
        self.assertEqual(identify('https://arxiv.org/pdf/2312.00109v1.pdf')['arxiv_id'], '2312.00109')
        self.assertEqual(identify('https://doi.org/10.1234/ABC')['doi'], '10.1234/abc')
        self.assertEqual(identify('https://example.org/paper', 'Title')['title'], 'Title')
        with tempfile.TemporaryDirectory() as tmp:
            paper = Path(tmp) / 'private-file.pdf'
            paper.write_bytes(b'%PDF-1.7\n')
            ref = identify(str(paper))
            self.assertNotIn(str(paper), json.dumps(ref))
            self.assertTrue(discover(ref, get=lambda url: self.fail(url))['gaps'])
            with self.assertRaises(ValueError):
                start(ref)
            data = start(identify(str(paper), 'Read from PDF'))
            self.assertNotIn('private-file', json.dumps(data))
            self.assertEqual(data['papers'][0]['title'], 'Read from PDF')

    def test_discovery_does_not_create_papers_or_edges(self):
        work = dict(id='https://openalex.org/W123', title='Seed',
                    referenced_works=['ref'], related_works=['related'])
        results = iter([dict(results=[work]), dict(results=[dict(title='Cites seed')], meta=dict(count=100))])
        ref = identify('Seed')
        queue = discover(ref, get=lambda url: next(results))
        self.assertEqual(queue['references'], ['ref'])
        self.assertEqual(queue['citations'][0]['title'], 'Cites seed')
        self.assertTrue(queue['gaps'])
        project = start(ref)
        self.assertEqual((len(project['papers']), project['edges']), (1, []))

    def test_ambiguous_lookup_and_partial_index_failure(self):
        match = dict(title='Seed', id='https://openalex.org/W123', referenced_works=['before'])
        q = discover(identify('Seed'), get=lambda url: dict(results=[match, match]))
        self.assertTrue(q['gaps'])
        self.assertNotIn('match', q)
        def limited(url):
            if 'cites' in url:
                raise OSError('rate limited')
            return match
        q = discover(identify('2312.00109'), get=limited)
        self.assertEqual(q['references'], ['before'])
        self.assertTrue(q['gaps'])
        self.assertFalse(discover(identify('2312.00109', 'Different title'), get=limited)['references'])

    def test_standalone_project_requires_reviewed_nodes_and_edges(self):
        data = read_json(ROOT / 'examples' / 'scaffold-gs' / 'project-data.json')
        report = validate(data)
        self.assertFalse(report['errors'] or report['warnings'])
        self.assertEqual((len(data['methods']), len(data['edges'])), (5, 4))
        self.assertEqual(data['research_tracks'], [])
        data['metadata']['target_method_id'] = 'missing'
        data['methods'][0]['evidence'] = []
        data['edges'][0]['verification'] = 'pending'
        self.assertTrue({'trace_target','trace_edge','trace_candidate'} <= {e['code'] for e in validate(data)['errors']})

    def test_closed_code_needs_dated_statement(self):
        code = dict(status='not_open')
        self.data['methods'][0]['reproduction'] = dict(code=code)
        self.assertIn('code_statement', self.codes())
        code.update(source_url='https://example.org/statement', note='Fixture only', checked_at='2026-12-29')
        self.assertFalse(self.codes())
        code.update(url='https://example.org/repo')
        self.assertIn('code_statement', self.codes())

    def test_restricted_license_requires_source(self):
        code = dict(status='official', url='https://example.org/repo', openness='restricted')
        self.data['methods'][0]['reproduction'] = dict(code=code)
        self.assertIn('code_license', self.codes())
        code.update(license='Test only', license_url='https://example.org/terms')
        self.assertFalse(self.codes())
        code['status'] = 'third_party'
        self.assertIn('code_openness', self.codes())

    def test_missing_code_is_pending_in_report(self):
        with tempfile.TemporaryDirectory() as folder:
            build(self.data, Path(folder) / 'index.html')
            report = (Path(folder) / 'verification-report.md').read_text(encoding='utf-8')
            self.assertIn('待核查 3 项', report)
            self.assertIn('作者明确未开源 1 项', report)
            self.assertIn('未找到官方实现 1 项', report)
            self.assertIn('各方向的关键论文标注', report)
            self.assertIn('尚无复核记录', report)
            self.data['metadata']['search_log'].append({'milestone_review': {'representation': '抽查相关论文'}})
            build(self.data, Path(folder) / 'index.html')
            self.assertIn('抽查相关论文', (Path(folder) / 'verification-report.md').read_text(encoding='utf-8'))

class DiscoveryTests(unittest.TestCase):
    def test_independent_questions_resume_and_retry(self):
        plan = dict(intensity='quick', questions=[
            dict(branch=g, question=name, queries=[name], seed='W1')
            for g, name in [('a', 'texture'), ('a', 'lighting'), ('b', 'geometry')]])
        self.assertEqual([r['branch'] for r in schedule(plan)], ['a', 'b', 'a'])
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            first = run(plan, output, self.index, limit=1)
            self.assertEqual([i['status'] for i in first], ['awaiting_review', 'queued', 'queued'])
            self.assertEqual(read_json(output / first[0]['file'])['expanded'][0]['id'], 'W1')
            def failed(url):
                raise OSError('simulated outage')
            partial = run(plan, output, failed)
            self.assertEqual([i['status'] for i in partial], ['awaiting_review', 'incomplete', 'incomplete'])
            self.assertEqual(run(plan, output, self.index), partial)
            final = run(plan, output, self.index, retry_incomplete=True)
            self.assertTrue(all(r['status'] == 'awaiting_review' for r in final))
            self.assertEqual(len(list((output/'history').glob('*/*.json'))), 2)
        plan['questions'].append(dict(plan['questions'][0], branch='c', queries=[' TEXTURE ']))
        with self.assertRaises(ValueError):
            list(schedule(plan))

    @staticmethod
    def index(url):
        args = parse_qs(urlparse(url).query)
        if 'query.title' in args:
            return {'message': {'total-results': 1, 'items': [dict(title=['Other solution'], DOI='10.1000/b')]}}
        if 'filter' in args:
            field, values = args['filter'][0].split(':')
            if field == 'cites':
                return dict(results=[], meta=dict(count=0))
            return dict(results=[dict(id=w, title='Texture method '+w) for w in values.split('|')])
        if 'search' in args:
            return dict(results=[dict(id='W1', title='Seed', referenced_works=['W2'])])
        n = int(url.rsplit('W', 1)[1])
        return dict(id=f'W{n}', title=f'Texture method W{n}', referenced_works=['W1', f'W{n+1}'])

    def test_depth_limits_cycles_and_independent_search(self):
        for level, hops in [('quick', 1), ('deep', 3), ('extended', 5)]:
            with self.subTest(level=level):
                q = discover(identify('Seed'), get=self.index, intensity=level, queries=['Texture', 'texture'])
                self.assertEqual(q['queries'], ['texture'])
                self.assertEqual(q['summary']['max_hop'], hops)
                self.assertEqual([x['id'] for x in q['expanded']], [f'W{n+1}' for n in range(hops)])
                self.assertEqual(q['summary']['topic_hits'], 1)
                self.assertEqual(len(q['candidates']), hops + 1)
                self.assertNotIn('W1', [r.get('id') for r in q['candidates']])
                self.assertTrue(any(r.get('title') == 'Other solution' for r in q['candidates']))
                self.assertEqual(len([x for x in q['requests'] if 'cites' in x['url']]), hops)

    def test_width_spreads_across_queries_and_skips_retracted(self):
        def get(url):
            if 'search=' in url:
                return dict(results=[dict(id='W1', title='Seed', referenced_works=[f'W{i}' for i in range(2, 9)])])
            if 'ids.openalex' in url:
                return dict(results=[dict(id=f'W{i}', title='Texture' if i<8 else 'Rendering', is_retracted=i==2)
                                     for i in range(2, 9)])
            return self.index(url)
        q = discover(identify('Seed'), get=get, queries=['texture', 'rendering'])
        self.assertEqual([x['id'] for x in q['expanded'] if x['depth']==1], ['W3', 'W8', 'W4'])

    def test_anchors_and_query_budget(self):
        q = discover(identify('Seed'), get=self.index, anchors=['W8'], queries=['texture'])
        self.assertEqual(q['expanded'][1]['id'], 'W8')
        with self.assertRaises(ValueError):
            discover(identify('Seed'), get=self.index, anchors=['W8'], intensity='quick')
        with self.assertRaises(ValueError):
            discover(identify('Seed'), get=self.index, anchors=['arbitrary text'])

    def test_crossref_fallback_and_reference_recovery(self):
        def limited(url):
            if 'openalex' in url:
                raise HTTPError(url, 429, 'limited', {}, None)
            if 'query.title' in url:
                return self.index(url)
            return dict(message=dict(DOI='10.1000/a', title=['Seed'], reference=[
                dict(DOI='https://doi.org/10.1000/B'), dict(unstructured='Author. arXiv:1508.06576v2')]))
        q = discover(identify('10.1000/a'), get=limited, intensity='quick', queries=['material'])
        self.assertEqual(q['match']['title'], 'Seed')
        self.assertEqual(q['summary']['records'], 2)
        self.assertEqual(q['candidates'][1]['doi'], '10.48550/arxiv.1508.06576')
        self.assertEqual([s['route'] for s in q['candidates'][0]['sources']], ['reference', 'topic'])
        self.assertTrue(any('429' in g for g in q['gaps']))

    def test_page_budgets(self):
        def get(url):
            if 'cites' in url:
                page = int(parse_qs(urlparse(url).query)['page'][0])
                return dict(results=[dict(id=f'W{page*100+n}', title='Citing') for n in range(50)], meta=dict(count=200))
            if 'query.title' in url:
                start = int(parse_qs(urlparse(url).query)['offset'][0])
                return dict(message={'total-results': 200, 'items': [dict(DOI=f'10.1000/{start+n}', title=['Topic']) for n in range(50)]})
            return self.index(url)
        for level, count in [('quick', 50), ('deep', 100), ('extended', 200)]:
            q = discover(identify('Seed'), get=get, intensity=level, queries=['disjoint'])
            self.assertEqual(len(q['citations']), count)
            self.assertEqual(q['summary']['topic_hits'], count)
            self.assertEqual(any('页上限' in g for g in q['gaps']), count < 200)

    def test_distinct_origins_share_a_candidate(self):
        def get(url):
            if 'ids.openalex' in url:
                return dict(results=[])
            if url.endswith('/W2'):
                return dict(id='W2', doi='https://doi.org/10.1000/b', title='Other solution')
            if url.endswith('/10.1000/b'):
                return dict(message={'DOI': '10.1000/b'})
            return self.index(url)
        q = discover(identify('Seed'), get=get, queries=['term'], anchors=['W2'])
        self.assertEqual(len(q['candidates']), 1)
        self.assertEqual({s['route'] for s in q['candidates'][0]['sources']}, {'anchor', 'topic', 'reference'})

    def test_paging_partial_failure_keeps_completed_work(self):
        def get(url):
            if 'cites' in url:
                if 'page=2&' in url:
                    raise OSError('timeout')
                return dict(results=[dict(id=f'W{n}', title='Citing paper') for n in range(10,60)], meta=dict(count=73))
            return self.index(url)
        q = discover(identify('Seed'), get=get, queries=['material'])
        self.assertEqual(len(q['citations']), 50)
        self.assertTrue(any('timeout' in s for s in q['gaps']))
        self.assertEqual(q['references'], ['W2'])
        self.assertEqual(q['summary']['topic_hits'], 1)

    def test_ambiguous_seed_does_not_block_independent_search(self):
        def get(url):
            if 'search=' in url:
                return dict(results=[dict(title='Seed', id=k) for k in ('W1', 'W2')])
            return self.index(url)
        q = discover(identify('Seed'), get=get, intensity='quick', queries=['test'])
        self.assertNotIn('match', q)
        self.assertEqual(q['candidates'][0]['title'], 'Other solution')
        self.assertFalse(q['expanded'])

    def test_private_pdf_with_title_never_sent(self):
        q = discover(dict(source_id='local-pdf', title='Private title'), get=lambda url: self.fail(url))
        self.assertTrue(q['gaps'])
        self.assertNotIn('Private title', json.dumps(q))

    def test_report_counts_mapped_papers_and_abstracts_stay_out(self):
        d = read_json(ROOT / 'examples/scaffold-gs/project-data.json')
        d['metadata']['trace_intensity'] = 'deep'
        self.assertEqual(trace_sources(d), (0, 0, 4))
        self.assertIn('trace_sources', {i['code'] for i in validate(d)['warnings']})
        for paper in d['papers']:
            paper['seed_reference'] = True
        self.assertIn('trace_scope', {i['code'] for i in validate(d)['warnings']})
        other = next(m for m in d['methods'] if m['id'] != d['metadata']['target_method_id'])
        paper = next(p for p in d['papers'] if p['id'] in other['paper_ids'])
        paper['seed_reference'] = False
        self.assertEqual(trace_sources(d), (3, 1, 0))
        with tempfile.TemporaryDirectory() as tmp:
            build(d, Path(tmp) / 'index.html')
            report = (Path(tmp) / 'verification-report.md').read_text(encoding='utf-8')
            self.assertIn('原文引用 3 篇，书目外补入 1 篇', report)
        for e in other['evidence']:
            e['access_level'] = 'abstract'
        self.assertIn('trace_full_text', {i['code'] for i in validate(d)['errors']})
        paper['seed_reference'] = 'false'
        self.assertIn('seed_reference', {i['code'] for i in validate(d)['errors']})

    def test_merge_preserves_negative_bibliography_check(self):
        d = read_json(ROOT / 'assets/example-data.json')
        a = d['papers'][0]
        d['papers'].append(dict(a, id='copy', seed_reference=False))
        merged = merge_papers(d, {'copy': a['id']})
        self.assertIs(merged['papers'][0]['seed_reference'], False)
        a['seed_reference'] = True
        with self.assertRaises(ValueError):
            merge_papers(d, {'copy': a['id']})

class ContinuedStudyTests(unittest.TestCase):
    def setUp(self):
        self.data = read_json(ROOT / 'examples/scaffold-gs/project-data.json')
        self.group = self.data['methods'][0]['primary_group']
        self.batch = dict(id='r1', date='2026-12-30', domain='test atlas', inputs=['hac-paper'],
                          search={'scope': 'test'}, focus=[{'method_id': 'hac'}],
                          review=[dict(group_id=self.group, methods=['hac'], finding='test finding')])

    def support(self, kind='evaluation'):
        e = copy.deepcopy(self.data['edges'][0])
        e.update(type=kind, source='sogs', target='hac', id='supp')
        if kind == 'implementation':
            e['evidence'][0].update(source_type='repository', url='https://example.org/repo/source',
                                    locator='renderer.py L10')
        return e

    def test_support_is_outside_technical_traversal(self):
        original = trace(self.data, 'hac')
        self.data['supporting_relations'] = [self.support(), dict(self.support('implementation'), id='code')]
        self.assertFalse(validate(self.data)['errors'])
        self.assertEqual(trace(self.data, 'hac'), original)
        self.assertNotIn('sogs', original['method_ids'])

    def test_support_requires_matching_primary_evidence(self):
        for kind in ('implementation', 'evaluation'):
            for fields in (dict(verification='pending'), dict(claim_basis='inference'), dict(basis=''),
                           dict(evidence=[]), dict(type='evaluation' if kind == 'implementation' else 'implementation')):
                self.data['supporting_relations'] = [dict(self.support(kind), **fields)]
                self.assertIn('support_evidence', {e['code'] for e in validate(self.data)['errors']})
            e = self.support(kind)
            e['evidence'][0]['locator'] = ''
            self.data['supporting_relations'] = [e]
            self.assertTrue(validate(self.data)['errors'])

    def test_support_integrity(self):
        e = self.support()
        for bad in ({}, [None], [dict(e, type='borrow')], [dict(e, source='missing')],
                    [dict(e, id='3dgs-seed')], [dict(e, source='hac')], [e, dict(e, id='dup')]):
            self.data['supporting_relations'] = bad
            self.assertTrue(validate(self.data)['errors'])

    def test_support_batch_and_revision(self):
        e = self.support()
        d = extend(self.data, dict(self.batch, supporting_relations=[e]))
        self.assertEqual(d['supporting_relations'], [e])
        self.assertTrue(all('supp' not in t['global_edge_ids'] for t in d['research_tracks']))
        edit = dict(table='supporting_relations', id='supp', before={'basis':e['basis'], 'evidence':e['evidence']},
                    after={'basis':'corrected', 'evidence':e['evidence'] + [{'locator':'no source'}]})
        batch = dict(self.batch, id='r2', edits=[edit])
        with self.assertRaisesRegex(ValueError, '新依据'):
            extend(d, batch)
        edit['after']['evidence'] = [dict(e['evidence'][0], locator='§4.1')]
        self.assertEqual(extend(d, batch)['supporting_relations'][0]['basis'], 'corrected')

    def test_relation_review_scans_both_directions_and_prior_pairs(self):
        d = self.data
        d['methods'][2]['aliases'] = ['MATch']
        d['methods'][4]['limitations'] = 'SOGS'
        d['supporting_relations'] = [self.support()]
        before = copy.deepcopy(d)
        texts = {'hac-paper':['We match features. SOGSplus', 'We compare MATch. Private phrase.'],
                 'octree-paper':['See HAC'], 'sogs-paper':['Octree-GS and HAC']}
        report = review(d, texts, previous={'methods':d['methods'][:4]})
        hits = {(r['source'],r['target']): r for r in report['candidates']}
        self.assertEqual(hits['sogs','hac']['batch'], 'old-old')
        self.assertIn('hac-paper p.2', hits['sogs','hac']['locations'])
        self.assertNotIn('hac-paper p.1', hits['sogs','hac']['locations'])
        self.assertEqual(hits['sogs','hac']['recorded_uses'], ['evaluation'])
        self.assertEqual(hits['octree','sogs']['batch'], 'new-old')
        self.assertEqual(hits['hac','octree']['batch'], 'old-new')
        self.assertTrue(hits['hac','octree']['cross_branch'])
        self.assertIn('limitations', hits['sogs','octree']['locations'])
        self.assertNotIn(('seed','hac'), hits)
        self.assertEqual(report['supplied_pages'], 4)
        self.assertNotIn('Private phrase', json.dumps(report))
        self.assertEqual(before, d)

    def test_relation_review_respects_scope(self):
        d = self.data
        d['research_tracks'] = [dict(id='narrow', method_ids=['hac'])]
        d['edges'] = [e for e in d['edges'] if e['target'] != 'sogs']
        report = review(d)
        self.assertEqual(report['isolated'], ['sogs'])
        self.assertEqual(report['tracks'][0]['incoming_outside_scope'], ['seed-hac'])
        self.assertEqual(report['supplied_papers'], [])
        self.assertEqual(len(report['missing_text']), len(d['papers']))
        for bad in ([], {'hac':['page']}, {'hac-paper':'text'}, {'hac-paper':[' ']}, {'hac-paper':[None]}):
            with self.assertRaises(ValueError):
                review(d, bad)

    def test_relation_build_files(self):
        d = self.data
        d['supporting_relations'] = [self.support()]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            build(d, out/'index.html', strict=True)
            self.assertEqual(read_json(out/'edges.json')['supporting_relations'], d['supporting_relations'])
            self.assertEqual(read_json(out/'relation-review.json'), review(d))
            self.assertEqual(read_json(out/'project-data.json'), d)
            self.assertIn('评测借鉴 1 条', (out/'verification-report.md').read_text(encoding='utf8'))
            build(d, out/'index.html', texts={'hac-paper':['SOGS private page']})
            self.assertEqual(read_json(out/'relation-review.json')['supplied_pages'], 1)
            self.assertFalse(any('private page' in f.read_text(encoding='utf8') for f in out.iterdir()))


    def record(self, data, revise=False):
        assignments = {key(m['id']): m['primary_group'] for m in data['methods']}
        tax = dict(criterion='output', counterexample='compression', reason='different task',
                   decision='revise' if revise else 'keep', independent=assignments)
        if revise:
            tax.update(tradeoff='more groups', holdout=['hac'], reordered=assignments.copy(), moves={})
        search = dict(query='antecedent', source='primary', finding='no change', blocked=False, changed=False)
        b = dict(name='compression', source='table 1', expected=['HAC'],
                 baselines=[dict(name='HAC', decision='included', method_id='hac', reason='comparison')],
                 checks=dict(prior=True, parallel=True, followup=True),
                 rounds=[search, dict(search, query='alternative')])
        return dict(taxonomy=tax, branches=[b])

    def test_gaps_and_repetition_cannot_settle_search(self):
        methods = {m['id']: m for m in self.data['methods']}
        b = self.record(self.data)['branches'][0]
        self.assertTrue(assess(b, methods)['settled'])
        for modified in [dict(b, expected=['HAC','missing']), dict(b, rounds=[]),
                         dict(b, rounds=b['rounds'][:1]*2), dict(b, gaps=['no text']),
                         dict(b, checks={}), dict(b, baselines=[dict(b['baselines'][0], decision='pending')])]:
            with self.assertRaises(ValueError):
                assess(modified, methods)
        b['next'] = 'another source'
        for flag in ('changed', 'blocked'):
            blocked = dict(b, rounds=b['rounds'] + [dict(b['rounds'][0], **{flag: True})])
            self.assertFalse(assess(blocked, methods)['settled'])

    def test_blind_review_same_task_keeps_taxonomy(self):
        paper = dict(self.data['papers'][0], id='extra-paper', title='different model', doi=None, arxiv_id=None)
        method = dict(self.data['methods'][0], id='extra', name='extra', paper_ids=['extra-paper'])
        method.pop('milestone', None)
        self.batch.update(papers=[paper], methods=[method])
        d = extend(self.data, self.batch, preview=True)
        self.assertEqual(blind(d), list(reversed(blind(d, True))))
        self.assertFalse({'name','primary_group','group_ids','id','paper_ids'} & blind(d)[0].keys())
        self.batch['audit'] = self.record(d)
        result = extend(self.data, self.batch)
        self.assertEqual(result['groups'], self.data['groups'])
        with self.assertRaises(ValueError):
            extend(result, dict(id='skip', inputs=['hac-paper'], date=self.batch['date'],
                                search=self.batch['search'], review=self.batch['review']))
        result['metadata']['study_rounds'][-1]['assessment']['branches'][0]['settled'] = False
        self.assertTrue(validate(result)['errors'])
        self.batch['audit']['taxonomy']['independent'].pop(key('extra'))
        with self.assertRaises(ValueError):
            extend(self.data, self.batch)

    def test_repeated_reclassification_needs_another_passage(self):
        def move(d, batch_id, gid):
            m = next(m for m in d['methods'] if m['id'] == 'hac')
            change = dict(table='methods', id='hac',
                          before=dict(primary_group=m['primary_group'], group_ids=m['group_ids']),
                          after=dict(primary_group=gid, group_ids=[gid]))
            b = dict(self.batch, id=batch_id, edits=[change])
            b['audit'] = self.record(extend(d, b, preview=True), True)
            b['audit']['taxonomy'].update(holdout=['seed'], moves={'hac':'task evidence'})
            return b
        # Synthetic example, with no dependency on which methods represent a branch.
        for group in self.data['groups']:
            group['representative_method_ids'] = []
        first = move(self.data, 'one', 'line')
        d = extend(self.data, first)
        second = move(d, 'two', 'compression')
        with self.assertRaisesRegex(ValueError, '原文位置'):
            extend(d, second)
        e = next(m for m in d['methods'] if m['id']=='hac')['evidence']
        change = second['edits'][0]
        change['before']['evidence'] = e
        change['after']['evidence'] = e + [dict(next(i for i in e if i.get('field')=='mechanism'),
                                               locator='section 3.1 example')]
        self.assertEqual(extend(d, second)['metadata']['study_rounds'][-1]['assessment']['moved'], ['hac'])

    def test_restore_rehomes_new_work_and_preserves_manual_records(self):
        manual = trace(self.data, 'seed', name='manual')
        self.data['research_tracks'].append(manual)
        self.data['metadata']['review_decisions'] = ['keep']
        paper = dict(self.data['papers'][0], id='extra-paper', title='another task', doi=None, arxiv_id=None)
        m = dict(self.data['methods'][0], id='extra', name='extra', paper_ids=['extra-paper'],
                 primary_group='other', group_ids=['other'])
        m.pop('milestone', None)
        self.batch.update(groups=[dict(id='other', name='other', definition='new task',
                                  rationale='new output', representative_method_ids=['extra'])],
                          methods=[m], papers=[paper], edges=[dict(self.data['edges'][0], id='new',
                          source='hac', target='extra')])
        self.batch['review'].append(dict(group_id='other', methods=['extra'], finding='new task'))
        d = extend(self.data, self.batch, preview=True)
        self.batch['audit'] = self.record(d, True)
        tax = self.batch['audit']['taxonomy']
        tax['reordered'][key('extra')] = self.group
        with self.assertRaises(ValueError):
            extend(self.data, self.batch)
        tax['exceptions'] = {'extra': 'distinct output'}
        result = extend(self.data, self.batch)
        with self.assertRaises(ValueError):
            restore(self.data, result, {})
        plan = dict(extra=dict(primary_group=self.group, classification_basis='previous scope'))
        original = copy.deepcopy(result)
        back = restore(self.data, result, plan)
        self.assertEqual(result, original)
        for name in ('papers', 'research_tracks', 'edges'):
            self.assertEqual(back[name], result[name])
        self.assertIn(manual, back['research_tracks'])
        self.assertEqual(back['metadata']['review_decisions'], ['keep'])
        self.assertEqual(back['groups'], self.data['groups'])
        self.assertEqual(back['methods'][-1]['evidence'], m['evidence'])
        with self.assertRaises(ValueError):
            restore(self.data, back, plan)
        result['groups'][0]['name'] = 'later'
        with self.assertRaises(ValueError):
            restore(self.data, result, plan)

    def test_convert_and_continue(self):
        original = copy.deepcopy(self.data)
        d = extend(self.data, self.batch)
        self.assertEqual(original, self.data)
        self.assertNotIn('target_method_id', d['metadata'])
        self.assertEqual([t['target_method_id'] for t in d['research_tracks']], ['seed', 'hac'])
        self.assertEqual(len(d['research_tracks'][0]['method_ids']), 5)
        self.assertNotIn('octree', d['research_tracks'][1]['method_ids'])
        second = extend(d, dict(self.batch, id='r2'))
        self.assertEqual(len(second['research_tracks']), 2)
        self.assertEqual(len(second['metadata']['study_rounds']), 2)
        with self.assertRaises(ValueError):
            extend(second, self.batch)

    def test_manual_track_and_decisions_survive(self):
        manual = trace(self.data, 'seed', name='curated')
        self.data['research_tracks'].append(manual)
        self.data['metadata']['review_decisions'] = ['keep']
        d = extend(self.data, self.batch)
        self.assertEqual(d['research_tracks'][0], manual)
        self.assertEqual(d['metadata']['review_decisions'], ['keep'])

    def test_separate_bibliographies_and_report(self):
        self.data['papers'][0]['seed_reference'] = True
        self.batch['focus'][0]['reference_checks'] = {'3dgs-paper': False, 'seed-paper': True}
        d = extend(self.data, self.batch)
        a, b = d['research_tracks']
        self.assertEqual(track_sources(d, a), (1, 0, 3))
        self.assertEqual(track_sources(d, b), (1, 1, 0))
        with tempfile.TemporaryDirectory() as tmp:
            build(d, Path(tmp)/'index.html')
            self.assertEqual(read_json(Path(tmp)/'project-data.json'), d)
            self.assertIn('test finding', (Path(tmp)/'verification-report.md').read_text(encoding='utf8'))
        self.batch['focus'][0]['reference_checks']['3dgs-paper'] = True
        with self.assertRaises(ValueError):
            extend(d, dict(self.batch, id='r2'))

    def test_reviewed_edits_require_current_value(self):
        edit = dict(table='groups', id=self.group, before={'name': self.data['groups'][0]['name']},
                    after={'name': 'updated'})
        self.batch['edits'] = [edit]
        d = extend(self.data, self.batch)
        self.assertEqual(d['groups'][0]['name'], 'updated')
        self.assertEqual(d['metadata']['change_log'][-1]['edits'], [edit])
        with self.assertRaises(ValueError):
            extend(d, dict(self.batch, id='stale'))

    def test_new_paper_updates_existing_path(self):
        paper = dict(self.data['papers'][0], id='extra-paper', title='test extra', doi=None, arxiv_id=None)
        method = dict(self.data['methods'][0], id='extra', name='extra', paper_ids=['extra-paper'])
        method.pop('milestone', None)
        edge = dict(self.data['edges'][0], id='new', source='hac', target='extra')
        self.batch.update(papers=[paper], methods=[method], edges=[edge])
        d = extend(self.data, self.batch)
        for t in d['research_tracks']:
            self.assertIn('extra', t['method_ids'])
            self.assertIn('new', t['global_edge_ids'])
        edge['claim_basis'] = 'inference'
        with self.assertRaises(ValueError):
            extend(self.data, self.batch)

    def test_unread_or_duplicate_papers_stay_out(self):
        self.batch['papers'] = [dict(self.data['papers'][0], id='repeat')]
        with self.assertRaisesRegex(ValueError, '相同标识'):
            extend(self.data, self.batch)
        self.batch.pop('papers')
        self.batch['methods'] = [dict(self.data['methods'][0], id='unread', evidence=[])]
        with self.assertRaisesRegex(ValueError, '正文依据'):
            extend(self.data, self.batch)

    def test_rewritten_findings_need_fresh_field_evidence(self):
        method = next(m for m in self.data['methods'] if m['id'] == 'hac')
        evidence = method['evidence']
        before = dict(mechanism=method['mechanism'], evidence=evidence)
        after = dict(mechanism='new finding', evidence=evidence)
        self.batch['edits'] = [dict(table='methods', id='hac', before=before, after=after)]
        with self.assertRaisesRegex(ValueError, '更新原文依据'):
            extend(self.data, self.batch)
        source = next(e for e in evidence if e['field'] == 'mechanism')
        after['evidence'] = evidence + [dict(source, summary='new evidence')]
        d = extend(self.data, self.batch)
        self.assertEqual(next(m for m in d['methods'] if m['id'] == 'hac')['mechanism'], 'new finding')

    def test_repeated_edge_rejected_on_next_round(self):
        first = extend(self.data, self.batch)
        edge = dict(first['edges'][0], id='repeat')
        with self.assertRaisesRegex(ValueError, '已有同向关系'):
            extend(first, dict(self.batch, id='r2', edges=[edge]))
        self.assertEqual(len(first['metadata']['study_rounds']), 1)

    def test_answered_question_stays_in_history(self):
        self.data['metadata']['unresolved'] = ['first question', 'still open']
        self.batch['review'][0]['resolves'] = ['first question']
        self.batch['unresolved'] = ['still open', 'new question']
        d = extend(self.data, self.batch)
        self.assertEqual(d['metadata']['unresolved'], ['still open', 'new question'])
        self.assertEqual(len(self.data['metadata']['unresolved']), 2)
        with tempfile.TemporaryDirectory() as tmp:
            build(d, Path(tmp)/'index.html')
            self.assertIn('first question', (Path(tmp)/'verification-report.md').read_text(encoding='utf8'))
            self.assertNotIn('first question', read_json(Path(tmp)/'unresolved.json')['manual'])
        with self.assertRaisesRegex(ValueError, '待核问题'):
            extend(d, dict(self.batch, id='r2'))

    def test_invalid_review_or_target(self):
        for patch in [dict(inputs=['missing']), dict(review=[]), dict(inputs=['octree-paper']),
                      dict(focus=[{'method_id': 'missing'}]), dict(focus=[dict(method_id='hac',
                          reference_checks={'3dgs-paper': 'false'})])]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                extend(self.data, dict(self.batch, **patch))
        d = extend(self.data, self.batch)
        d['research_tracks'][0]['target_method_id'] = 'missing'
        self.assertTrue(validate(d)['errors'])

    def test_merge_redirects_batches_and_reference_checks(self):
        self.batch['focus'][0]['reference_checks'] = {'3dgs-paper': False}
        d = extend(self.data, self.batch)
        d['papers'].append(dict(d['papers'][0], id='copy'))
        d['research_tracks'][1]['reference_checks']['copy'] = True
        with self.assertRaises(ValueError):
            merge_papers(d, {'copy': '3dgs-paper'})
        d['research_tracks'][1]['reference_checks']['copy'] = False
        merged = merge_papers(d, {'3dgs-paper': 'copy'})
        self.assertEqual(merged['research_tracks'][1]['reference_checks'], {'copy': False})
        self.assertFalse(validate(merged)['errors'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
