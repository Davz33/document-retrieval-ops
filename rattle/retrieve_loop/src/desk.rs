// Round-3 desk helpers: suggestions, facets, focused excerpts, paging.

use std::collections::{HashMap, HashSet};

use super::retrieval::{term_positions, tightest_span};
use super::{collapse_ws, tokenize, CatalogRow, Hit, Passage};

pub fn edit_distance(left: &str, right: &str, limit: usize) -> usize {
    if left == right {
        return 0;
    }
    let lchars: Vec<char> = left.chars().collect();
    let rchars: Vec<char> = right.chars().collect();
    let diff = if lchars.len() > rchars.len() {
        lchars.len() - rchars.len()
    } else {
        rchars.len() - lchars.len()
    };
    if diff > limit {
        return limit + 1;
    }
    let mut prev: Vec<usize> = (0..=rchars.len()).collect();
    for i in 1..=lchars.len() {
        let mut cur = vec![i; rchars.len() + 1];
        let mut row_min = i;
        for j in 1..=rchars.len() {
            let cost = if lchars[i - 1] == rchars[j - 1] { 0 } else { 1 };
            let val = (prev[j] + 1).min(cur[j - 1] + 1).min(prev[j - 1] + cost);
            cur[j] = val;
            row_min = row_min.min(val);
        }
        if row_min > limit {
            return limit + 1;
        }
        prev = cur;
    }
    prev[rchars.len()]
}

pub fn corpus_df(passages: &[Passage]) -> HashMap<String, i32> {
    let mut df: HashMap<String, i32> = HashMap::new();
    for passage in passages {
        let seen: HashSet<String> = tokenize(&passage.text).into_iter().collect();
        for term in seen {
            *df.entry(term).or_insert(0) += 1;
        }
    }
    df
}

pub fn suggest_terms(query: &str, df: &HashMap<String, i32>) -> Vec<(String, Vec<String>)> {
    let mut rows: Vec<(String, Vec<String>)> = Vec::new();
    for term in tokenize(query) {
        if df.contains_key(&term) {
            continue;
        }
        let max_dist = if term.len() >= 3 { 1 } else { 0 };
        let mut keyed: Vec<(i32, usize, i32, String)> = Vec::new();
        for (word, freq) in df.iter() {
            if word == &term {
                continue;
            }
            let is_prefix = term.len() >= 3 && word.starts_with(&term);
            let dist = edit_distance(&term, word, max_dist);
            if !is_prefix && dist > max_dist {
                continue;
            }
            if dist > 2 {
                continue;
            }
            keyed.push((
                if is_prefix { 0 } else { 1 },
                dist,
                -*freq,
                word.clone(),
            ));
        }
        keyed.sort();
        let mut picks: Vec<String> = Vec::new();
        for item in keyed {
            if picks.len() >= 2 {
                break;
            }
            picks.push(item.3);
        }
        if !picks.is_empty() {
            rows.push((term, picks));
        }
    }
    rows
}

pub fn print_suggest_lines(rows: &[(String, Vec<String>)]) {
    for (term, picks) in rows {
        println!("suggest\t{}\t{}", term, picks.join("|"));
    }
}

pub fn print_facets(hits: &[Hit], catalog: &HashMap<String, CatalogRow>) {
    let mut types: HashMap<String, i32> = HashMap::new();
    let mut years: HashMap<String, i32> = HashMap::new();
    for hit in hits {
        let (kind, year) = match catalog.get(&hit.doc_id) {
            Some(meta) => {
                let k = if meta.record_type.is_empty() {
                    "unknown".to_string()
                } else {
                    meta.record_type.clone()
                };
                let y = if meta.date.len() >= 4 {
                    meta.date[..4].to_string()
                } else {
                    "unknown".to_string()
                };
                (k, y)
            }
            None => ("unknown".to_string(), "unknown".to_string()),
        };
        *types.entry(kind).or_insert(0) += 1;
        *years.entry(year).or_insert(0) += 1;
    }
    for (name, counts) in [("record_type", &types), ("year", &years)] {
        let mut rows: Vec<(&String, &i32)> = counts.iter().collect();
        rows.sort_by(|a, b| b.1.cmp(a.1).then(a.0.cmp(b.0)));
        for (value, count) in rows {
            println!("facet\t{}\t{}\t{}", name, value, count);
        }
    }
}

pub fn word_spans(text: &str) -> Vec<(usize, usize)> {
    let bytes = text.as_bytes();
    let mut out = Vec::new();
    let mut i = 0usize;
    while i < bytes.len() {
        if bytes[i].is_ascii_alphanumeric() {
            let start = i;
            while i < bytes.len() && bytes[i].is_ascii_alphanumeric() {
                i += 1;
            }
            out.push((start, i));
        } else {
            i += 1;
        }
    }
    out
}

pub fn excerpt(snippet: &str, query: &str, context: i32) -> String {
    let text = collapse_ws(snippet);
    if context < 0 || text.is_empty() {
        return text;
    }
    let matches = word_spans(&text);
    if matches.is_empty() {
        return text;
    }
    let words: Vec<String> = matches
        .iter()
        .map(|(s, e)| text[*s..*e].to_ascii_lowercase())
        .collect();
    let positions = term_positions(&words);
    let span = match tightest_span(&positions, &tokenize(query)) {
        Some(pair) => pair,
        None => return text,
    };
    let first = (span.0 - context).max(0) as usize;
    let last = (span.1 + context).min(matches.len() as i32 - 1) as usize;
    let finish = if last + 1 < matches.len() { matches[last].1 } else { text.len() };
    let mut out = text[matches[first].0..finish].trim().to_string();
    if first > 0 {
        out = format!("\u{2026} {}", out);
    }
    if last + 1 < matches.len() {
        out = format!("{} \u{2026}", out);
    }
    out
}

pub fn page_slice(
    hits: &[Hit],
    has_page: bool,
    page: i32,
    has_size: bool,
    page_size: i32,
    top_k: usize,
) -> (Vec<Hit>, String) {
    let mut size = if has_size { page_size } else { top_k as i32 };
    if size < 1 {
        size = 1;
    }
    let mut number = if has_page { page } else { 1 };
    if number < 1 {
        number = 1;
    }
    let total = hits.len() as i32;
    let pages = if total > 0 { (total + size - 1) / size } else { 0 };
    let from = (number - 1) * size;
    let mut shown: Vec<Hit> = Vec::new();
    let mut i = from;
    while i < from + size && i < total {
        if i >= 0 {
            shown.push(hits[i as usize].clone());
        }
        i += 1;
    }
    let line = format!(
        "page\t{}/{}\tsize={}\tshown={}\ttotal={}",
        number,
        pages,
        size,
        shown.len(),
        total
    );
    (shown, line)
}
