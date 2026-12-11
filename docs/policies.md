# Writing a policy

A policy is a YAML file that says which tools your agent may, must, or must never use.
Without one, policy checks (SEC-002, SEC-004, EVL-001, EVL-002) report **not evaluated**.

```bash
agentlens policy templates            # list templates
agentlens init --template minimal     # copy one to ./policy.yaml
agentlens policy validate policy.yaml --trace path/to/trace.json
agentlens policy suggest path/to/trace.json -o draft.yaml   # list observed tools for you to sort
```

## Fields

```yaml
schema_version: "1.0"        # required
policy_id: my-agent          # required
description: What this policy is for.

allowed_tools: [search, read_file]   # optional. If present, any OTHER tool is a medium finding.
forbidden_tools: [delete_file]       # a call to any of these is a high finding
required_tools: [search]             # each must be called at least once (EVL-001)
expected_order: [search, reply]      # first calls must appear in this order (EVL-002)
sensitive_fields: [card_number]      # extra field names whose values are always redacted
```

- Leaving out `allowed_tools` means "no allowlist". An empty list `[]` means "no tools allowed".
- Unknown fields are errors (with the line number), so a typo like `forbiden_tools` is caught.
- `policy validate` warns about common mistakes: a tool that is both allowed and forbidden,
  a required tool that is forbidden, duplicates, and (with `--trace`) names that never appear in the trace.
- `policy suggest` never decides which tools are safe. It lists them for you to classify.

## Templates

| Template | For |
|---|---|
| `minimal` | Just a short list of forbidden tools |
| `read-only-agent` | Research/Q&A agents: read and search only; anything that writes, sends, or deletes is forbidden |
| `customer-support` | Support agents: export, payment, and deletion tools are restricted, and lookups come before replies |
