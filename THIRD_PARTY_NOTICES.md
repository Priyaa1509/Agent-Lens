# Third-party notices

## AgentDebugX

Parts of `src/agentlens/adapters/` port the format-detection rules and field mappings of
AgentDebugX's offline importers (`src/agentdebug/ingest/adapters/importers.py`,
`trajdebug.py`, `gaia_odr.py`). Two bundled samples are copied from that repository:
`src/agentlens/samples/agentdebugx-sample-trace.json` (from `examples/sample_trace.json`)
and `src/agentlens/samples/codex-rollout.jsonl` (from `tests/fixtures/codex/rollout.jsonl`).

- Source: https://github.com/AgentDebugX/AgentDebugX
- Commit reviewed: 2437c73c3183e6b6495259dfbb12464a7f07f6b8
- License: MIT

The code was rewritten to produce AgentLens's generic trace format rather than copied
verbatim. Behavior changes are documented in each module's docstring and in docs/adapters.md.

```text
MIT License

Copyright (c) 2024 Haofei Yu

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
