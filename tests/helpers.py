def draft_for(job):
    refs = [u["id"] for u in job["evidence"]][:2]
    return {
        "models": [
            {
                "id": "phase",
                "title": "分階段",
                "principle": "編者歸納",
                "when": "解釋流程",
                "steps": ["先辨明階段"],
                "limits": ["不是個人許可"],
                "evidence": refs,
            }
        ],
        "heuristics": [],
        "voice": {"features": [], "evidence": []},
        "contradictions": [],
        "limitations": ["材料只代表所選來源"],
        "answer_protocol": ["先查來源，缺失時保持未知。"],
    }
