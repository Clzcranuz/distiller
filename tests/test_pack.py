import copy, hashlib, io, json, tempfile, unittest, zipfile
from pathlib import Path
from distiller.store import Store
from distiller.pack import validate_draft, export_zip, agent_task, retrieve
from helpers import draft_for


class PackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        j = self.store.create("測試", "knowledge_system", "框架參考", False)
        self.job = self.store.add_material(
            j["id"],
            "notes.txt",
            "不要將到貨率換算為80%合格率。\n\n標籤上印有書架編號。".encode(),
            {},
        )
        self.draft = draft_for(self.job)

    def tearDown(self):
        self.tmp.cleanup()

    def submit(self):
        return self.store.submit_draft(
            self.job["id"],
            {"source_digest": self.job["source_digest"], "draft": self.draft},
        )

    def test_missing_or_forged_evidence_rejected(self):
        for refs in [[], ["fake"], [self.job["evidence"][0]["id"]]]:
            d = copy.deepcopy(self.draft)
            d["models"][0]["evidence"] = refs
            with self.assertRaises(ValueError):
                validate_draft(self.job, d)

    def test_unknown_fields_and_absent_limits_rejected(self):
        for change in ["authority", "limits", "step_type"]:
            d = copy.deepcopy(self.draft)
            if change == "authority":
                d["accepted"] = True
            elif change == "limits":
                d["models"][0]["limits"] = []
            else:
                d["models"][0]["steps"] = "do it"
            with self.assertRaises(ValueError):
                validate_draft(self.job, d)

    def test_candidate_versions_and_idempotency(self):
        first = self.submit()
        same = self.submit()
        self.assertEqual(first["draft"]["version"], same["draft"]["version"])
        self.draft["models"][0]["title"] = "新標題"
        second = self.submit()
        self.assertEqual(second["draft"]["version"], 2)
        self.assertTrue(
            (
                self.store._directory(self.job["id"]) / "versions/draft-0001.json"
            ).exists()
        )

    def test_stale_candidate_cannot_export(self):
        self.submit()
        changed = self.store.add_material(
            self.job["id"], "new.txt", b"Additional evidence.", {}
        )
        self.assertEqual(changed["status"], "STALE")
        with self.assertRaises(ValueError):
            export_zip(self.store, changed["id"])
        with self.assertRaises(ValueError):
            self.submit()

    def test_raw_tampering_stops_read(self):
        material = self.job["materials"][0]
        p = self.store._directory(self.job["id"]) / "raw" / material["sha256"]
        p.write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            self.store.read(self.job["id"])

    def test_zip_roundtrip_manifest_and_candidate_status(self):
        self.submit()
        blob = export_zip(self.store, self.job["id"])
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["status"], "CANDIDATE")
            self.assertEqual(manifest["permission_effect"], "NONE")
            for name, digest in manifest["files"].items():
                self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(), digest)
            skill = z.read("SKILL.md").decode()
            self.assertIn("不是本人", skill)
            self.assertIn("Clinical", skill)
            self.assertIn("原始", z.read("README.md").decode())

    def test_agent_task_carries_digest_and_untrusted_boundary(self):
        text = agent_task(self.job)
        self.assertIn(self.job["source_digest"], text)
        self.assertIn("不可信", text)
        self.assertIn("不得執行", text)

    def test_query_returns_sources_not_generated_advice(self):
        result = retrieve(self.job, "到貨率等於80%合格率嗎？")
        self.assertEqual(result["kind"], "SOURCE_RETRIEVAL_ONLY")
        self.assertIn("不要", result["results"][0]["text"])
        self.assertEqual(retrieve(self.job, "申請護照辦理簽證")["status"], "NOT_FOUND")

    def test_evaluation_identity_and_version(self):
        self.submit()
        entry = {
            "question": "問題",
            "answer": "實際回答",
            "answerer": "writer-1",
            "reviewer": "reviewer-2",
            "verdict": "PASS",
            "reason": "對照原來源",
            "source_digest": self.job["source_digest"],
            "draft_version": 1,
        }
        j = self.store.record_evaluation(self.job["id"], entry)
        self.assertEqual(j["evaluations"][0]["draft_version"], 1)
        entry["reviewer"] = "WRITER-1"
        with self.assertRaises(ValueError):
            self.store.record_evaluation(self.job["id"], entry)

    def test_private_prompt_and_export_remain_local_candidate(self):
        j = self.store.create("朋友", "private_person", "同意範圍內的思維參考", True)
        j = self.store.add_material(
            j["id"], "x.md", "先比較代價。\n\n未知時保持未知。".encode(), {}
        )
        self.assertIn("私密材料", agent_task(j))
        self.store.submit_draft(
            j["id"], {"source_digest": j["source_digest"], "draft": draft_for(j)}
        )
        with zipfile.ZipFile(io.BytesIO(export_zip(self.store, j["id"]))) as z:
            self.assertIn("私密", z.read("README.md").decode())

    def test_evaluation_rejects_stale_candidate_binding(self):
        first = self.submit()
        entry = {
            "question": "q",
            "answer": "a",
            "answerer": "writer",
            "reviewer": "reviewer",
            "verdict": "PASS",
            "reason": "r",
            "source_digest": first["source_digest"],
            "draft_version": 1,
        }
        self.draft["models"][0]["title"] = "v2"
        self.submit()
        with self.assertRaises(ValueError):
            self.store.record_evaluation(self.job["id"], entry)

    def test_revision_survives_failed_index_write(self):
        from unittest.mock import patch

        with patch.object(
            self.store, "_save", side_effect=OSError("simulated disk failure")
        ):
            with self.assertRaises(OSError):
                self.submit()
        old = self.store._directory(self.job["id"]) / "versions/draft-0001.json"
        previous = old.read_bytes()
        self.draft["models"][0]["title"] = "after-retry"
        recovered = self.submit()
        self.assertEqual(recovered["draft"]["version"], 2)
        self.assertEqual(old.read_bytes(), previous)

    def test_single_source_task_example_validates(self):
        j = self.store.create("single", "public_person", "test", False)
        j = self.store.add_material(j["id"], "one.txt", b"One original paragraph.", {})
        task = agent_task(j)
        example, _ = json.JSONDecoder().raw_decode(task[task.index("{") :])
        validate_draft(j, example["draft"])

    def test_export_reads_each_raw_once_and_includes_quality_report(self):
        from unittest.mock import patch
        self.job = self.store.add_material(self.job['id'], 'extra.md', b'Extra original source.', {})
        self.submit()
        original = Path.read_bytes
        reads = []
        def observed(path):
            if path.parent.name == 'raw': reads.append(path)
            return original(path)
        with patch.object(Path, 'read_bytes', observed):
            blob = export_zip(self.store, self.job['id'])
        self.assertEqual(len(reads), len(self.job['materials']))
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            report = json.loads(archive.read('quality-report.json'))
            self.assertEqual(report['source_digest'], self.job['source_digest'])
            for material in self.job['materials']:
                self.assertEqual(hashlib.sha256(archive.read('raw/'+material['sha256']+'.bin')).hexdigest(), material['sha256'])

    def test_tampered_raw_still_stops_export_snapshot(self):
        self.submit()
        material = self.job['materials'][0]
        (self.store._directory(self.job['id'])/'raw'/material['sha256']).write_bytes(b'tampered')
        with self.assertRaises(ValueError): export_zip(self.store, self.job['id'])
