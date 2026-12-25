//! Retrieval loop. Same corpus path as the Python kit.

use std::collections::{HashMap, HashSet};
use std::env;
use std::fs;
use std::path::{Path, PathBuf};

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

#[derive(Clone)]
enum Json {
    Null,
    Bool(bool),
    Num(f64),
    Str(String),
    Arr(Vec<Json>),
    Obj(Vec<(String, Json)>),
}

fn skip_ws(t: &[u8], i: &mut usize) {
    while *i < t.len() && t[*i].is_ascii_whitespace() {
        *i += 1;
    }
}

fn parse_string(t: &[u8], i: &mut usize) -> String {
    if *i >= t.len() || t[*i] != b'"' {
        panic!("expected string");
    }
    *i += 1;
    let mut out = String::new();
    while *i < t.len() && t[*i] != b'"' {
        if t[*i] == b'\\' && *i + 1 < t.len() {
            *i += 1;
        }
        out.push(t[*i] as char);
        *i += 1;
    }
    if *i >= t.len() {
        panic!("unterminated string");
    }
    *i += 1;
    out
}

fn parse_value(t: &[u8], i: &mut usize) -> Json {
    skip_ws(t, i);
    if *i >= t.len() {
        panic!("unexpected end of json");
    }
    if t[*i] == b'"' {
        return Json::Str(parse_string(t, i));
    }
    if t[*i] == b'{' {
        *i += 1;
        let mut obj = Vec::new();
        skip_ws(t, i);
        if *i < t.len() && t[*i] == b'}' {
            *i += 1;
            return Json::Obj(obj);
        }
        loop {
            skip_ws(t, i);
            let key = parse_string(t, i);
            skip_ws(t, i);
            if *i >= t.len() || t[*i] != b':' {
                panic!("expected colon");
            }
            *i += 1;
            obj.push((key, parse_value(t, i)));
            skip_ws(t, i);
            if *i < t.len() && t[*i] == b',' {
                *i += 1;
                continue;
            }
            if *i < t.len() && t[*i] == b'}' {
                *i += 1;
                return Json::Obj(obj);
            }
            panic!("expected comma or closing brace");
        }
    }
    if t[*i] == b'[' {
        *i += 1;
        let mut arr = Vec::new();
        skip_ws(t, i);
        if *i < t.len() && t[*i] == b']' {
            *i += 1;
            return Json::Arr(arr);
        }
        loop {
            arr.push(parse_value(t, i));
            skip_ws(t, i);
            if *i < t.len() && t[*i] == b',' {
                *i += 1;
                continue;
            }
            if *i < t.len() && t[*i] == b']' {
                *i += 1;
                return Json::Arr(arr);
            }
            panic!("expected comma or closing bracket");
        }
    }
    if t[*i..].starts_with(b"true") {
        *i += 4;
        return Json::Bool(true);
    }
    if t[*i..].starts_with(b"false") {
        *i += 5;
        return Json::Bool(false);
    }
    if t[*i..].starts_with(b"null") {
        *i += 4;
        return Json::Null;
    }
    let start = *i;
    if t[*i] == b'-' {
        *i += 1;
    }
    while *i < t.len() && (t[*i].is_ascii_digit() || t[*i] == b'.') {
        *i += 1;
    }
    let raw = std::str::from_utf8(&t[start..*i]).unwrap_or("0");
    Json::Num(raw.parse::<f64>().unwrap_or(0.0))
}

fn field<'a>(obj: &'a Json, key: &str) -> Option<&'a Json> {
    match obj {
        Json::Obj(pairs) => pairs.iter().find(|(k, _)| k == key).map(|(_, v)| v),
        _ => None,
    }
}

