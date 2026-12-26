// BM25 ranking, citations, miss reasons, and the round-3 desk helpers:
// inflection suggestions, facet counts, focused excerpts, and paging.

#pragma once

#include "text.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <vector>

static const double kK1 = 1.2;
static const double kB = 0.75;
static const double kBigramBoost = 0.35;

struct Hit {
    std::string doc_id;
    int passage_index;
    double score;
    std::string snippet;
    int span_start;
    int span_end;
    bool has_span;
    double confidence;
};

inline std::vector<std::string> unique_terms(const std::vector<std::string>& terms) {
    std::vector<std::string> ordered;
    std::unordered_set<std::string> seen;
    for (const auto& term : terms) {
        if (seen.insert(term).second) {
            ordered.push_back(term);
        }
    }
    return ordered;
}

inline std::unordered_map<std::string, std::vector<int>> term_positions(
    const std::vector<std::string>& tokens) {
    std::unordered_map<std::string, std::vector<int>> positions;
    for (int i = 0; i < static_cast<int>(tokens.size()); ++i) {
        positions[tokens[static_cast<size_t>(i)]].push_back(i);
    }
    return positions;
}

inline bool tightest_span(
    const std::unordered_map<std::string, std::vector<int>>& positions,
    const std::vector<std::string>& terms,
    int& start_out,
    int& end_out) {
    std::vector<std::string> needed;
    for (const auto& term : unique_terms(terms)) {
        auto it = positions.find(term);
        if (it != positions.end() && !it->second.empty()) {
            needed.push_back(term);
        }
    }
    if (needed.empty()) {
        return false;
    }
    std::vector<const std::vector<int>*> lists;
    for (const auto& term : needed) {
        lists.push_back(&positions.at(term));
    }
    std::vector<int> pointers(lists.size(), 0);
    std::vector<int> current;
    for (const auto* items : lists) {
        current.push_back((*items)[0]);
    }
    int best_width = -1;
    int best_start = 0;
    int best_end = 0;
    while (true) {
        int start_at = 0;
        int end_at = 0;
        for (int k = 1; k < static_cast<int>(current.size()); ++k) {
            if (current[static_cast<size_t>(k)] < current[static_cast<size_t>(start_at)]) {
                start_at = k;
            }
            if (current[static_cast<size_t>(k)] > current[static_cast<size_t>(end_at)]) {
                end_at = k;
            }
        }
        int start = current[static_cast<size_t>(start_at)];
        int end = current[static_cast<size_t>(end_at)];
        int width = end - start;
        if (best_width < 0 || width < best_width || (width == best_width && start < best_start)) {
            best_width = width;
            best_start = start;
            best_end = end;
        }
        pointers[static_cast<size_t>(start_at)] += 1;
        if (pointers[static_cast<size_t>(start_at)] >=
            static_cast<int>(lists[static_cast<size_t>(start_at)]->size())) {
            break;
        }
        current[static_cast<size_t>(start_at)] =
            (*lists[static_cast<size_t>(start_at)])
                [static_cast<size_t>(pointers[static_cast<size_t>(start_at)])];
    }
    start_out = best_start;
    end_out = best_end;
    return true;
}

inline bool covers_window(
    bool has_span,
    int start,
    int end,
    const std::vector<std::string>& terms,
    const std::unordered_map<std::string, std::vector<int>>& positions,
    int window) {
    auto needed = unique_terms(terms);
    if (needed.empty() || !has_span) {
        return false;
    }
    for (const auto& term : needed) {
        auto it = positions.find(term);
        if (it == positions.end() || it->second.empty()) {
            return false;
        }
    }
    return (end - start + 1) <= window;
}

inline double term_confidence(const std::vector<std::string>& query_terms, const std::string& snippet) {
    auto needed = unique_terms(query_terms);
    if (needed.empty()) {
        return 0.0;
    }
    auto tokens = tokenize(snippet);
    std::unordered_set<std::string> present(tokens.begin(), tokens.end());
    int found = 0;
    for (const auto& term : needed) {
        if (present.count(term)) {
            ++found;
        }
    }
    return static_cast<double>(found) / static_cast<double>(needed.size());
}

