"""Local immutable inputs and revisioned candidates, with serialized mutations."""

import hashlib
import fcntl
from contextlib import contextmanager
import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from .materials import clean_string, parse_material
from .contracts import APP_VERSION


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def source_digest(job):
    return hashlib.sha256(
        canonical({"materials": job["materials"], "evidence": job["evidence"]})
    ).hexdigest()


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()

    @contextmanager
    def _transaction(self):
        with self.lock:
            with (self.root / ".store.lock").open("a+b") as handle:
                os.chmod(self.root / ".store.lock", 0o600)
                fcntl.flock(handle, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle, fcntl.LOCK_UN)

    def _directory(self, job_id):
        if not isinstance(job_id, str) or not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise ValueError("工作編號無效。")
        path = self.root / job_id
        if path.is_symlink() or path.resolve().parent != self.root:
            raise ValueError("工作路徑不正確。")
        return path

    def _atomic(self, path, data):
        if path.is_symlink() or not path.resolve().is_relative_to(self.root):
            raise ValueError("儲存路徑不正確。")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            with temporary.open("xb") as handle:
                os.chmod(temporary, 0o600)
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def _save(self, job):
        self._atomic(self._directory(job["id"]) / "job.json", canonical(job))

    def create(self, title, kind, purpose, consent, job_id=None):
        title = clean_string(title, "名稱", 100)
        purpose = clean_string(purpose, "用途", 1000)
        if kind not in {"public_person", "private_person", "knowledge_system"}:
            raise ValueError("對象類型無效。")
        if not isinstance(consent, bool) or kind == "private_person" and not consent:
            raise ValueError("非公眾人物需要確認素材與本次用途已獲同意。")
        with self._transaction():
            job = {
                "id": job_id or uuid.uuid4().hex,
                "title": title,
                "kind": kind,
                "purpose": purpose,
                "consent_confirmed": consent,
                "created_at": utc_now(),
                "materials": [],
                "evidence": [],
                "draft": None,
                "evaluations": [],
                "status": "COLLECTING",
                "permission_effect": "NONE",
            }
            directory = self._directory(job["id"])
            if directory.exists():
                raise ValueError("工作編號已存在。")
            directory.mkdir(mode=0o700)
            job["source_digest"] = source_digest(job)
            self._save(job)
            return job

    def read(self, job_id):
        return self._read_verified(job_id, include_raw=False)[0]

    def export_snapshot(self, job_id):
        """One source-verified job and its exact raw bytes for a consistent export."""
        return self._read_verified(job_id, include_raw=True)

    def _read_verified(self, job_id, include_raw):
        directory = self._directory(job_id)
        try:
            job = json.loads((directory / "job.json").read_bytes())
        except FileNotFoundError as exc:
            raise ValueError("找不到工作；請重新選取。") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("工作記錄損壞；請保留檔案並從備份檢查。") from exc
        if (
            not isinstance(job, dict)
            or job.get("id") != job_id
            or job.get("source_digest") != source_digest(job)
        ):
            raise ValueError("來源索引完整性檢查失敗。")
        raw_by_sha = {}
        for material in job["materials"]:
            raw_path = directory / "raw" / material["sha256"]
            if (
                not re.fullmatch(r"[0-9a-f]{64}", material["sha256"])
                or raw_path.is_symlink()
            ):
                raise ValueError("來源位置不正確。")
            try:
                raw = raw_path.read_bytes()
            except FileNotFoundError as exc:
                raise ValueError("原始材料缺失，請保留工作並檢查備份。") from exc
            if hashlib.sha256(raw).hexdigest() != material["sha256"]:
                raise ValueError("原始材料雜湊已改變，停止使用本工作。")
            if include_raw:
                raw_by_sha[material["sha256"]] = raw
        return job, raw_by_sha

    def list(self):
        with self._transaction():
            results = []
            for path in self.root.iterdir():
                if path.is_dir() and re.fullmatch(r"[0-9a-f]{32}", path.name):
                    job = self.read(path.name)
                    results.append(
                        {
                            key: job[key]
                            for key in (
                                "id",
                                "title",
                                "kind",
                                "purpose",
                                "status",
                                "created_at",
                            )
                        }
                    )
            return sorted(results, key=lambda j: j["created_at"], reverse=True)

    def add_material(self, job_id, filename, raw, metadata):
        return self._add(job_id, filename, raw, parse_material(filename, raw), metadata)

    def _add(self, job_id, filename, raw, parsed, metadata):
        if not isinstance(metadata, dict) or set(metadata) - {"author", "url", "date"}:
            raise ValueError("材料屬性只接受作者、來源網址與日期。")
        if any(not isinstance(v, str) or len(v) > 2000 for v in metadata.values()):
            raise ValueError("材料屬性格式不正確。")
        metadata = {
            key: value.strip() for key, value in metadata.items() if value.strip()
        }
        if metadata.get("url") and not re.fullmatch(
            r"https?://[^\s]+", metadata["url"]
        ):
            raise ValueError("來源網址必須為HTTP或HTTPS；工具不會自動開啟網址。")
        with self._transaction():
            job = self.read(job_id)
            digest = hashlib.sha256(raw).hexdigest()
            existing = next(
                (m for m in job["materials"] if m["sha256"] == digest), None
            )
            if existing:
                original = {
                    key: value.strip()
                    for key, value in existing["metadata"].items()
                    if value.strip()
                }
                if original != metadata:
                    raise ValueError(
                        "相同原文已存在，但來源屬性不同；請核對作者與來源，不會靜默覆寫。"
                    )
                return job
            if (
                len(job["materials"]) >= 100
                or len(job["evidence"]) + len(parsed["units"]) > 6000
            ):
                raise ValueError("單個工作最多100份材料、6000個證據單元。")
            material = {
                "id": digest[:24],
                "filename": filename,
                "sha256": digest,
                "metadata": metadata,
                "warnings": parsed["warnings"],
                "quality": parsed["quality"],
                "unit_count": len(parsed["units"]),
            }
            evidence = [dict(u, material_id=material["id"]) for u in parsed["units"]]
            if set(u["id"] for u in evidence) & set(u["id"] for u in job["evidence"]):
                raise ValueError("證據編號重複。")
            raw_path = self._directory(job_id) / "raw" / digest
            if (
                raw_path.exists()
                and hashlib.sha256(raw_path.read_bytes()).hexdigest() != digest
            ):
                raise ValueError("已有原始材料雜湊不符。")
            if not raw_path.exists():
                self._atomic(raw_path, raw)
            job["materials"].append(material)
            job["evidence"].extend(evidence)
            job["source_digest"] = source_digest(job)
            job["status"] = "STALE" if job["draft"] else "READY_FOR_AGENT"
            self._save(job)
            return job

    def raw_bytes(self, job_id, material_id):
        job = self.read(job_id)
        match = next((m for m in job["materials"] if m["id"] == material_id), None)
        if match is None:
            raise ValueError("找不到材料。")
        return (self._directory(job_id) / "raw" / match["sha256"]).read_bytes()

    def submit_draft(self, job_id, envelope):
        from .pack import validate_draft

        if not isinstance(envelope, dict) or set(envelope) != {
            "source_digest",
            "draft",
        }:
            raise ValueError(
                "候選檔需要source_digest與draft；請使用本工作產生的Agent任務。"
            )
        with self._transaction():
            job = self.read(job_id)
            if envelope["source_digest"] != job["source_digest"]:
                raise ValueError("候選對應舊來源版本；請重新產生提煉任務。")
            validate_draft(job, envelope["draft"])
            if (
                job["draft"]
                and job["draft"]["source_digest"] == job["source_digest"]
                and job["draft"]["content"] == envelope["draft"]
            ):
                return job
            versions = self._directory(job_id) / "versions"
            existing_versions = [
                int(path.stem.split("-")[1])
                for path in versions.glob("draft-*.json")
                if re.fullmatch(r"draft-\d{4,}\.json", path.name)
            ]
            version = (
                max(
                    [job["draft"]["version"] if job["draft"] else 0, *existing_versions]
                )
                + 1
            )
            candidate = {
                "version": version,
                "source_digest": job["source_digest"],
                "content": envelope["draft"],
                "created_at": utc_now(),
            }
            self._atomic(
                self._directory(job_id) / "versions" / f"draft-{version:04d}.json",
                canonical(candidate),
            )
            job["draft"] = candidate
            job["status"] = "CANDIDATE"
            self._save(job)
            return job

    def record_evaluation(self, job_id, entry):
        from .pack import validate_evaluation

        with self._transaction():
            job = self.read(job_id)
            validate_evaluation(job, entry)
            record = dict(
                entry,
                id=uuid.uuid4().hex,
                recorded_at=utc_now(),
                draft_version=job["draft"]["version"],
                source_digest=job["source_digest"],
                identity_assurance="SELF_REPORTED",
            )
            self._atomic(
                self._directory(job_id) / "evaluations" / (record["id"] + ".json"),
                canonical(record),
            )
            job["evaluations"].append(record)
            self._save(job)
            return job

    def add_improvement(self, entry):
        if not isinstance(entry, dict) or set(entry) != {
            "title",
            "kind",
            "expectation",
            "context",
        }:
            raise ValueError("改進需求需要標題、類型、驗收期待與補充說明。")
        if entry["kind"] not in {"feature", "bug", "improvement"}:
            raise ValueError("改進類型無效。")
        for key in ("title", "expectation"):
            clean_string(entry[key], key, 4000)
        if not isinstance(entry["context"], str) or len(entry["context"]) > 8000:
            raise ValueError("補充說明最多8000字。")
        record = dict(
            entry,
            id=uuid.uuid4().hex,
            status="OPEN",
            created_at=utc_now(),
            app_version=APP_VERSION,
        )
        with self._transaction():
            self._atomic(
                self.root / "improvements" / (record["id"] + ".json"), canonical(record)
            )
        return record

    def improvements(self):
        with self._transaction():
            return sorted(
                [
                    json.loads(path.read_bytes())
                    for path in (self.root / "improvements").glob("*.json")
                ],
                key=lambda item: item["created_at"],
                reverse=True,
            )
