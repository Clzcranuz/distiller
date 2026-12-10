import copy
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from distiller.store import Store, source_digest, canonical
from helpers import draft_for


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)
        self.job = self.store.create('詳讀', 'knowledge_system', '保留條件與反例', False)
        for number in range(3):
            self.job = self.store.add_material(self.job['id'], f'{number}.md',
                ('不要將到貨率換算為80%合格率。條件不同。' + str(number) + '內容' * 200 + '\n\n另一個有邊界的觀點。').encode(),
                {'author': '來源作者'})

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_unit_once_bounded_without_text_change(self):
        from distiller.study import study_plan
        plan = study_plan(self.job, max_chars=1000)
        ids = [eid for batch in plan['batches'] for eid in batch['evidence_ids']]
        self.assertEqual(ids, [u['id'] for u in self.job['evidence']])
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(plan['source_digest'], self.job['source_digest'])
        self.assertTrue(all(b['evidence_chars'] <= 1000 for b in plan['batches']))
        self.assertEqual(study_plan(self.job, 1000), plan)
        changed = copy.deepcopy(self.job)
        changed['evidence'][0]['text'] += '新條件'
        changed['source_digest'] = source_digest(changed)
        new = study_plan(changed, 1000)
        self.assertNotEqual(plan['source_digest'], new['source_digest'])
        self.assertNotEqual(plan['batches'][0]['id'], new['batches'][0]['id'])
        self.assertEqual(plan['batches'][-1]['id'], new['batches'][-1]['id'])

    def test_empty_or_oversized_unit_is_not_silently_dropped(self):
        from distiller.study import study_plan
        empty = dict(self.job, evidence=[])
        with self.assertRaises(ValueError): study_plan(empty)
        with self.assertRaises(ValueError): study_plan(self.job, 20)

    def test_study_archive_preserves_evidence_warnings_and_unfinished_state(self):
        from distiller.study import study_zip
        with zipfile.ZipFile(io.BytesIO(study_zip(self.job))) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            for name, digest in manifest['files'].items():
                self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest)
            self.assertEqual(json.loads(archive.read('evidence.json')), self.job['evidence'])
            plan = json.loads(archive.read('plan.json'))
            ledger = json.loads(archive.read('reading-ledger.json'))
            self.assertEqual(ledger['source_digest'], self.job['source_digest'])
            self.assertTrue(all(e['status'] == 'PENDING' for e in ledger['units']))
            tasks = '\n'.join(archive.read('batches/'+b['id']+'.md').decode() for b in plan['batches'])
            for unit in self.job['evidence']: self.assertIn(unit['text'], tasks)
            self.assertIn('不要將到貨率換算為80%合格率', tasks)
            self.assertIn('不可信資料', tasks)
            self.assertIn('尚未核實', tasks)
            synthesis = archive.read('SYNTHESIS.md').decode()
            self.assertIn('反例', synthesis)
            self.assertIn('留出', synthesis)
            self.assertIn('source_digest', synthesis)
            self.assertIn('尚未完成', archive.read('README.md').decode())

    def test_coverage_exposes_uncited_materials_and_nonindependent_refs(self):
        from distiller.study import coverage_report
        draft = draft_for(self.job)
        job = self.store.submit_draft(self.job['id'], {'source_digest':self.job['source_digest'], 'draft':draft})
        report = coverage_report(job)
        self.assertTrue(report['candidate_current'])
        self.assertEqual(report['scope'], 'NATIVE_CANDIDATE_DIRECT_REFERENCES_ONLY')
        self.assertEqual(report['cited_evidence'], 2)
        self.assertEqual(report['total_evidence'], 6)
        self.assertEqual(len(report['uncited_evidence_ids']), 4)
        self.assertEqual(report['models'][0]['distinct_materials'], 1)
        self.assertEqual(sum(m['cited_evidence'] == 0 for m in report['materials']), 2)
        self.assertIn('不是理解正確率', report['notice'])
        stale = self.store.add_material(job['id'], 'later.txt', b'Later material.', {})
        report = coverage_report(stale)
        self.assertFalse(report['candidate_current'])
        self.assertEqual(report['cited_evidence'], 0)

    def test_evaluation_counts_bind_to_current_source_and_candidate(self):
        from distiller.study import coverage_report
        draft = draft_for(self.job)
        job = self.store.submit_draft(self.job['id'], {'source_digest':self.job['source_digest'], 'draft':draft})
        job['evaluations'] = [
            {'source_digest':job['source_digest'], 'draft_version':1, 'verdict':'PASS'},
            {'source_digest':job['source_digest'], 'draft_version':2, 'verdict':'FAIL'},
            {'source_digest':'old', 'draft_version':1, 'verdict':'PASS'}]
        report = coverage_report(job)
        self.assertEqual(report['current_evaluation_entries'], 1)
        self.assertEqual(report['historical_evaluation_entries'], 2)
        self.assertEqual(report['verdicts'], {'PASS':1, 'PARTIAL':0, 'FAIL':0})

    def test_private_study_keeps_local_consent_boundary(self):
        from distiller.study import study_zip
        job = dict(self.job, kind='private_person')
        with zipfile.ZipFile(io.BytesIO(study_zip(job))) as archive:
            text = archive.read('SYNTHESIS.md').decode()
            self.assertIn('私密材料', text)
            self.assertIn('不得送至雲服務', text)
