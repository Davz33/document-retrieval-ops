# Document retrieval ops

Ingest a small text corpus, score passages for a query, and print a citation a clerk can check.

The office name is still Lindenhof Records Office, Basel. Five golden files keep the citation tests fixed. The rest of `fixtures/corpus/` is U.S. Federal Register abstracts (public domain). See `fixtures/SOURCES.md`.

The loop is lexical. It does not call a model and it does not talk to a network.

![Records-office batch report with current citations and miss reasons](screenshots/batch-report.png)

![Live Shiny search workbench with query-tied slot, score and confidence charts](docs/screenshots/workbench.png)

Live demo: <https://document-retrieval-ops-workbench.telezueri.workers.dev> — Cloudflare-hosted Shiny search workbench (Cloudflare Containers; wakes on the first request after idle).

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,app]"
python -m document_retrieval_ops --window 8 "signed contracts kept"
python -m document_retrieval_ops --min-confidence 0.8 --explain "signed contracts kept"
python -m document_retrieval_ops --batch --export-jsonl .demo-output/batch.jsonl
python -m document_retrieval_ops --batch --export-tsv .demo-output/batch.tsv
python -m document_retrieval_ops app
pytest
python -m document_retrieval_ops bench
```

`app` opens a search desk: type a query, filter by record type, set confidence, download hits. R: `Rscript r/analyze.R` after the TSV export.

`--batch` writes `.demo-output/batch-report.html`. `--html` writes the same page.

## Workflow

Each file in `fixtures/corpus/` is one document. The file stem is the document id. A blank line starts a new passage. `fixtures/catalog.json` gives each document a record type and a file date.

1. Drop passages whose type or date is outside the request. That happens before any scoring.
2. Score the remaining passages with Okapi BM25 plus a small boost when consecutive query terms appear as a phrase in the passage. Stopwords are ignored.
3. If `--window N` is set, keep the passage only when every query term sits inside some span of N tokens.
4. `--min-confidence R` drops hits whose term-coverage ratio is below `R`. The miss reason becomes `low confidence` when a passage matched but was filtered out.
5. The citation is `doc_id#passage:start-end`. The numbers are token offsets in that passage.
6. `confidence` is the share of query terms that actually appear in the snippet (`0.75` means three of four).
7. Query terms in the printed snippet are wrapped as `**term**`. The HTML report uses `<mark>`.
8. A query with no snippet is a miss. The reason is `no type match`, `out of range`, `low confidence`, or `no term hit`.
9. `--batch` runs `fixtures/queries.json` and prints how many queries hit, how many missed, the mean confidence of the top hits, and the query id with the weakest top hit. `--export-jsonl` and `--export-tsv` write one row per query. `--explain` prints per-term BM25 contributions for each hit.
10. The HTML batch header lists corpus size: document count, passage count, and indexed vocabulary.

BM25 uses the Lucene defaults `k1 = 1.2` and `b = 0.75`. `k1` saturates term frequency. `b` scales length against the average passage in the filtered pool. IDF is `ln(1 + (N - n + 0.5) / (n + 0.5))`.

```mermaid
flowchart LR
  A[corpus plus catalog] --> B[type and date filter]
  B --> C[BM25 and window]
  C --> D[citation with span and confidence]
  C --> E[miss reason]
  D --> F[batch summary]
  E --> F
```

Golden query: `how long are signed contracts kept` cites `doc-retention-policy` and the passage that says seven years. With no window it still matches, and confidence is below 1 because the word "long" is not in the passage.

## Reports

The batch report is the records-office close. It says how many queries cited a passage, which misses a clerk still has to read, and the next action on each miss card. Hits keep the citation and the marked snippet.

The workbench is the live search desk. A batch run still writes the HTML report.

## Three engines

| Engine | Where |
| --- | --- |
| Python | `src/document_retrieval_ops/` |
| C++ | `cpp/` |
| Rattle | `rattle/` |

```bash
make -C cpp
./cpp/build/retrieve_loop "how long are signed contracts kept"
rustc -C opt-level=3 -o rattle/retrieve_loop/retrieve_loop rattle/retrieve_loop/src/main.rs
./rattle/retrieve_loop/retrieve_loop --batch
```

`python -m document_retrieval_ops bench` copies the public corpus into `fixtures/bench/data/` when that slice is already on disk, times all three engines, and prints which host engine was faster.

On this laptop, 24 December 2026, 355 documents and 80 queries, mean of 3 runs:

| Engine | Mean wall time |
| --- | --- |
| Python | 1119.3 ms |
| C++ | 673.9 ms |
| Rattle (rustc of dialect source) | 814.1 ms |

Faster host engine on that run: C++. The Rattle compiler is not on PATH here; the host row is `rustc` of the dialect source.

## Docker

Optional. From this folder:

```bash
docker run --rm -v "$PWD":/app -w /app python:3.12-slim \
  bash -lc 'pip install -e . && python -m document_retrieval_ops --batch'
```

## Cloudflare Containers

The hosted workbench runs on Cloudflare Containers (one `basic` instance, sleeps after 10 minutes idle). To redeploy from the repo root:

```bash
cd cloudflare
npm install
npx wrangler deploy
```

`wrangler.jsonc` builds the image from the repo root with `.dockerignore`, pins the public host in `src/index.ts`, and proxies WebSockets to Shiny.

For a Terraform-managed copy (separate Worker named `<repo>-workbench-tf`), see `cloudflare/terraform/README.md`. The script there builds and pushes the same Dockerfile, applies the Worker, Version and deployment with the Cloudflare Terraform provider, and registers the Durable Object container application through the API.

## Honesty

Golden citation files are invented. The larger corpus is public Federal Register text. Ranking is BM25 over passages, not a search engine.

## Language notes

- `cpp/README.md`
- `rattle/README.md`
