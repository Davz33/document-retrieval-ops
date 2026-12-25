// Same retrieval path as the Python kit: ingest text files, filter by
// catalog type and date, score with BM25, and print a citation.

#include "json.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace fs = std::filesystem;

static const double kK1 = 1.2;
static const double kB = 0.75;
static const double kBigramBoost = 0.35;

static const std::unordered_set<std::string> kStop = {
    "a", "an", "and", "are", "for", "how", "in", "is", "of", "on", "or", "the", "to"};

struct Passage {
    std::string doc_id;
    int index;
    std::string text;
};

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

struct QueryRow {
    std::string id, query, record_type, date_from, date_to;
    bool golden;
    bool has_window;
    int window;
};

struct CatalogRow {
    std::string record_type;
    std::string date;
};

static std::string read_file(const fs::path& path) {
    std::ifstream in(path);
    if (!in) {
        throw std::runtime_error("cannot open " + path.string());
    }
    std::ostringstream buf;
    buf << in.rdbuf();
    return buf.str();
}

static std::string lower_ascii(std::string text) {
    for (char& c : text) {
        if (c >= 'A' && c <= 'Z') {
            c = static_cast<char>(c - 'A' + 'a');
        }
    }
    return text;
}

static std::vector<std::string> tokenize(const std::string& text) {
    std::string low = lower_ascii(text);
    std::vector<std::string> out;
    std::string cur;
    for (unsigned char c : low) {
        if (std::isalnum(c)) {
            cur.push_back(static_cast<char>(c));
        } else if (!cur.empty()) {
            if (!kStop.count(cur)) {
                out.push_back(cur);
            }
            cur.clear();
        }
    }
    if (!cur.empty() && !kStop.count(cur)) {
        out.push_back(cur);
    }
    return out;
}

static std::string trim_copy(const std::string& text) {
    size_t a = 0;
    while (a < text.size() && std::isspace(static_cast<unsigned char>(text[a]))) {
        ++a;
    }
    size_t b = text.size();
    while (b > a && std::isspace(static_cast<unsigned char>(text[b - 1]))) {
        --b;
    }
    return text.substr(a, b - a);
}

static std::vector<std::string> split_passages(const std::string& text) {
    std::string body = trim_copy(text);
    std::vector<std::string> chunks;
    std::string cur;
    std::istringstream in(body);
    std::string line;
    bool first = true;
    while (std::getline(in, line)) {
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        if (trim_copy(line).empty()) {
            std::string piece = trim_copy(cur);
            if (!piece.empty()) {
                chunks.push_back(piece);
            }
            cur.clear();
            first = true;
            continue;
        }
        if (!first) {
            cur.push_back('\n');
        }
        first = false;
        cur += line;
    }
    std::string piece = trim_copy(cur);
    if (!piece.empty()) {
        chunks.push_back(piece);
    }
    return chunks;
}

static std::vector<Passage> ingest_corpus(const fs::path& corpus_dir) {
    std::vector<fs::path> files;
    if (fs::is_directory(corpus_dir)) {
        for (const auto& entry : fs::directory_iterator(corpus_dir)) {
            if (entry.path().extension() == ".txt") {
                files.push_back(entry.path());
            }
        }
    }
    std::sort(files.begin(), files.end());
    std::vector<Passage> passages;
    for (const auto& path : files) {
        std::string doc_id = path.stem().string();
        auto parts = split_passages(read_file(path));
        for (int i = 0; i < static_cast<int>(parts.size()); ++i) {
            passages.push_back(Passage{doc_id, i, parts[static_cast<size_t>(i)]});
        }
    }
    return passages;
}

static std::unordered_map<std::string, CatalogRow> load_catalog(const fs::path& path) {
    std::unordered_map<std::string, CatalogRow> catalog;
    if (!fs::is_regular_file(path)) {
        return catalog;
    }
    std::string text = read_file(path);
    size_t i = 0;
    Json root = parse_value(text, i);
    const Json* docs = field(root, "documents");
    if (docs == nullptr) {
        return catalog;
    }
    for (const auto& row : docs->a) {
        catalog[json_str(row, "doc_id")] = CatalogRow{json_str(row, "record_type"), json_str(row, "date")};
    }
    return catalog;
}

