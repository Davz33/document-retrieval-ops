# Retrieval loop in C++

Same core path as the Python kit.

Read `fixtures/corpus/*.txt`. A blank line starts a new passage. `fixtures/catalog.json` gives each document a record type and a file date. Type and date filters run before scoring. BM25 ranks passages after stopwords are dropped (`k1 = 1.2`, `b = 0.75`), with a phrase bigram boost by default (`--no-phrase-boost` turns it off). `--window N` keeps a passage only when every query term sits inside some span of N tokens. `--min-confidence` filters weak term coverage; `--explain` prints BM25 term rows. Printed snippets wrap query terms as `**term**`.

The citation is `doc_id#passage:start-end`. Confidence is the share of query terms that appear in the snippet.

```mermaid
flowchart LR
  A[corpus plus catalog] --> B[type and date filter]
  B --> C[BM25 and window]
  C --> D[citation with span and confidence]
  C --> E[miss reason]
  D --> F[batch summary]
  E --> F
```

## Build and run

```bash
make -C cpp
./cpp/build/retrieve_loop "how long are signed contracts kept"
./cpp/build/retrieve_loop --window 8 "signed contracts kept"
./cpp/build/retrieve_loop --batch
```

`--batch` runs `fixtures/queries.json` and prints the same summary line as Python. `--counts` prints only that summary, which the bench uses so a large generated corpus is not printed hit by hit.

The round-3 flags match the Python kit: `--suggest` prints spelling and prefix neighbours, `--facets` prints record-type and year counts, `--context N` trims snippets around the tightest span, and `--page N --page-size S` slices ranked hits behind a `page` line. Source layout: `src/text.hpp` (files, tokens, catalog), `src/retrieval.hpp` (BM25, spans, citations, desk helpers), `src/main.cpp` (CLI).

From the repo root, `pytest tests/test_cpp.py` compiles this binary and checks the golden fixtures.
