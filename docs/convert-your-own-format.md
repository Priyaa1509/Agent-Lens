# Converting your own trace format

AgentLens ships only the generic format today. Framework adapters will be added once
real sample exports are available, because an adapter built from a guessed format would
silently mis-parse data (PRD TR-010). Until then, convert your export to the
[generic schema](trace-schema.md) with a small script. Here is a ~30-line template:

```python
"""Convert MY_FORMAT exports to the AgentLens generic schema."""

import json
import sys

KIND = {
    "llm": "model_call",
    "tool": "tool_call",
    "tool_output": "tool_result",
    "retriever": "retrieval",
    "exception": "error",
}


def convert(source: dict) -> dict:
    events = []
    for span in source["spans"]:  # adjust to your structure
        events.append(
            {
                "event_id": str(span["id"]),
                "parent_event_id": span.get("parent_id"),
                "timestamp": span.get("start_time"),  # must be ISO 8601 text
                "event_type": KIND.get(span.get("kind"), "unknown"),
                "name": span.get("name"),
                "tool_name": span.get("tool"),
                "tool_arguments": span.get("args"),
                "input": span.get("input"),
                "output": span.get("output"),
                "status": {"ok": "success", "error": "failure"}.get(span.get("status")),
                "attributes": {"original_kind": span.get("kind")},
            }
        )
    return {"schema_version": "1.0", "trace_id": source.get("id", "converted"), "events": events}


if __name__ == "__main__":
    data = json.load(open(sys.argv[1], encoding="utf-8"))
    json.dump(convert(data), open(sys.argv[2], "w", encoding="utf-8"), indent=2)
```

Then check the result:

```bash
python convert.py my-export.json converted.json
agentlens validate-trace converted.json     # lists anything AgentLens did not understand
agentlens analyze converted.json
```

Tips:

- Don't invent values. If your export has no status, leave `status` out rather than guessing `success`.
- Keep anything you can't map. Unknown fields are preserved under `attributes` automatically.
- Mark content from outside the system with `"attributes": {"trust_level": "untrusted"}`.
- If you'd like your format supported natively, open an "adapter" issue with a *sanitized
  real sample* (see `agentlens sanitize`).