inline double bm25_idf(int n_docs, int df) {
    return std::log(1.0 + (n_docs - df + 0.5) / (df + 0.5));
}

inline double bm25_score(
    const std::vector<std::string>& query_terms,
    const std::vector<std::string>& tokens,
    int n_docs,
    double avgdl,
    const std::unordered_map<std::string, int>& df) {
    if (query_terms.empty() || tokens.empty() || n_docs <= 0 || avgdl <= 0) {
        return 0.0;
    }
    std::unordered_map<std::string, int> counts;
    for (const auto& tok : tokens) {
        counts[tok] += 1;
    }
    double dl = static_cast<double>(tokens.size());
    double score = 0.0;
    for (const auto& term : unique_terms(query_terms)) {
        int tf = counts[term];
        if (tf == 0) {
            continue;
        }
        auto it = df.find(term);
        int freq = it == df.end() ? 0 : it->second;
        double idf = bm25_idf(n_docs, freq);
        double denom = tf + kK1 * (1.0 - kB + kB * dl / avgdl);
        score += idf * (tf * (kK1 + 1.0)) / denom;
    }
    return score;
}

inline double phrase_bigram_boost(
    const std::vector<std::string>& query_terms, const std::vector<std::string>& tokens) {
    if (query_terms.size() < 2 || tokens.size() < 2) {
        return 0.0;
    }
    std::unordered_set<std::string> wanted;
    for (size_t i = 0; i + 1 < query_terms.size(); ++i) {
        wanted.insert(query_terms[i] + '\x1f' + query_terms[i + 1]);
    }
    int matches = 0;
    for (size_t i = 0; i + 1 < tokens.size(); ++i) {
        if (wanted.count(tokens[i] + '\x1f' + tokens[i + 1])) {
            ++matches;
        }
    }
    return kBigramBoost * static_cast<double>(matches);
}

inline std::vector<Hit> filter_min_confidence(
    std::vector<Hit> hits, bool has_min, double min_conf) {
    if (!has_min) {
        return hits;
    }
    std::vector<Hit> kept;
    for (const auto& hit : hits) {
        if (hit.confidence >= min_conf) {
            kept.push_back(hit);
        }
    }
    return kept;
}

// top_k < 0 keeps the full ranked list.
inline std::vector<Hit> retrieve(
    const std::string& query,
    const std::vector<Passage>& passages,
    int top_k,
    bool has_window,
    int window,
    const std::string& record_type,
    const std::string& date_from,
    const std::string& date_to,
    const std::unordered_map<std::string, CatalogRow>& catalog,
    bool has_min_confidence = false,
    double min_confidence = 0.0,
    bool phrase_boost = true) {
    auto query_terms = tokenize(query);
    std::vector<Passage> pool;
    for (const auto& passage : passages) {
        if (passage_allowed(passage, catalog, record_type, date_from, date_to)) {
            pool.push_back(passage);
        }
    }
    int n_docs = static_cast<int>(pool.size());
    int total_len = 0;
    std::unordered_map<std::string, int> df;
    for (const auto& passage : pool) {
        auto tokens = tokenize(passage.text);
        total_len += static_cast<int>(tokens.size());
        std::unordered_set<std::string> seen(tokens.begin(), tokens.end());
        for (const auto& term : seen) {
            df[term] += 1;
        }
    }
    double avgdl = n_docs ? static_cast<double>(total_len) / n_docs : 0.0;
    std::vector<Hit> hits;
    for (const auto& passage : pool) {
        auto tokens = tokenize(passage.text);
        auto positions = term_positions(tokens);
        int start = 0;
        int end = 0;
        bool has_span = tightest_span(positions, query_terms, start, end);
        if (has_window && !covers_window(has_span, start, end, query_terms, positions, window)) {
            continue;
        }
        double score = bm25_score(query_terms, tokens, n_docs, avgdl, df);
        if (phrase_boost) {
            score += phrase_bigram_boost(query_terms, tokens);
        }
        if (score <= 0) {
            continue;
        }
        Hit hit;
        hit.doc_id = passage.doc_id;
        hit.passage_index = passage.index;
        hit.score = score;
        hit.snippet = passage.text;
        hit.has_span = has_span;
        hit.span_start = start;
        hit.span_end = end;
        hit.confidence = term_confidence(query_terms, passage.text);
        hits.push_back(hit);
    }
    std::sort(hits.begin(), hits.end(), [](const Hit& a, const Hit& b) {
        if (a.score != b.score) {
            return a.score > b.score;
        }
        if (a.doc_id != b.doc_id) {
            return a.doc_id < b.doc_id;
        }
        return a.passage_index < b.passage_index;
    });
    if (top_k >= 0 && static_cast<int>(hits.size()) > top_k) {
        hits.resize(static_cast<size_t>(top_k));
    }
    return filter_min_confidence(std::move(hits), has_min_confidence, min_confidence);
}

