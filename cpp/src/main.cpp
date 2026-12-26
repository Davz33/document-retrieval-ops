// CLI for the retrieval loop. Ranking and helpers live in retrieval.hpp.

#include "retrieval.hpp"

#include <cmath>
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>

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
    bool suggest = false;
    bool facets = false;
    int context = -1;
    bool has_page = false;
    int page = 1;
    bool has_page_size = false;
    int page_size = 0;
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
        } else if (a == "--suggest") {
            args.suggest = true;
        } else if (a == "--facets") {
            args.facets = true;
        } else if (a == "--context") {
            args.context = std::stoi(need("--context"));
        } else if (a == "--page") {
            args.has_page = true;
            args.page = std::stoi(need("--page"));
        } else if (a == "--page-size") {
            args.has_page_size = true;
            args.page_size = std::stoi(need("--page-size"));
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

static void print_hits_for(
    const std::string& query,
    const std::vector<Hit>& hits,
    const std::vector<Passage>& passages,
    const std::unordered_map<std::string, CatalogRow>& catalog,
    const Args& args,
    bool phrase) {
    auto query_terms = tokenize(query);
    std::vector<Passage> pool;
    for (const auto& passage : passages) {
        if (passage_allowed(passage, catalog, args.record_type, args.date_from, args.date_to)) {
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
        print_hit(hit, query, args.context);
        if (args.explain) {
            print_explain(query_terms, tokenize(hit.snippet), n_docs, avgdl, df, phrase);
        }
    }
}

static void print_extras(
    const std::string& query,
    const std::vector<Hit>& hits,
    const std::unordered_map<std::string, CatalogRow>& catalog,
    const std::unordered_map<std::string, int>& vocab,
    const Args& args) {
    if (args.suggest) {
        print_suggest_lines(suggest_terms(query, vocab));
    }
    if (args.facets) {
        print_facets(hits, catalog);
    }
}

static int run_batch(
    const Args& args,
    bool phrase,
    const std::vector<Passage>& passages,
    const std::unordered_map<std::string, CatalogRow>& catalog) {
    auto rows = load_queries(args.queries);
    auto vocab = corpus_df(passages);
    int hits_n = 0;
    int misses = 0;
    double conf_sum = 0;
    std::string weakest;
    double weakest_conf = 0;
    bool have_weak = false;
    bool use_pages = args.has_page || args.has_page_size;
    int top_k = static_cast<int>(passages.size()) > 0 ? static_cast<int>(passages.size()) : 1;
    for (const auto& row : rows) {
        auto hits = retrieve(
            row.query, passages, top_k, row.has_window, row.window, row.record_type,
            row.date_from, row.date_to, catalog, args.has_min_confidence,
            args.min_confidence, phrase);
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
                std::vector<Hit> shown;
                bool has_line = false;
                std::string line;
                if (use_pages) {
                    auto sliced = page_slice(
                        hits, args.has_page, args.page, args.has_page_size, args.page_size,
                        args.top_k);
                    shown = sliced.first;
                    line = sliced.second;
                    has_line = true;
                } else {
                    for (int i = 0; i < args.top_k && i < static_cast<int>(hits.size()); ++i) {
                        shown.push_back(hits[static_cast<size_t>(i)]);
                    }
                }
                if (has_line) {
                    std::cout << line << "\n";
                } else {
                    std::cout << "query\t" << row.query << "\n";
                }
                print_hits_for(row.query, shown, passages, catalog, args, phrase);
                print_extras(row.query, hits, catalog, vocab, args);
            }
            continue;
        }
        ++misses;
        if (!args.counts) {
            std::string reason = miss_reason(
                row.query, passages, catalog, row.has_window, row.window, row.record_type,
                row.date_from, row.date_to, args.has_min_confidence, args.min_confidence,
                phrase);
            if (!use_pages) {
                std::cout << "query\t" << row.query << "\n";
            }
            std::cout << "missing\t" << row.id << "\t" << reason << "\t" << row.query << "\n";
            if (args.suggest) {
                print_suggest_lines(suggest_terms(row.query, vocab));
            }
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

int main(int argc, char** argv) {
    try {
        Args args = parse_args(argc, argv);
        const bool phrase = !args.no_phrase_boost;
        auto passages = ingest_corpus(args.corpus);
        auto catalog = load_catalog(args.catalog);
        if (args.batch) {
            return run_batch(args, phrase, passages, catalog);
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
        bool use_pages = args.has_page || args.has_page_size;
        int top_k = use_pages ? static_cast<int>(passages.size()) : args.top_k;
        auto hits = retrieve(
            query, passages, top_k, args.has_window, args.window, args.record_type,
            args.date_from, args.date_to, catalog, args.has_min_confidence,
            args.min_confidence, phrase);
        std::vector<Hit> shown;
        bool has_line = false;
        std::string line;
        if (use_pages) {
            auto sliced = page_slice(
                hits, args.has_page, args.page, args.has_page_size, args.page_size, args.top_k);
            shown = sliced.first;
            line = sliced.second;
            has_line = true;
        }
        if (hits.empty()) {
            if (args.counts) {
                std::cout << "hits\t0\n";
            } else {
                if (has_line) {
                    std::cout << line << "\n";
                } else {
                    std::cout << "query\t" << query << "\n";
                }
                std::string reason = miss_reason(
                    query, passages, catalog, args.has_window, args.window, args.record_type,
                    args.date_from, args.date_to, args.has_min_confidence, args.min_confidence,
                    phrase);
                std::cout << "missing\tad-hoc\t" << reason << "\t" << query << "\n";
                if (args.suggest) {
                    print_suggest_lines(suggest_terms(query, corpus_df(passages)));
                }
            }
            return 1;
        }
        if (!use_pages) {
            for (int i = 0; i < args.top_k && i < static_cast<int>(hits.size()); ++i) {
                shown.push_back(hits[static_cast<size_t>(i)]);
            }
        }
        if (args.counts) {
            std::cout << "hits\t" << shown.size() << "\n";
            return 0;
        }
        if (has_line) {
            std::cout << line << "\n";
        } else {
            std::cout << "query\t" << query << "\n";
        }
        print_hits_for(query, shown, passages, catalog, args, phrase);
        print_extras(query, hits, catalog, corpus_df(passages), args);
        return shown.empty() ? 1 : 0;
    } catch (const std::exception& ex) {
        std::cerr << ex.what() << "\n";
        return 2;
    }
}
