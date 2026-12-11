# Security policy

AgentLens is a security-adjacent tool, so we take reports seriously.

## Reporting a vulnerability

Please **do not open a public issue** for vulnerabilities. Use the repository's private
"Report a vulnerability" feature (GitHub Security Advisories), or contact the maintainers
privately. Include the AgentLens version, the steps to reproduce, and a **sanitized**
trace if one is needed (`agentlens sanitize`, then review the file yourself).

We aim to acknowledge reports within 7 days.

## In scope

- Code execution triggered by a trace, policy, rule pack, or config file
- Secrets appearing unredacted in reports, errors, or logs when they match documented patterns
- Script injection in the HTML report, or link/HTML injection in the Markdown report
- Writing files outside the user-specified output path, or modifying the input trace
- Any network access by AgentLens

## Out of scope

- Detection misses or false positives in pattern-based rules (please open a normal issue with a benign or adversarial example)
- Secrets in formats that the documentation says are not recognized

See [docs/security-model.md](docs/security-model.md) for the threat model.