inline std::string miss_reason(
    const std::string& query,
    const std::vector<Passage>& passages,
    const std::unordered_map<std::string, CatalogRow>& catalog,
    bool has_window,
    int window,
    const std::string& record_type,
    const std::string& date_from,
    const std::string& date_to,
    bool has_min_confidence,
    double min_confidence,
    bool phrase_boost) {
    auto hits = retrieve(
        query, passages, 1, has_window, window, record_type, date_from, date_to,
        catalog, has_min_confidence, min_confidence, phrase_boost);
    if (!hits.empty()) {
        return "";
    }
    if (has_min_confidence) {
        auto relaxed = retrieve(
            query, passages, 1, has_window, window, record_type, date_from, date_to,
            catalog, false, 0.0, phrase_boost);
        if (!relaxed.empty()) {
            return "low confidence";
        }
    }
    std::vector<Passage> pool = passages;
    if (!record_type.empty()) {
        std::vector<Passage> next;
        for (const auto& passage : pool) {
            if (passage_allowed(passage, catalog, record_type, "", "")) {
                next.push_back(passage);
            }
        }
        pool.swap(next);
        if (pool.empty()) {
            return "no type match";
        }
    }
    if (!date_from.empty() || !date_to.empty()) {
        std::vector<Passage> next;
        for (const auto& passage : pool) {
            if (passage_allowed(passage, catalog, "", date_from, date_to)) {
                next.push_back(passage);
            }
        }
        pool.swap(next);
        if (pool.empty()) {
            return "out of range";
        }
    }
    return "no term hit";
}

inline std::string collapse_ws(const std::string& text) {
    std::string out;
    bool gap = false;
    for (unsigned char c : text) {
        if (std::isspace(c)) {
            gap = !out.empty();
            continue;
        }
        if (gap) {
            out.push_back(' ');
            gap = false;
        }
        out.push_back(static_cast<char>(c));
    }
    return out;
}

inline std::string citation(const Hit& hit) {
    std::ostringstream out;
    out << hit.doc_id << "#" << hit.passage_index;
    if (hit.has_span) {
        out << ":" << hit.span_start << "-" << hit.span_end;
    }
    return out.str();
}

inline std::string highlight_terms(
    const std::string& text, const std::unordered_set<std::string>& terms) {
    std::string out;
    std::string cur;
    auto flush = [&]() {
        if (cur.empty()) {
            return;
        }
        std::string low = lower_ascii(cur);
        if (terms.count(low)) {
            out += "**";
            out += cur;
            out += "**";
        } else {
            out += cur;
        }
        cur.clear();
    };
    for (unsigned char c : text) {
        if (std::isalnum(c)) {
            cur.push_back(static_cast<char>(c));
        } else {
            flush();
            out.push_back(static_cast<char>(c));
        }
    }
    flush();
    return out;
}

