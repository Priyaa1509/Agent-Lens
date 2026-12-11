# Security and privacy model

## What AgentLens protects

Trace contents (prompts, user data, credentials, tool arguments), generated reports,
and the integrity of analysis results.

## Controls

| Threat | Control |
|---|---|
| Instructions inside a trace try to steer the analyzer | Trace text is only ever data. No model is used in this version. Nothing in a trace is executed, imported, or evaluated. |
| Hostile JSON (huge, deeply nested, NaN, invalid UTF-8) | Size checked before reading, plus event-count, field-length, and nesting limits. Strict parsing with located errors. |
| Hostile YAML (policies, rule packs) | `yaml.safe_load` only (no Python objects), a 1 MB size limit, and strict schemas where unknown fields are errors. |
| Rule packs as an attack surface | Rules can only name detectors from a fixed allowlist. No dynamic imports. |
| Secret leakage via reports, errors, or logs | Redaction is applied to every excerpt, the timeline, and the text of internal error messages. `--debug` tracebacks are redacted too. |
| HTML report injection (XSS) | Data is embedded as escaped JSON and rendered with `textContent` only. A Content-Security-Policy blocks all network requests. |
| Markdown report injection | All trace-derived text is escaped, and excerpts are in code spans. |
| Writing to attacker-chosen paths | Output paths come only from your command-line arguments, never from trace content. The input file is never overwritten, and writes are atomic. |
| Web server exposure (`agentlens serve`) | Binds to 127.0.0.1 by default and warns on other hosts. No storage, no accounts. Strict CSP, `nosniff`, `no-referrer`. Uploads are size-limited. CORS is off unless `--cors-origin` is given. |
| Hostile input to format adapters | Adapters only read parsed JSON. Shape errors become AL-E008, and a fuzz test feeds random JSON to every adapter. The GAIA adapter never evaluates text (no `literal_eval`). |
| Accidental network access | No network calls and no telemetry. (`agentlens ui` opens a local file in your browser.) |
| Over-trusting findings | Severity is separate from confidence. Hypotheses are labelled. Causation and impact are never claimed from sequence alone. |

## Known limitations

- Pattern-based detectors miss novel attacks and can flag benign text.
- Redaction can miss secrets in unusual formats.
- A trace may omit what really happened. A missing event may be the exporter's fault.
- A policy violation does not by itself prove external impact.

Report vulnerabilities as described in [SECURITY.md](../SECURITY.md).
