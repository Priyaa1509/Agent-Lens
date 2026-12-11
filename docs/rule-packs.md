# Rule packs

Rules live in a versioned YAML file. The bundled pack is
`src/agentlens/rules/packs/baseline.yaml`. A rule **configures** a reviewed detector; it
never contains code.

```yaml
- id: RLB-004                      # three capital letters, dash, three digits
  name: Possible loop (repeated identical tool calls)
  category: reliability            # reliability | security | evaluation
  severity: medium                 # info | low | medium | high | critical (default; a detector may lower it)
  detector: possible_loop          # must be a registered detector name
  description: ...
  params: {min_repeats: 3}         # only parameters the detector declares
  evidence_requirements: [repeated_tool_call]
  limitations: [...]
  recommendations: [...]
  explanation: >                   # shown by `agentlens explain RLB-004`
    ...
  enabled_by_default: true
  requires_policy: false
```

## Safety rules

- Detector names map to an allowlist in `src/agentlens/detectors/__init__.py`. Unknown
  names, unknown fields, and unknown or wrongly typed parameters are rejected (AL-E060)
  before analysis starts.
- Rule files are loaded with safe YAML. Nothing is imported or executed from them.

## Tuning without editing the pack

```toml
# agentlens.toml
[rules]
disabled = ["RLB-003"]
params = { "RLB-004" = { min_repeats = 5 } }
```

## Adding a detector

1. Write a function `(ctx, rule, params) -> DetectorResult` in `src/agentlens/detectors/`.
2. Register it in `DETECTORS` with its parameter defaults.
3. Add a rule entry to the pack.
4. Add tests: a positive case, a negative case, and at least one benign lookalike that must not trigger.
5. Add or update a benchmark case.
