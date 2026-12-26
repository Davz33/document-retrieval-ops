//! Retrieval loop. Same corpus path as the Python kit.

use std::collections::{HashMap, HashSet};
use std::env;
use std::fs;
use std::path::{Path, PathBuf};

mod json_parse;
mod retrieval;
mod desk;

use json_parse::{field, json_str, parse_value, Json};
use desk::{corpus_df, excerpt, page_slice, print_facets, print_suggest_lines, suggest_terms};
use retrieval::{
    bm25_idf, collapse_ws, citation, highlight_terms, miss_reason, phrase_bigram_boost,
    retrieve, unique_terms,
};

const STOP: &[&str] = &[
    "a", "an", "and", "are", "for", "how", "in", "is", "of", "on", "or", "the", "to",
];

#[derive(Clone)]
struct Passage {
    doc_id: String,
    index: i32,
    text: String,
}

#[derive(Clone)]
struct Hit {
    doc_id: String,
    passage_index: i32,
    score: f64,
    snippet: String,
    span_start: i32,
    span_end: i32,
    has_span: bool,
    confidence: f64,
}

struct QueryRow {
    id: String,
    query: String,
    golden: bool,
    window: Option<i32>,
    record_type: String,
    date_from: String,
    date_to: String,
}

struct CatalogRow {
    record_type: String,
    date: String,
}

fn tokenize(text: &str) -> Vec<String> {
    let stop: HashSet<&str> = STOP.iter().copied().collect();
    let low = text.to_ascii_lowercase();
    let mut out = Vec::new();
    let mut cur = String::new();
    for c in low.chars() {
        if c.is_ascii_alphanumeric() {
            cur.push(c);
        } else if !cur.is_empty() {
            if !stop.contains(cur.as_str()) {
                out.push(cur.clone());
            }
            cur.clear();
        }
    }
    if !cur.is_empty() && !stop.contains(cur.as_str()) {
        out.push(cur);
    }
    out
}

fn split_passages(text: &str) -> Vec<String> {
    let body = text.trim();
    let mut chunks = Vec::new();
    let mut cur = String::new();
    for line in body.lines() {
        if line.trim().is_empty() {
            let piece = cur.trim().to_string();
            if !piece.is_empty() {
                chunks.push(piece);
            }
            cur.clear();
            continue;
        }
        if !cur.is_empty() {
            cur.push('\n');
        }
        cur.push_str(line);
    }
    let piece = cur.trim().to_string();
    if !piece.is_empty() {
        chunks.push(piece);
    }
    chunks
}

fn ingest_corpus(corpus_dir: &Path) -> Vec<Passage> {
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(entries) = fs::read_dir(corpus_dir) {
        for entry in entries.flatten() {
            let path = entry.path();
            if path.extension().and_then(|s| s.to_str()) == Some("txt") {
                files.push(path);
            }
        }
    }
    files.sort();
    let mut passages = Vec::new();
    for path in files {
        let doc_id = path
            .file_stem()
            .and_then(|s| s.to_str())
            .unwrap_or("")
            .to_string();
        let body = fs::read_to_string(&path).unwrap_or_else(|_| {
            eprintln!("cannot open {}", path.display());
            std::process::exit(1);
        });
        for (index, text) in split_passages(&body).into_iter().enumerate() {
            passages.push(Passage {
                doc_id: doc_id.clone(),
                index: index as i32,
                text,
            });
        }
    }
    passages
}

fn load_catalog(path: &Path) -> HashMap<String, CatalogRow> {
    let mut catalog = HashMap::new();
    let text = match fs::read_to_string(path) {
        Ok(t) => t,
        Err(_) => return catalog,
    };
    let mut i = 0;
    let root = parse_value(text.as_bytes(), &mut i);
    if let Some(Json::Arr(docs)) = field(&root, "documents") {
        for row in docs {
            catalog.insert(
                json_str(row, "doc_id"),
                CatalogRow {
                    record_type: json_str(row, "record_type"),
                    date: json_str(row, "date"),
                },
            );
        }
    }
    catalog
}

