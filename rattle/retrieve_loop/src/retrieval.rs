// BM25 ranking, spans, citations, and miss reasons.

use std::collections::{HashMap, HashSet};

use super::{passage_allowed, tokenize, CatalogRow, Hit, Passage};

const K1: f64 = 1.2;
const B: f64 = 0.75;
const BIGRAM_BOOST: f64 = 0.35;

pub fn unique_terms(terms: &[String]) -> Vec<String> {
    let mut ordered = Vec::new();
    let mut seen = HashSet::new();
    for term in terms {
        if seen.insert(term.clone()) {
            ordered.push(term.clone());
        }
    }
    ordered
}

pub fn term_positions(tokens: &[String]) -> HashMap<String, Vec<i32>> {
    let mut positions: HashMap<String, Vec<i32>> = HashMap::new();
    for (index, token) in tokens.iter().enumerate() {
        positions.entry(token.clone()).or_default().push(index as i32);
    }
    positions
}

pub fn tightest_span(positions: &HashMap<String, Vec<i32>>, terms: &[String]) -> Option<(i32, i32)> {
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

pub fn covers_window(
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

pub fn term_confidence(query_terms: &[String], snippet: &str) -> f64 {
    let needed = unique_terms(query_terms);
    if needed.is_empty() {
        return 0.0;
    }
    let present: HashSet<String> = tokenize(snippet).into_iter().collect();
    let found = needed.iter().filter(|term| present.contains(*term)).count();
    found as f64 / needed.len() as f64
}

pub fn bm25_idf(n_docs: f64, df: f64) -> f64 {
    (1.0 + (n_docs - df + 0.5) / (df + 0.5)).ln()
}

pub fn phrase_bigram_boost(query_terms: &[String], tokens: &[String]) -> f64 {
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

pub fn bm25_score(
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
        let denom = tf as f64 + K1 * (1.0 - B + B * dl / avgdl);
        score += idf * (tf as f64 * (K1 + 1.0)) / denom;
    }
    score
}

pub fn apply_min_confidence(mut hits: Vec<Hit>, min: Option<f64>) -> Vec<Hit> {
    if let Some(threshold) = min {
        hits.retain(|hit| hit.confidence >= threshold);
    }
    hits
}

pub fn retrieve(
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

pub fn miss_reason(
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

pub fn collapse_ws(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

pub fn citation(hit: &Hit) -> String {
    if hit.has_span {
        format!("{}#{}:{}-{}", hit.doc_id, hit.passage_index, hit.span_start, hit.span_end)
    } else {
        format!("{}#{}", hit.doc_id, hit.passage_index)
    }
}

pub fn highlight_terms(text: &str, terms: &HashSet<String>) -> String {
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
