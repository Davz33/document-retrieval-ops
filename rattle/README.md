# Retrieval loop in Rattle

The same corpus path lives here as a Rattle program (`retrieve_loop/src/main.rt`). Ingest the text files, filter by catalog type and date, score with BM25 (`k1 = 1.2`, `b = 0.75`) plus phrase bigram boost, honour `--min-confidence` and `--explain`, wrap query terms as `**term**`, and print a citation a clerk can check.

[Rattle](https://github.com/anthropics/rattle) is a Rust-like language. The compiler targets **x86-64 Linux**. Unproved builds make no safety guarantees. The dialect is Rust, so `main.rs` is the host build of the same program. The `rattle` compiler is not on PATH in this kit.

```mermaid
flowchart LR
  A[corpus plus catalog] --> B[type and date filter]
  B --> C[BM25 and window]
  C --> D[citation with span and confidence]
  C --> E[miss reason]
  D --> F[batch summary]
  E --> F
```

A blank line starts a new passage. `--window N` keeps a hit only when every query term sits inside N tokens. `--batch` runs `fixtures/queries.json`.

## Run

```bash
# Linux x86-64 with rattle-run, when the compiler is installed
rattle-run rattle/retrieve_loop -- "how long are signed contracts kept"

# This laptop: rustc of the dialect source
rustc -C opt-level=3 -o rattle/retrieve_loop/retrieve_loop rattle/retrieve_loop/src/main.rs
./rattle/retrieve_loop/retrieve_loop "how long are signed contracts kept"
./rattle/retrieve_loop/retrieve_loop --batch
```

The host build also implements `--suggest`, `--facets`, `--context N`, and `--page`/`--page-size`, and matches the Python and C++ output byte for byte. The host crate is split into `src/main.rs`, `src/retrieval.rs`, `src/desk.rs`, and `src/json_parse.rs`; `src/main.rt` keeps the single-file dialect source in step.

`pytest tests/test_rattle.py` builds the host binary and checks the golden fixtures.

`python -m document_retrieval_ops bench` times Python, C++, and this host binary on the same generated corpus.