inline void print_explain(
    const std::vector<std::string>& query_terms,
    const std::vector<std::string>& tokens,
    int n_docs,
    double avgdl,
    const std::unordered_map<std::string, int>& df,
    bool phrase_boost) {
    std::unordered_map<std::string, int> counts;
    for (const auto& tok : tokens) {
        counts[tok] += 1;
    }
    double dl = static_cast<double>(tokens.size());
    std::cout.setf(std::ios::fixed);
    for (const auto& term : unique_terms(query_terms)) {
        int tf = counts[term];
        if (tf == 0) {
            continue;
        }
        auto it = df.find(term);
        int freq = it == df.end() ? 0 : it->second;
        double idf = bm25_idf(n_docs, freq);
        double denom = tf + kK1 * (1.0 - kB + kB * dl / avgdl);
        double contrib = idf * (tf * (kK1 + 1.0)) / denom;
        std::cout << "explain\t" << term << "\tidf=";
        std::cout.precision(4);
        std::cout << idf << "\ttf=" << tf << "\tcontrib=" << contrib << "\n";
    }
    if (phrase_boost) {
        double boost = phrase_bigram_boost(query_terms, tokens);
        if (boost > 0) {
            std::cout << "explain\tphrase_boost\tcontrib=";
            std::cout.precision(4);
            std::cout << boost << "\n";
        }
    }
}

// Word offsets in a collapsed snippet, [A-Za-z0-9]+ like the Python regex.
inline std::vector<std::pair<size_t, size_t>> word_spans(const std::string& text) {
    std::vector<std::pair<size_t, size_t>> out;
    size_t i = 0;
    while (i < text.size()) {
        if (std::isalnum(static_cast<unsigned char>(text[i]))) {
            size_t start = i;
            while (i < text.size() && std::isalnum(static_cast<unsigned char>(text[i]))) {
                ++i;
            }
            out.push_back({start, i});
        } else {
            ++i;
        }
    }
    return out;
}

inline std::string excerpt(const std::string& snippet, const std::string& query, int context) {
    std::string text = collapse_ws(snippet);
    if (context < 0 || text.empty()) {
        return text;
    }
    auto matches = word_spans(text);
    if (matches.empty()) {
        return text;
    }
    std::vector<std::string> words;
    words.reserve(matches.size());
    for (const auto& span : matches) {
        words.push_back(lower_ascii(text.substr(span.first, span.second - span.first)));
    }
    auto positions = term_positions(words);
    int start = 0;
    int end = 0;
    if (!tightest_span(positions, tokenize(query), start, end)) {
        return text;
    }
    int first = std::max(start - context, 0);
    int last = std::min(end + context, static_cast<int>(matches.size()) - 1);
    size_t begin = matches[static_cast<size_t>(first)].first;
    size_t finish = last < static_cast<int>(matches.size()) - 1
                        ? matches[static_cast<size_t>(last)].second
                        : text.size();
    std::string out = trim_copy(text.substr(begin, finish - begin));
    const std::string dots = "\xE2\x80\xA6";
    if (first > 0) {
        out = dots + " " + out;
    }
    if (last < static_cast<int>(matches.size()) - 1) {
        out = out + " " + dots;
    }
    return out;
}

inline void print_hit(const Hit& hit, const std::string& query, int context) {
    auto terms_vec = tokenize(query);
    std::unordered_set<std::string> terms(terms_vec.begin(), terms_vec.end());
    std::string body = collapse_ws(hit.snippet);
    if (context >= 0) {
        body = excerpt(body, query, context);
    }
    std::cout << citation(hit) << "\tscore=";
    std::cout.setf(std::ios::fixed);
    std::cout.precision(4);
    std::cout << hit.score << "\tconfidence=";
    std::cout.precision(2);
    std::cout << hit.confidence << "\t" << highlight_terms(body, terms) << "\n";
}