fn load_queries(path: &Path) -> Vec<QueryRow> {
    let text = fs::read_to_string(path).unwrap_or_else(|_| {
        eprintln!("cannot open {}", path.display());
        std::process::exit(1);
    });
    let mut i = 0;
    let root = parse_value(text.as_bytes(), &mut i);
    let mut rows = Vec::new();
    if let Some(Json::Arr(queries)) = field(&root, "queries") {
        for row in queries {
            let golden = matches!(field(row, "golden"), Some(Json::Bool(true)));
            let window = match field(row, "window") {
                Some(Json::Num(n)) => Some(*n as i32),
                _ => None,
            };
            rows.push(QueryRow {
                id: json_str(row, "id"),
                query: json_str(row, "query"),
                golden,
                window,
                record_type: json_str(row, "record_type"),
                date_from: json_str(row, "date_from"),
                date_to: json_str(row, "date_to"),
            });
        }
    }
    rows
}

pub fn passage_allowed(
    passage: &Passage,
    catalog: &HashMap<String, CatalogRow>,
    record_type: &str,
    date_from: &str,
    date_to: &str,
) -> bool {
    if record_type.is_empty() && date_from.is_empty() && date_to.is_empty() {
        return true;
    }
    let meta = match catalog.get(&passage.doc_id) {
        Some(row) => row,
        None => return false,
    };
    if !record_type.is_empty() && meta.record_type != record_type {
        return false;
    }
    if !date_from.is_empty() && meta.date.as_str() < date_from {
        return false;
    }
    if !date_to.is_empty() && meta.date.as_str() > date_to {
        return false;
    }
    true
}

fn print_hit(hit: &Hit, query: &str, context: i32) {
    let terms: HashSet<String> = tokenize(query).into_iter().collect();
    let mut body = collapse_ws(&hit.snippet);
    if context >= 0 {
        body = excerpt(&body, query, context);
    }
    println!(
        "{}\tscore={:.4}\tconfidence={:.2}\t{}",
        citation(hit),
        hit.score,
        hit.confidence,
        highlight_terms(&body, &terms)
    );
}

struct Args {
    query: String,
    corpus: PathBuf,
    catalog: PathBuf,
    queries: PathBuf,
    top_k: usize,
    window: Option<i32>,
    record_type: String,
    date_from: String,
    date_to: String,
    golden: bool,
    batch: bool,
    html: bool,
    counts: bool,
    min_confidence: Option<f64>,
    no_phrase_boost: bool,
    explain: bool,
    suggest: bool,
    facets: bool,
    context: i32,
    page: Option<i32>,
    page_size: Option<i32>,
}

fn parse_args() -> Args {
    let raw: Vec<String> = env::args().skip(1).collect();
    let mut args = Args {
        query: String::new(),
        corpus: PathBuf::from("fixtures/corpus"),
        catalog: PathBuf::from("fixtures/catalog.json"),
        queries: PathBuf::from("fixtures/queries.json"),
        top_k: 3,
        window: None,
        record_type: String::new(),
        date_from: String::new(),
        date_to: String::new(),
        golden: false,
        batch: false,
        html: false,
        counts: false,
        min_confidence: None,
        no_phrase_boost: false,
        explain: false,
        suggest: false,
        facets: false,
        context: -1,
        page: None,
        page_size: None,
    };
    let mut i = 0;
    while i < raw.len() {
        let a = &raw[i];
        let mut take = |name: &str| -> String {
            i += 1;
            if i >= raw.len() {
                eprintln!("missing value for {name}");
                std::process::exit(2);
            }
            raw[i].clone()
        };
        match a.as_str() {
            "--corpus" => args.corpus = PathBuf::from(take("--corpus")),
            "--catalog" => args.catalog = PathBuf::from(take("--catalog")),
            "--queries" => args.queries = PathBuf::from(take("--queries")),
            "--top-k" => args.top_k = take("--top-k").parse().unwrap_or(3),
            "--window" => args.window = Some(take("--window").parse().unwrap_or(0)),
            "--type" => args.record_type = take("--type"),
            "--from" => args.date_from = take("--from"),
            "--to" => args.date_to = take("--to"),
            "--golden" => args.golden = true,
            "--batch" => args.batch = true,
            "--html" => args.html = true,
            "--counts" => args.counts = true,
            "--min-confidence" => {
                args.min_confidence = Some(take("--min-confidence").parse().unwrap_or(0.0))
            }
            "--no-phrase-boost" => args.no_phrase_boost = true,
            "--explain" => args.explain = true,
            "--suggest" => args.suggest = true,
            "--facets" => args.facets = true,
            "--context" => args.context = take("--context").parse().unwrap_or(-1),
            "--page" => args.page = Some(take("--page").parse().unwrap_or(1)),
            "--page-size" => args.page_size = Some(take("--page-size").parse().unwrap_or(0)),
            other if other.starts_with('-') => {
                eprintln!("unknown flag {other}");
                std::process::exit(2);
            }
            other => {
                if args.query.is_empty() {
                    args.query = other.to_string();
                } else {
                    args.query.push(' ');
                    args.query.push_str(other);
                }
            }
        }
        i += 1;
    }
    args
}

