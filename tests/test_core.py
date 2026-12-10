import tempfile
import unittest
from pathlib import Path
from distiller.materials import parse_material
from distiller.store import Store


class MaterialTests(unittest.TestCase):
    def test_srt_preserves_negation_number_and_time(self):
        parsed = parse_material(
            "lecture.srt",
            "1\n00:00:02,100 --> 00:00:04,500\n不要將到貨率換算為80%合格率。\n".encode(),
        )
        self.assertEqual(parsed["units"][0]["start_s"], 2.1)
        self.assertIn("不要", parsed["units"][0]["text"])
        self.assertIn("80%", parsed["units"][0]["text"])

    def test_rejects_bad_srt(self):
        for raw in [
            "1\n00:00:04,000 --> 00:00:02,000\nx\n",
            "1\n00:99:00,000 --> 01:00:00,000\nx\n",
        ]:
            with self.assertRaises(ValueError):
                parse_material("bad.srt", raw.encode())

    def test_cliptext_partial_is_retained(self):
        import json

        raw = json.dumps(
            {
                "id": "a" * 32,
                "title": "講課",
                "status": "partial",
                "speech_status": "partial",
                "warnings": ["漏句"],
                "segments": [{"start": 0, "end": 2, "text": "不要硬推。"}],
                "uncovered_intervals": [[2, 9]],
                "recovery_failures": [],
            }
        ).encode()
        p = parse_material("job.json", raw)
        self.assertIn("漏句", p["warnings"])
        self.assertEqual(p["units"][0]["kind"], "MACHINE_TRANSCRIPT_UNVERIFIED")
        self.assertTrue(p["quality"]["uncovered_intervals"])

    def test_empty_and_unknown_json_rejected(self):
        for name, raw in [
            ("x.txt", b"  "),
            ("x.json", b'{"hello": "world"}'),
            ("../x.txt", b"x"),
            ("x.txt", b"\xff"),
        ]:
            with self.assertRaises(ValueError):
                parse_material(name, raw)

    def test_lone_carriage_return_srt_keeps_cues_separate(self):
        raw = b"1\r00:00:00,000 --> 00:00:01,000\rfirst\r\r2\r00:00:02,000 --> 00:00:03,000\rsecond\r"
        parsed = parse_material("old.srt", raw)
        self.assertEqual(len(parsed["units"]), 2)
        self.assertEqual(parsed["units"][1]["start_s"], 2)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_private_requires_consent(self):
        with self.assertRaises(ValueError):
            self.store.create("朋友", "private_person", "思維參考", False)

    def test_material_is_idempotent_and_original_is_preserved(self):
        job = self.store.create("入架流程", "knowledge_system", "理解流程", False)
        raw = b"Do not infer the acceptance rate.\n"
        first = self.store.add_material(job["id"], "note.txt", raw, {})
        second = self.store.add_material(job["id"], "renamed.txt", raw, {})
        self.assertEqual(len(second["materials"]), 1)
        self.assertEqual(first["source_digest"], second["source_digest"])
        self.assertEqual(
            self.store.raw_bytes(job["id"], first["materials"][0]["id"]), raw
        )

    def test_rejects_path_escape(self):
        for value in ["../other", "a" * 32 + "/x", "x"]:
            with self.assertRaises(ValueError):
                self.store.read(value)

    def test_restart_recovers_saved_job(self):
        job = self.store.create("人物", "public_person", "決策參考", False)
        self.assertEqual(Store(Path(self.tmp.name)).read(job["id"])["title"], "人物")

    def test_independent_stores_do_not_lose_updates(self):
        import concurrent.futures, threading

        job = self.store.create("parallel", "knowledge_system", "test", False)
        barrier = threading.Barrier(8)

        def add(index):
            store = Store(Path(self.tmp.name))
            barrier.wait()
            return store.add_material(
                job["id"], f"{index}.txt", f"source {index}".encode(), {}
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(add, range(8)))
        self.assertEqual(len(self.store.read(job["id"])["materials"]), 8)

    def test_conflicting_origin_on_same_bytes_is_not_silently_lost(self):
        j = self.store.create("origin", "knowledge_system", "test", False)
        self.store.add_material(j["id"], "same.txt", b"same", {"author": "A"})
        with self.assertRaises(ValueError):
            self.store.add_material(j["id"], "same.txt", b"same", {"author": "B"})

    def test_independent_processes_preserve_acknowledged_imports(self):
        import subprocess, sys, time

        j = self.store.create("processes", "knowledge_system", "test", False)
        coordinator = Path(self.tmp.name) / "coord"
        coordinator.mkdir()
        child = """from pathlib import Path
import sys,time
from distiller.store import Store
root,job,coord,index=sys.argv[1:]
coord=Path(coord);(coord/(index+'.ready')).touch()
while not (coord/'start').exists():time.sleep(.005)
store=Store(Path(root))
for count in range(3):store.add_material(job,index+'-'+str(count)+'.txt',('process '+index+' '+str(count)).encode(),{})
"""
        children = [
            subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    child,
                    self.tmp.name,
                    j["id"],
                    str(coordinator),
                    str(index),
                ]
            )
            for index in range(4)
        ]
        try:
            deadline = time.monotonic() + 10
            while (
                len(list(coordinator.glob("*.ready"))) < 4
                and time.monotonic() < deadline
            ):
                time.sleep(0.01)
            self.assertEqual(len(list(coordinator.glob("*.ready"))), 4)
            (coordinator / "start").touch()
            for process in children:
                self.assertEqual(process.wait(timeout=10), 0)
            self.assertEqual(len(self.store.read(j["id"])["materials"]), 12)
        finally:
            for process in children:
                if process.poll() is None:
                    process.kill()
                    process.wait()
