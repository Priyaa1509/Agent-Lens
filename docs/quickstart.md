# Quickstart

This takes about five minutes, and you don't need a config file.

## 1. Install (from source until the package is published)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
python -m pip install -e .
```

## 2. See it work

<!-- docs-test:start -->
```bash
agentlens demo
agentlens inspect examples/traces/injection-chain.json
agentlens analyze examples/traces/injection-chain.json --policy examples/policies/example-policy.yaml
agentlens explain SEC-004
```
<!-- docs-test:end -->

`demo` prints a short summary and writes `agentlens-reports/demo/demo-support-refund.{md,json,html}`.
Open the `.html` file in a browser to explore it interactively.

## 3. Analyze your own trace

```bash
agentlens validate-trace path/to/your-trace.json   # does it load? what was not understood?
agentlens analyze path/to/your-trace.json          # reports go to ./agentlens-reports/
agentlens ui path/to/your-trace.json               # open the interactive report
```

If your trace isn't in the generic format yet, see [trace-schema.md](trace-schema.md) and
[convert-your-own-format.md](convert-your-own-format.md).

## 4. Add a policy

Policy checks report **not evaluated** until you supply a policy:

```bash
agentlens init --template minimal      # or read-only-agent, customer-support
agentlens policy validate policy.yaml --trace path/to/your-trace.json
agentlens analyze path/to/your-trace.json --policy policy.yaml
```

## 5. Use it in CI

```bash
agentlens analyze traces/run.json --policy policy.yaml --fail-on high
```

This exits with `1` when any finding is `high` or worse. See [ci-integration.md](ci-integration.md).
