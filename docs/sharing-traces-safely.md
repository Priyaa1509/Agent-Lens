# Sharing traces safely

Traces can contain prompts, customer data, internal documents, and credentials. Before
you attach one to a bug report:

```bash
agentlens redact-preview trace.json                     # what would be replaced (values are never printed)
agentlens sanitize trace.json -o shareable.json --verify
```

- `sanitize` replaces detected secrets with stable placeholders like `[REDACTED:api_key:1]`.
  The same secret always gets the same placeholder, so the copy still analyzes the same way.
  `--verify` re-analyzes both files and confirms the findings match.
- Event IDs, event types, tool names, timestamps, and statuses are kept, so findings reproduce.
- The input file is never modified. Output is refused if it exists (unless you pass `--force`)
  or if it is the input file.
- Add `--pii` to also replace emails and phone numbers. Add your own patterns in `agentlens.toml`:

  ```toml
  [redaction]
  sensitive_fields = ["customer_ref"]           # whole value of these keys is replaced
  extra_patterns = ["internal\\.example\\.com"]  # regular expressions
  ```

**Redaction is best-effort.** It recognizes common formats (API keys such as `sk-...`,
AWS keys, GitHub and Slack tokens, JWTs, bearer tokens, `password=...` assignments,
private-key blocks, and sensitive field names). It will miss secrets in unusual formats.
Always read the sanitized file yourself before sharing it.