inline std::unordered_map<std::string, int> corpus_df(const std::vector<Passage>& passages) {
    std::unordered_map<std::string, int> df;
    for (const auto& passage : passages) {
        auto tokens = tokenize(passage.text);
        std::unordered_set<std::string> seen(tokens.begin(), tokens.end());
        for (const auto& term : seen) {
            df[term] += 1;
        }
    }
    return df;
}

using SuggestRows = std::vector<std::pair<std::string, std::vector<std::string>>>;

inline SuggestRows suggest_terms(
    const std::string& query, const std::unordered_map<std::string, int>& df) {
    SuggestRows rows;
    for (const auto& term : tokenize(query)) {
        if (df.count(term)) {
            continue;
        }
        int max_dist = term.size() >= 3 ? 1 : 0;
        std::vector<std::tuple<int, int, int, std::string>> keyed;
        for (const auto& entry : df) {
            const std::string& word = entry.first;
            if (word == term) {
                continue;
            }
            bool is_prefix = term.size() >= 3 && word.rfind(term, 0) == 0;
            int dist = edit_distance(term, word, max_dist);
            if (!is_prefix && dist > max_dist) {
                continue;
            }
            if (dist > 2) {
                continue;
            }
            keyed.push_back(std::make_tuple(is_prefix ? 0 : 1, dist, -entry.second, word));
        }
        std::sort(keyed.begin(), keyed.end());
        std::vector<std::string> picks;
        for (const auto& item : keyed) {
            if (picks.size() >= 2) {
                break;
            }
            picks.push_back(std::get<3>(item));
        }
        if (!picks.empty()) {
            rows.push_back({term, picks});
        }
    }
    return rows;
}

inline void print_suggest_lines(const SuggestRows& rows) {
    for (const auto& row : rows) {
        std::cout << "suggest\t" << row.first << "\t";
        for (size_t i = 0; i < row.second.size(); ++i) {
            if (i) {
                std::cout << "|";
            }
            std::cout << row.second[i];
        }
        std::cout << "\n";
    }
}

inline void print_facets(
    const std::vector<Hit>& hits, const std::unordered_map<std::string, CatalogRow>& catalog) {
    std::map<std::string, int> types;
    std::map<std::string, int> years;
    for (const auto& hit : hits) {
        auto it = catalog.find(hit.doc_id);
        std::string kind = "unknown";
        std::string year = "unknown";
        if (it != catalog.end()) {
            if (!it->second.record_type.empty()) {
                kind = it->second.record_type;
            }
            if (it->second.date.size() >= 4) {
                year = it->second.date.substr(0, 4);
            }
        }
        types[kind] += 1;
        years[year] += 1;
    }
    auto emit = [](const char* name, const std::map<std::string, int>& counts) {
        std::vector<std::pair<std::string, int>> rows(counts.begin(), counts.end());
        std::sort(rows.begin(), rows.end(), [](const auto& a, const auto& b) {
            if (a.second != b.second) {
                return a.second > b.second;
            }
            return a.first < b.first;
        });
        for (const auto& row : rows) {
            std::cout << "facet\t" << name << "\t" << row.first << "\t" << row.second << "\n";
        }
    };
    emit("record_type", types);
    emit("year", years);
}

inline std::pair<std::vector<Hit>, std::string> page_slice(
    const std::vector<Hit>& hits, bool use_page, int page, bool use_size, int page_size, int top_k) {
    int size = use_size ? page_size : std::max(top_k, 1);
    size = std::max(size, 1);
    int number = use_page ? page : 1;
    number = std::max(number, 1);
    int total = static_cast<int>(hits.size());
    int pages = total ? (total + size - 1) / size : 0;
    int from = (number - 1) * size;
    std::vector<Hit> shown;
    for (int i = from; i < from + size && i < total; ++i) {
        if (i >= 0) {
            shown.push_back(hits[static_cast<size_t>(i)]);
        }
    }
    std::ostringstream line;
    line << "page\t" << number << "/" << pages << "\tsize=" << size << "\tshown=" << shown.size()
         << "\ttotal=" << total;
    return {shown, line.str()};
}
