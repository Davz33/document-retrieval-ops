# Document retrieval ops

![Records-office batch report with corpus facet strip, current citations, and miss reasons with spelling hints](screenshots/batch-report.png)

![Live Shiny search workbench with suggestions, facets, focused excerpts, pager, and pinned citations](docs/screenshots/workbench.png)

Ingest a small text corpus, score passages for a query, and print a citation a clerk can check.

The office name is still Lindenhof Records Office, Basel. Five golden files keep the citation tests fixed. The rest of `fixtures/corpus/` is U.S. Federal Register abstracts (public domain). See `fixtures/SOURCES.md`.

The loop is lexical. It does not call a model and it does not talk to a network.

Live demo: <https://document-retrieval-ops-workbench.workbench-demos.workers.dev> — Cloudflare-hosted Shiny search workbench (Cloudflare Containers; wakes on the first request after idle).

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,app]"
python -m document_retrieval_ops --window 8 "signed contracts kept"
python -m document_retrieval_ops --min-confidence 0.8 --explain "signed contracts kept"
python -m document_retrieval_ops --suggest --facets --context 6 "retention policys kept"
python -m document_retrieval_ops --page 2 --page-size 2 "signed contracts kept"
python -m document_retrieval_ops --batch --export-jsonl .demo-output/batch.jsonl
python -m document_retrieval_ops --batch --export-tsv .demo-output/batch.tsv
python -m document_retrieval_ops --batch --export-csv .demo-output/batch.csv
python -m document_retrieval_ops app
pytest
python -m document_retrieval_ops bench
```

`app` opens a search desk: type a query, pick a record type, set confidence, trim excerpts, apply a suggested rewrite, page through hits, pin citations you want to keep while you edit the query, and download hits as CSV. R: `Rscript r/analyze.R` after the TSV export.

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

### Round 3 desk features

- **Spelling and prefix suggestions** (`--suggest`): unknown query terms are matched against the indexed vocabulary. Prefix matches rank first, then edit distance up to one, then document frequency; two neighbours per term print as `suggest<TAB>term<TAB>a|b`. The batch report adds "Did you mean" hints to miss cards, and the workbench offers a rewrite picker with an **Apply suggestion** button.
- **Facet counts** (`--facets`): matched hits are counted by record type and file year and print as `facet<TAB>name<TAB>value<TAB>count`. The batch report opens with a catalogue facet strip; the workbench shows live chips for the current query.
- **Focused excerpts** (`--context N`): each snippet is trimmed to the tightest query span plus `N` words on each side, with `…` where text was cut. The workbench has an excerpt slider and a focused-excerpt card stack with highlighted terms.
- **Pagination** (`--page N`, `--page-size S`): ranked hits are sliced and a `page<TAB>N/pages<TAB>size=…<TAB>shown=…<TAB>total=…` line replaces the `query` line. The workbench adds Page, Prev, and Next controls.
- **Pinned citations** (workbench): pick a hit from the current page, pin it, and the tray keeps its citation, score, and snippet while the query changes. `Show pinned hits only` filters the desk; the CSV download carries a `pinned` column.

All three engines agree byte for byte on the new flags. `--export-csv` writes one row per query and hit with rank, citation, score, confidence, and snippet, and keeps misses with their reason.

Print and terminal snippets without `--context` stay unchanged, so earlier citations and scripts keep working.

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

The batch report is the records-office close. It says how many queries cited a passage, lists catalogue facet counts by record type and file year, shows which misses a clerk still has to read, and gives the next action plus a spelling hint on each miss card. Hits keep the citation and the marked snippet.

The workbench is the live search desk. A masthead carries the desk ledger (documents, passages, batch hit rate), then the current-query strip, a facet chip bar, and a two-column reading area: ranked record cards with record-type and year tags, confidence meters and highlighted excerpts on the left, a pinned-citation tray and spelling suggestions on the right. A signal-checks band below holds the slot donut, BM25 score bars and confidence histogram, then the sortable result grid and CSV download. Sidebar controls are grouped into Find, Read, and Hold & export. It opens with its sidebar closed on a phone and a toggle button to reveal the search controls. A batch run still writes the HTML report.

Phone captures: `docs/screenshots/workbench-mobile.png` (sidebar closed) and `docs/screenshots/workbench-mobile-open.png` (controls open with a typo query).

## Three engines

| Engine | Where |
| --- | --- |
| Python | `src/document_retrieval_ops/` |
| C++ | `cpp/` (`text.hpp`, `retrieval.hpp`, `main.cpp`) |
| Rattle | `rattle/` (`main.rs` host build; `main.rt` dialect source) |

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

Golden citation files are invented. The larger corpus is public Federal Register text. Ranking is BM25 over passages, not a search engine. Suggestions, facets, excerpts, and paging are lexical helpers over the same index; no model or external service is involved.

## Language notes

- `cpp/README.md`
- `rattle/README.md`
