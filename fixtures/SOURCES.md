# Public fixture sources

Retrieved **2026-12-24**.

| Asset | Source | License |
|-------|--------|---------|
| Demo corpus (350+ files) | [Federal Register API](https://www.federalregister.gov/developers/documentation/api/v1) — document abstracts | U.S. Government work (public domain) |
| Golden Lindenhof docs (`doc-citation-guide`, etc.) | Local fictional edge-case set (unchanged) | N/A — demo-only prose |

Regenerate the Federal Register slice:

```bash
python3 scripts/fetch_public_corpus.py --max-docs 350
```

Bench corpus under `fixtures/bench/data/corpus/` is a copy of the demo corpus for offline timing runs.