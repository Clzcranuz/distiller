"""Versioned extension contracts; validators remain the runtime authority."""

APP_VERSION = "0.2.0"
API_VERSION = "1"
PACK_SCHEMA_VERSION = "1.0"


def draft_schema():
    text = {"type": "string", "minLength": 1, "maxLength": 12000}
    texts = {"type": "array", "minItems": 1, "maxItems": 100, "items": text}

    def refs(minimum=1):
        return {
            "type": "array",
            "minItems": minimum,
            "maxItems": 40,
            "uniqueItems": True,
            "items": {"type": "string"},
        }

    def obj(properties):
        return {
            "type": "object",
            "additionalProperties": False,
            "required": list(properties),
            "properties": properties,
        }

    model = obj(
        {
            "id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,100}$"},
            "title": text,
            "principle": text,
            "when": text,
            "steps": texts,
            "limits": texts,
            "evidence": refs(2),
        }
    )
    heuristic = obj(
        {
            "condition": dict(text, maxLength=10000),
            "action": dict(text, maxLength=10000),
            "limits": texts,
            "evidence": refs(),
        }
    )
    voice = obj({"features": dict(texts, minItems=0), "evidence": refs(0)})
    conflict = obj(
        {
            "title": dict(text, maxLength=10000),
            "description": dict(text, maxLength=10000),
            "evidence": refs(),
        }
    )
    draft = obj(
        {
            "models": {"type": "array", "maxItems": 20, "items": model},
            "heuristics": {"type": "array", "maxItems": 40, "items": heuristic},
            "voice": voice,
            "contradictions": {"type": "array", "maxItems": 40, "items": conflict},
            "limitations": texts,
            "answer_protocol": texts,
        }
    )
    draft["anyOf"] = [
        {"properties": {"models": {"minItems": 1}}},
        {"properties": {"heuristics": {"minItems": 1}}},
    ]
    schema = obj(
        {
            "source_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "draft": draft,
        }
    )
    schema.update(
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": "Distiller candidate envelope v1",
            "$comment": "Runtime additionally checks live source_digest, reference existence, nonblank strings, per-model distinct references, unique model IDs, voice-feature citation binding and total byte size.",
        }
    )
    return schema


def capabilities():
    return {
        "app": "jarvis-distiller",
        "version": APP_VERSION,
        "api_version": API_VERSION,
        "pack_schema_version": PACK_SCHEMA_VERSION,
        "mode": "AGENT_ASSISTED",
        "material_formats": ["txt", "md", "srt", "cliptext-job-json"],
        "draft_schema": "/api/v1/draft-schema",
        "guide": "/api/v1/guide",
        "improvements": "/api/v1/improvements",
        "extension_points": {
            "material_parsing": "distiller.materials.parse_material",
            "agent_exchange": "single task or bounded study ZIP + bound candidate envelope",
            "study_pack": "/api/v1/jobs/{id}/study",
            "citation_diagnostics": "/api/v1/jobs/{id}/quality",
            "knowledge_consumption": "portable candidate ZIP + manifest",
        },
        "automatic_model_calls": False,
        "permission_effect": "NONE",
    }
