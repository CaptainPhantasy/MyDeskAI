# Security gates

Install and test the exact locked environment:

```bash
uv sync --frozen
uv run pip-audit --local --ignore-vuln PYSEC-2026-311
```

`PYSEC-2026-311` concerns Chroma server authorization. My Desk AI does not
start or expose a Chroma server; CrewAI uses the dependency only for local
embedded storage. Chroma 1.5.9 is the latest available release and the
advisory currently has no fixed version. The exception must be removed when a
fixed Chroma release becomes available.

The lock deliberately overrides CrewAI's older Chroma, json-repair, and
PyArrow caps with security-fixed releases. The full application and tool gates
must pass before those overrides change.