static std::vector<QueryRow> load_queries(const fs::path& path) {
    std::vector<QueryRow> rows;
    std::string text = read_file(path);
    size_t i = 0;
    Json root = parse_value(text, i);
    const Json* queries = field(root, "queries");
    if (queries == nullptr) {
        return rows;
    }
    for (const auto& row : queries->a) {
        QueryRow q;
        q.id = json_str(row, "id");
        q.query = json_str(row, "query");
        const Json* golden = field(row, "golden");
        q.golden = golden != nullptr && golden->kind == Json::BOOL && golden->b;
        const Json* window = field(row, "window");
        q.has_window = window != nullptr && window->kind == Json::NUM;
        q.window = q.has_window ? static_cast<int>(window->n) : 0;
        q.record_type = json_str(row, "record_type");
        q.date_from = json_str(row, "date_from");
        q.date_to = json_str(row, "date_to");
        rows.push_back(q);
    }
    return rows;
}

static bool passage_allowed(
    const Passage& passage,
    const std::unordered_map<std::string, CatalogRow>& catalog,
    const std::string& record_type,
    const std::string& date_from,
    const std::string& date_to) {
    if (record_type.empty() && date_from.empty() && date_to.empty()) {
        return true;
    }
    auto it = catalog.find(passage.doc_id);
    if (it == catalog.end()) {
        return false;
    }
    if (!record_type.empty() && it->second.record_type != record_type) {
        return false;
    }
    if (!date_from.empty() && it->second.date < date_from) {
        return false;
    }
    if (!date_to.empty() && it->second.date > date_to) {
        return false;
    }
    return true;
}

static std::vector<std::string> unique_terms(const std::vector<std::string>& terms) {
    std::vector<std::string> ordered;
    std::unordered_set<std::string> seen;
    for (const auto& term : terms) {
        if (seen.insert(term).second) {
            ordered.push_back(term);
        }
    }
    return ordered;
}

static std::unordered_map<std::string, std::vector<int>> term_positions(const std::vector<std::string>& tokens) {
    std::unordered_map<std::string, std::vector<int>> positions;
    for (int i = 0; i < static_cast<int>(tokens.size()); ++i) {
        positions[tokens[static_cast<size_t>(i)]].push_back(i);
    }
    return positions;
}

static bool tightest_span(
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
        if (pointers[static_cast<size_t>(start_at)] >= static_cast<int>(lists[static_cast<size_t>(start_at)]->size())) {
            break;
        }
        current[static_cast<size_t>(start_at)] =
            (*lists[static_cast<size_t>(start_at)])[static_cast<size_t>(pointers[static_cast<size_t>(start_at)])];
    }
    start_out = best_start;
    end_out = best_end;
    return true;
}