fn print_explain(
    query_terms: &[String],
    tokens: &[String],
    n_docs: f64,
    avgdl: f64,
    df: &HashMap<String, i32>,
    phrase_boost: bool,
) {
    let mut counts: HashMap<String, i32> = HashMap::new();
    for tok in tokens {
        *counts.entry(tok.clone()).or_insert(0) += 1;
    }
    let dl = tokens.len() as f64;
    for term in unique_terms(query_terms) {
        let tf = *counts.get(&term).unwrap_or(&0);
        if tf == 0 {
            continue;
        }
        let freq = *df.get(&term).unwrap_or(&0) as f64;
        let idf = bm25_idf(n_docs, freq);
        let denom = tf as f64 + 1.2 * (1.0 - 0.75 + 0.75 * dl / avgdl);
        let contrib = idf * (tf as f64 * 2.2) / denom;
        println!("explain\t{term}\tidf={idf:.4}\ttf={tf}\tcontrib={contrib:.4}");
    }
    if phrase_boost {
        let boost = phrase_bigram_boost(query_terms, tokens);
        if boost > 0.0 {
            println!("explain\tphrase_boost\tcontrib={boost:.4}");
        }
    }
}

fn main() {
    let args = parse_args();
    let phrase = !args.no_phrase_boost;
    let passages = ingest_corpus(&args.corpus);
    let catalog = load_catalog(&args.catalog);
    if args.batch {
        let rows = load_queries(&args.queries);
        let vocab = corpus_df(&passages);
        let mut hits_n = 0usize;
        let mut misses = 0usize;
        let mut conf_sum = 0.0;
        let mut weakest = String::new();
        let mut weakest_conf = 0.0;
        let mut have_weak = false;
        let use_pages = args.page.is_some() || args.page_size.is_some();
        for row in &rows {
            let hits = retrieve(
                &row.query,
                &passages,
                usize::MAX,
                row.window,
                &row.record_type,
                &row.date_from,
                &row.date_to,
                &catalog,
                args.min_confidence,
                phrase,
            );
            if !hits.is_empty() {
                hits_n += 1;
                conf_sum += hits[0].confidence;
                if !have_weak
                    || hits[0].confidence < weakest_conf
                    || (hits[0].confidence == weakest_conf && row.id < weakest)
                {
                    weakest = row.id.clone();
                    weakest_conf = hits[0].confidence;
                    have_weak = true;
                }
                if !args.counts {
                    let shown: Vec<Hit>;
                    let mut line: Option<String> = None;
                    if use_pages {
                        let (sliced, text) = page_slice(
                            &hits,
                            args.page.is_some(),
                            args.page.unwrap_or(1),
                            args.page_size.is_some(),
                            args.page_size.unwrap_or(0),
                            args.top_k,
                        );
                        shown = sliced;
                        line = Some(text);
                    } else {
                        shown = hits.iter().take(args.top_k).cloned().collect();
                    }
                    match line {
                        Some(text) => println!("{text}"),
                        None => println!("query\t{}", row.query),
                    }
                    let query_terms = tokenize(&row.query);
                    let pool: Vec<Passage> = passages
                        .iter()
                        .filter(|p| {
                            passage_allowed(
                                p,
                                &catalog,
                                &row.record_type,
                                &row.date_from,
                                &row.date_to,
                            )
                        })
                        .cloned()
                        .collect();
                    let n_docs = pool.len() as f64;
                    let mut total_len = 0usize;
                    let mut df: HashMap<String, i32> = HashMap::new();
                    for passage in &pool {
                        let ptoks = tokenize(&passage.text);
                        total_len += ptoks.len();
                        let seen: HashSet<String> = ptoks.into_iter().collect();
                        for term in seen {
                            *df.entry(term).or_insert(0) += 1;
                        }
                    }
                    let avgdl = if pool.is_empty() {
                        0.0
                    } else {
                        total_len as f64 / n_docs
                    };
                    for hit in &shown {
                        print_hit(hit, &row.query, args.context);
                        if args.explain {
                            print_explain(
                                &query_terms,
                                &tokenize(&hit.snippet),
                                n_docs,
                                avgdl,
                                &df,
                                phrase,
                            );
                        }
                    }
                    if args.suggest {
                        print_suggest_lines(&suggest_terms(&row.query, &vocab));
                    }
                    if args.facets {
                        print_facets(&hits, &catalog);
                    }
                }
                continue;
            }
            misses += 1;
            if !args.counts {
                let reason = miss_reason(
                    &row.query,
                    &passages,
                    &catalog,
                    row.window,
                    &row.record_type,
                    &row.date_from,
                    &row.date_to,
                    args.min_confidence,
                    phrase,
                );
                if !use_pages {
                    println!("query\t{}", row.query);
                }
                println!("missing\t{}\t{}\t{}", row.id, reason, row.query);
                if args.suggest {
                    print_suggest_lines(&suggest_terms(&row.query, &vocab));
                }
            }
        }
        let mean = if hits_n == 0 { 0.0 } else { conf_sum / hits_n as f64 };
        let weak = if have_weak { weakest } else { "none".to_string() };
        println!(
            "summary\tqueries={}\thits={}\tmisses={}\tmean_confidence={:.2}\tweakest={}",
            rows.len(),
            hits_n,
            misses,
            mean,
            weak
        );
        std::process::exit(if misses == 0 { 0 } else { 1 });
    }

    let mut query = args.query.clone();
    if args.golden || query.is_empty() {
        for row in load_queries(&args.queries) {
            if row.golden {
                query = row.query;
                break;
            }
        }
    }
    let use_pages = args.page.is_some() || args.page_size.is_some();
    let hits = retrieve(
        &query,
        &passages,
        if use_pages { usize::MAX } else { args.top_k },
        args.window,
        &args.record_type,
        &args.date_from,
        &args.date_to,
        &catalog,
        args.min_confidence,
        phrase,
    );
    let mut shown: Vec<Hit> = Vec::new();
    let mut line: Option<String> = None;
    if use_pages {
        let (sliced, text) = page_slice(
            &hits,
            args.page.is_some(),
            args.page.unwrap_or(1),
            args.page_size.is_some(),
            args.page_size.unwrap_or(0),
            args.top_k,
        );
        shown = sliced;
        line = Some(text);
    } else {
        shown = hits.clone();
    }
    if hits.is_empty() {
        if args.counts {
            println!("hits\t0");
        } else {
            match line {
                Some(text) => println!("{text}"),
                None => println!("query\t{query}"),
            }
            let reason = miss_reason(
                &query,
                &passages,
                &catalog,
                args.window,
                &args.record_type,
                &args.date_from,
                &args.date_to,
                args.min_confidence,
                phrase,
            );
            println!("missing\tad-hoc\t{reason}\t{query}");
            if args.suggest {
                print_suggest_lines(&suggest_terms(&query, &corpus_df(&passages)));
            }
        }
        std::process::exit(1);
    }
    if args.counts {
        println!("hits\t{}", shown.len());
        if shown.is_empty() {
            std::process::exit(1);
        }
        return;
    }
    match line {
        Some(text) => println!("{text}"),
        None => println!("query\t{query}"),
    }
    let query_terms = tokenize(&query);
    let pool: Vec<Passage> = passages
        .iter()
        .filter(|p| {
            passage_allowed(
                p,
                &catalog,
                &args.record_type,
                &args.date_from,
                &args.date_to,
            )
        })
        .cloned()
        .collect();
    let n_docs = pool.len() as f64;
    let mut total_len = 0usize;
    let mut df: HashMap<String, i32> = HashMap::new();
    for passage in &pool {
        let ptoks = tokenize(&passage.text);
        total_len += ptoks.len();
        let seen: HashSet<String> = ptoks.into_iter().collect();
        for term in seen {
            *df.entry(term).or_insert(0) += 1;
        }
    }
    let avgdl = if pool.is_empty() {
        0.0
    } else {
        total_len as f64 / n_docs
    };
    for hit in &shown {
        print_hit(hit, &query, args.context);
        if args.explain {
            print_explain(
                &query_terms,
                &tokenize(&hit.snippet),
                n_docs,
                avgdl,
                &df,
                phrase,
            );
        }
    }
    if args.suggest {
        print_suggest_lines(&suggest_terms(&query, &corpus_df(&passages)));
    }
    if args.facets {
        print_facets(&hits, &catalog);
    }
    if shown.is_empty() {
        std::process::exit(1);
    }
}