fn json_str(obj: &Json, key: &str) -> String {
    match field(obj, key) {
        Some(Json::Str(s)) => s.clone(),
        _ => String::new(),
    }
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

fn passage_allowed(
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

fn unique_terms(terms: &[String]) -> Vec<String> {
    let mut ordered = Vec::new();
    let mut seen = HashSet::new();
    for term in terms {
        if seen.insert(term.clone()) {
            ordered.push(term.clone());
        }
    }
    ordered
}

fn term_positions(tokens: &[String]) -> HashMap<String, Vec<i32>> {
    let mut positions: HashMap<String, Vec<i32>> = HashMap::new();
    for (index, token) in tokens.iter().enumerate() {
        positions.entry(token.clone()).or_default().push(index as i32);
    }
    positions
}

fn tightest_span(positions: &HashMap<String, Vec<i32>>, terms: &[String]) -> Option<(i32, i32)> {
    let needed: Vec<String> = unique_terms(terms)
        .into_iter()
        .filter(|term| positions.get(term).map(|v| !v.is_empty()).unwrap_or(false))
        .collect();
    if needed.is_empty() {
        return None;
    }
    let lists: Vec<&Vec<i32>> = needed.iter().map(|term| positions.get(term).unwrap()).collect();
    let mut pointers = vec![0usize; lists.len()];
    let mut current: Vec<i32> = lists.iter().map(|items| items[0]).collect();
    let mut best: Option<(i32, i32, i32)> = None;
    loop {
        let mut start_at = 0usize;
        let mut end_at = 0usize;
        for k in 1..current.len() {
            if current[k] < current[start_at] {
                start_at = k;
            }
            if current[k] > current[end_at] {
                end_at = k;
            }
        }
        let start = current[start_at];
        let end = current[end_at];
        let width = end - start;
        let better = match best {
            None => true,
            Some((bw, bs, _)) => width < bw || (width == bw && start < bs),
        };
        if better {
            best = Some((width, start, end));
        }
        pointers[start_at] += 1;
        if pointers[start_at] >= lists[start_at].len() {
            break;
        }
        current[start_at] = lists[start_at][pointers[start_at]];
    }
    best.map(|(_, start, end)| (start, end))
}

fn covers_window(
    span: Option<(i32, i32)>,
    terms: &[String],
    positions: &HashMap<String, Vec<i32>>,
    window: i32,
) -> bool {
    let needed = unique_terms(terms);
    if needed.is_empty() || span.is_none() {
        return false;
    }
    if needed
        .iter()
        .any(|term| positions.get(term).map(|v| v.is_empty()).unwrap_or(true))
    {
        return false;
    }
    let (start, end) = span.unwrap();
    (end - start + 1) <= window
}

fn term_confidence(query_terms: &[String], snippet: &str) -> f64 {
    let needed = unique_terms(query_terms);
    if needed.is_empty() {
        return 0.0;
    }
    let present: HashSet<String> = tokenize(snippet).into_iter().collect();
    let found = needed.iter().filter(|term| present.contains(*term)).count();
    found as f64 / needed.len() as f64
}

fn bm25_idf(n_docs: f64, df: f64) -> f64 {
    (1.0 + (n_docs - df + 0.5) / (df + 0.5)).ln()
}

const BIGRAM_BOOST: f64 = 0.35;

fn phrase_bigram_boost(query_terms: &[String], tokens: &[String]) -> f64 {
    if query_terms.len() < 2 || tokens.len() < 2 {
        return 0.0;
    }
    let mut wanted: HashSet<(String, String)> = HashSet::new();
    for index in 0..query_terms.len() - 1 {
        wanted.insert((query_terms[index].clone(), query_terms[index + 1].clone()));
    }
    let mut matches = 0usize;
    for index in 0..tokens.len() - 1 {
        if wanted.contains(&(tokens[index].clone(), tokens[index + 1].clone())) {
            matches += 1;
        }
    }
    BIGRAM_BOOST * matches as f64
}

fn bm25_score(
    query_terms: &[String],
    tokens: &[String],
    n_docs: f64,
    avgdl: f64,
    df: &HashMap<String, i32>,
) -> f64 {
    if query_terms.is_empty() || tokens.is_empty() || n_docs <= 0.0 || avgdl <= 0.0 {
        return 0.0;
    }
    let mut counts: HashMap<String, i32> = HashMap::new();
    for tok in tokens {
        *counts.entry(tok.clone()).or_insert(0) += 1;
    }
    let dl = tokens.len() as f64;
    let mut score = 0.0;
    for term in unique_terms(query_terms) {
        let tf = *counts.get(&term).unwrap_or(&0);
        if tf == 0 {
            continue;
        }
        let freq = *df.get(&term).unwrap_or(&0) as f64;
        let idf = bm25_idf(n_docs, freq);
        let denom = tf as f64 + 1.2 * (1.0 - 0.75 + 0.75 * dl / avgdl);
        score += idf * (tf as f64 * 2.2) / denom;
    }
    score
}

fn apply_min_confidence(mut hits: Vec<Hit>, min: Option<f64>) -> Vec<Hit> {
    if let Some(threshold) = min {
        hits.retain(|hit| hit.confidence >= threshold);
    }
    hits
}

fn retrieve(
    query: &str,
    passages: &[Passage],
    top_k: usize,
    window: Option<i32>,
    record_type: &str,
    date_from: &str,
    date_to: &str,
    catalog: &HashMap<String, CatalogRow>,
    min_confidence: Option<f64>,
    phrase_boost: bool,
) -> Vec<Hit> {
    let query_terms = tokenize(query);
    let pool: Vec<Passage> = passages
        .iter()
        .filter(|p| passage_allowed(p, catalog, record_type, date_from, date_to))
        .cloned()
        .collect();
    let n_docs = pool.len() as f64;
    let mut total_len = 0usize;
    let mut df: HashMap<String, i32> = HashMap::new();
    for passage in &pool {
        let tokens = tokenize(&passage.text);
        total_len += tokens.len();
        let seen: HashSet<String> = tokens.into_iter().collect();
        for term in seen {
            *df.entry(term).or_insert(0) += 1;
        }
    }
    let avgdl = if pool.is_empty() { 0.0 } else { total_len as f64 / n_docs };
    let mut hits = Vec::new();
    for passage in &pool {
        let tokens = tokenize(&passage.text);
        let positions = term_positions(&tokens);
        let span = tightest_span(&positions, &query_terms);
        if let Some(w) = window {
            if !covers_window(span, &query_terms, &positions, w) {
                continue;
            }
        }
        let mut score = bm25_score(&query_terms, &tokens, n_docs, avgdl, &df);
        if phrase_boost {
            score += phrase_bigram_boost(&query_terms, &tokens);
        }
        if score <= 0.0 {
            continue;
        }
        let (span_start, span_end, has_span) = match span {
            Some((s, e)) => (s, e, true),
            None => (0, 0, false),
        };
        hits.push(Hit {
            doc_id: passage.doc_id.clone(),
            passage_index: passage.index,
            score,
            snippet: passage.text.clone(),
            span_start,
            span_end,
            has_span,
            confidence: term_confidence(&query_terms, &passage.text),
        });
    }
    hits.sort_by(|a, b| {
        b.score
            .partial_cmp(&a.score)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then(a.doc_id.cmp(&b.doc_id))
            .then(a.passage_index.cmp(&b.passage_index))
    });
    hits.truncate(top_k);
    apply_min_confidence(hits, min_confidence)
}

fn miss_reason(
    query: &str,
    passages: &[Passage],
    catalog: &HashMap<String, CatalogRow>,
    window: Option<i32>,
    record_type: &str,
    date_from: &str,
    date_to: &str,
    min_confidence: Option<f64>,
    phrase_boost: bool,
) -> String {
    if !retrieve(
        query,
        passages,
        1,
        window,
        record_type,
        date_from,
        date_to,
        catalog,
        min_confidence,
        phrase_boost,
    )
    .is_empty()
    {
        return String::new();
    }
    if min_confidence.is_some()
        && !retrieve(
            query,
            passages,
            1,
            window,
            record_type,
            date_from,
            date_to,
            catalog,
            None,
            phrase_boost,
        )
        .is_empty()
    {
        return "low confidence".to_string();
    }
    let mut pool: Vec<Passage> = passages.to_vec();
    if !record_type.is_empty() {
        pool.retain(|p| passage_allowed(p, catalog, record_type, "", ""));
        if pool.is_empty() {
            return "no type match".to_string();
        }
    }
    if !date_from.is_empty() || !date_to.is_empty() {
        pool.retain(|p| passage_allowed(p, catalog, "", date_from, date_to));
        if pool.is_empty() {
            return "out of range".to_string();
        }
    }
    "no term hit".to_string()
}

fn collapse_ws(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn citation(hit: &Hit) -> String {
    if hit.has_span {
        format!("{}#{}:{}-{}", hit.doc_id, hit.passage_index, hit.span_start, hit.span_end)
    } else {
        format!("{}#{}", hit.doc_id, hit.passage_index)
    }
}

fn highlight_terms(text: &str, terms: &HashSet<String>) -> String {
    let mut out = String::new();
    let mut cur = String::new();
    for c in text.chars().chain(std::iter::once('\0')) {
        if c.is_ascii_alphanumeric() {
            cur.push(c);
            continue;
        }
        if !cur.is_empty() {
            if terms.contains(&cur.to_ascii_lowercase()) {
                out.push_str("**");
                out.push_str(&cur);
                out.push_str("**");
            } else {
                out.push_str(&cur);
            }
            cur.clear();
        }
        if c != '\0' {
            out.push(c);
        }
    }
    out
}

fn print_hit(hit: &Hit, query: &str) {
    let terms: HashSet<String> = tokenize(query).into_iter().collect();
    println!(
        "{}\tscore={:.4}\tconfidence={:.2}\t{}",
        citation(hit),
        hit.score,
        hit.confidence,
        highlight_terms(&collapse_ws(&hit.snippet), &terms)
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
        let mut hits_n = 0usize;
        let mut misses = 0usize;
        let mut conf_sum = 0.0;
        let mut weakest = String::new();
        let mut weakest_conf = 0.0;
        let mut have_weak = false;
        for row in &rows {
            let hits = retrieve(
                &row.query,
                &passages,
                args.top_k,
                row.window,
                &row.record_type,
                &row.date_from,
                &row.date_to,
                &catalog,
                args.min_confidence,
                phrase,
            );
            if !args.counts {
                println!("query\t{}", row.query);
            }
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
                    for hit in &hits {
                        print_hit(hit, &row.query);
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
                println!("missing\t{}\t{}\t{}", row.id, reason, row.query);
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
    let hits = retrieve(
        &query,
        &passages,
        args.top_k,
        args.window,
        &args.record_type,
        &args.date_from,
        &args.date_to,
        &catalog,
        args.min_confidence,
        phrase,
    );
    if !args.counts {
        println!("query\t{query}");
    }
    if hits.is_empty() {
        if args.counts {
            println!("hits\t0");
        } else {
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
        }
        std::process::exit(1);
    }
    if args.counts {
        println!("hits\t{}", hits.len());
        return;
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
    for hit in &hits {
        print_hit(hit, &query);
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
}