static bool covers_window(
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

static double term_confidence(const std::vector<std::string>& query_terms, const std::string& snippet) {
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

static double bm25_idf(int n_docs, int df) {
    return std::log(1.0 + (n_docs - df + 0.5) / (df + 0.5));
}

static double bm25_score(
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

static double phrase_bigram_boost(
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

static void print_explain(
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
        std::cout.setf(std::ios::fixed);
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

static std::vector<Hit> filter_min_confidence(std::vector<Hit> hits, bool has_min, double min_conf) {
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

static std::vector<Hit> retrieve(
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
    if (static_cast<int>(hits.size()) > top_k) {
        hits.resize(static_cast<size_t>(top_k));
    }
    return filter_min_confidence(std::move(hits), has_min_confidence, min_confidence);
}

static std::string miss_reason(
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
        query,
        passages,
        1,
        has_window,
        window,
        record_type,
        date_from,
        date_to,
        catalog,
        has_min_confidence,
        min_confidence,
        phrase_boost);
    if (!hits.empty()) {
        return "";
    }
    if (has_min_confidence) {
        auto relaxed = retrieve(
            query,
            passages,
            1,
            has_window,
            window,
            record_type,
            date_from,
            date_to,
            catalog,
            false,
            0.0,
            phrase_boost);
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

static std::string collapse_ws(const std::string& text) {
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

static std::string citation(const Hit& hit) {
    std::ostringstream out;
    out << hit.doc_id << "#" << hit.passage_index;
    if (hit.has_span) {
        out << ":" << hit.span_start << "-" << hit.span_end;
    }
    return out.str();
}

static std::string highlight_terms(const std::string& text, const std::unordered_set<std::string>& terms) {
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

static void print_hit(const Hit& hit, const std::string& query) {
    auto terms_vec = tokenize(query);
    std::unordered_set<std::string> terms(terms_vec.begin(), terms_vec.end());
    std::cout << citation(hit) << "\tscore=";
    std::cout.setf(std::ios::fixed);
    std::cout.precision(4);
    std::cout << hit.score << "\tconfidence=";
    std::cout.precision(2);
    std::cout << hit.confidence << "\t" << highlight_terms(collapse_ws(hit.snippet), terms) << "\n";
}

struct Args {
    std::string query;
    fs::path corpus = "fixtures/corpus";
    fs::path catalog = "fixtures/catalog.json";
    fs::path queries = "fixtures/queries.json";
    int top_k = 3;
    bool has_window = false;
    int window = 0;
    std::string record_type;
    std::string date_from;
    std::string date_to;
    bool golden = false;
    bool batch = false;
    bool html = false;
    bool counts = false;
    bool has_min_confidence = false;
    double min_confidence = 0.0;
    bool no_phrase_boost = false;
    bool explain = false;
};

static Args parse_args(int argc, char** argv) {
    Args args;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto need = [&](const char* name) -> std::string {
            if (i + 1 >= argc) {
                throw std::runtime_error(std::string("missing value for ") + name);
            }
            return argv[++i];
        };
        if (a == "--corpus") {
            args.corpus = need("--corpus");
        } else if (a == "--catalog") {
            args.catalog = need("--catalog");
        } else if (a == "--queries") {
            args.queries = need("--queries");
        } else if (a == "--top-k") {
            args.top_k = std::stoi(need("--top-k"));
        } else if (a == "--window") {
            args.has_window = true;
            args.window = std::stoi(need("--window"));
        } else if (a == "--type") {
            args.record_type = need("--type");
        } else if (a == "--from") {
            args.date_from = need("--from");
        } else if (a == "--to") {
            args.date_to = need("--to");
        } else if (a == "--golden") {
            args.golden = true;
        } else if (a == "--batch") {
            args.batch = true;
        } else if (a == "--html") {
            args.html = true;
        } else if (a == "--counts") {
            args.counts = true;
        } else if (a == "--min-confidence") {
            args.has_min_confidence = true;
            args.min_confidence = std::stod(need("--min-confidence"));
        } else if (a == "--no-phrase-boost") {
            args.no_phrase_boost = true;
        } else if (a == "--explain") {
            args.explain = true;
        } else if (!a.empty() && a[0] == '-') {
            throw std::runtime_error("unknown flag " + a);
        } else if (args.query.empty()) {
            args.query = a;
        } else {
            args.query += " ";
            args.query += a;
        }
    }
    return args;
}

int main(int argc, char** argv) {
    try {
        Args args = parse_args(argc, argv);
        const bool phrase = !args.no_phrase_boost;
        auto passages = ingest_corpus(args.corpus);
        auto catalog = load_catalog(args.catalog);
        if (args.batch) {
            auto rows = load_queries(args.queries);
            int hits_n = 0;
            int misses = 0;
            double conf_sum = 0;
            std::string weakest;
            double weakest_conf = 0;
            bool have_weak = false;
            for (const auto& row : rows) {
                auto hits = retrieve(
                    row.query,
                    passages,
                    args.top_k,
                    row.has_window,
                    row.window,
                    row.record_type,
                    row.date_from,
                    row.date_to,
                    catalog,
                    args.has_min_confidence,
                    args.min_confidence,
                    phrase);
                if (!args.counts) {
                    std::cout << "query\t" << row.query << "\n";
                }
                if (!hits.empty()) {
                    ++hits_n;
                    conf_sum += hits[0].confidence;
                    if (!have_weak || hits[0].confidence < weakest_conf ||
                        (hits[0].confidence == weakest_conf && row.id < weakest)) {
                        weakest = row.id;
                        weakest_conf = hits[0].confidence;
                        have_weak = true;
                    }
                    if (!args.counts) {
                        auto query_terms = tokenize(row.query);
                        std::vector<Passage> pool;
                        for (const auto& passage : passages) {
                            if (passage_allowed(
                                    passage, catalog, row.record_type, row.date_from, row.date_to)) {
                                pool.push_back(passage);
                            }
                        }
                        int n_docs = static_cast<int>(pool.size());
                        int total_len = 0;
                        std::unordered_map<std::string, int> df;
                        for (const auto& passage : pool) {
                            auto ptoks = tokenize(passage.text);
                            total_len += static_cast<int>(ptoks.size());
                            std::unordered_set<std::string> seen(ptoks.begin(), ptoks.end());
                            for (const auto& term : seen) {
                                df[term] += 1;
                            }
                        }
                        double avgdl = n_docs ? static_cast<double>(total_len) / n_docs : 0.0;
                        for (const auto& hit : hits) {
                            print_hit(hit, row.query);
                            if (args.explain) {
                                print_explain(
                                    query_terms,
                                    tokenize(hit.snippet),
                                    n_docs,
                                    avgdl,
                                    df,
                                    phrase);
                            }
                        }
                    }
                    continue;
                }
                ++misses;
                if (!args.counts) {
                    std::string reason = miss_reason(
                        row.query,
                        passages,
                        catalog,
                        row.has_window,
                        row.window,
                        row.record_type,
                        row.date_from,
                        row.date_to,
                        args.has_min_confidence,
                        args.min_confidence,
                        phrase);
                    std::cout << "missing\t" << row.id << "\t" << reason << "\t" << row.query << "\n";
                }
            }
            double mean = hits_n ? conf_sum / hits_n : 0.0;
            std::cout << "summary\tqueries=" << rows.size() << "\thits=" << hits_n << "\tmisses=" << misses
                      << "\tmean_confidence=";
            std::cout.setf(std::ios::fixed);
            std::cout.precision(2);
            std::cout << mean << "\tweakest=" << (have_weak ? weakest : "none") << "\n";
            return misses == 0 ? 0 : 1;
        }

        std::string query = args.query;
        if (args.golden || query.empty()) {
            auto rows = load_queries(args.queries);
            for (const auto& row : rows) {
                if (row.golden) {
                    query = row.query;
                    break;
                }
            }
        }
        auto hits = retrieve(
            query,
            passages,
            args.top_k,
            args.has_window,
            args.window,
            args.record_type,
            args.date_from,
            args.date_to,
            catalog,
            args.has_min_confidence,
            args.min_confidence,
            phrase);
        if (!args.counts) {
            std::cout << "query\t" << query << "\n";
        }
        if (hits.empty()) {
            if (!args.counts) {
                std::string reason = miss_reason(
                    query,
                    passages,
                    catalog,
                    args.has_window,
                    args.window,
                    args.record_type,
                    args.date_from,
                    args.date_to,
                    args.has_min_confidence,
                    args.min_confidence,
                    phrase);
                std::cout << "missing\tad-hoc\t" << reason << "\t" << query << "\n";
            } else {
                std::cout << "hits\t0\n";
            }
            return 1;
        }
        if (args.counts) {
            std::cout << "hits\t" << hits.size() << "\n";
            return 0;
        }
        auto query_terms = tokenize(query);
        std::vector<Passage> pool;
        for (const auto& passage : passages) {
            if (passage_allowed(
                    passage, catalog, args.record_type, args.date_from, args.date_to)) {
                pool.push_back(passage);
            }
        }
        int n_docs = static_cast<int>(pool.size());
        int total_len = 0;
        std::unordered_map<std::string, int> df;
        for (const auto& passage : pool) {
            auto ptoks = tokenize(passage.text);
            total_len += static_cast<int>(ptoks.size());
            std::unordered_set<std::string> seen(ptoks.begin(), ptoks.end());
            for (const auto& term : seen) {
                df[term] += 1;
            }
        }
        double avgdl = n_docs ? static_cast<double>(total_len) / n_docs : 0.0;
        for (const auto& hit : hits) {
            print_hit(hit, query);
            if (args.explain) {
                print_explain(query_terms, tokenize(hit.snippet), n_docs, avgdl, df, phrase);
            }
        }
        return 0;
    } catch (const std::exception& ex) {
        std::cerr << ex.what() << "\n";
        return 2;
    }
}
