// Corpus loading, catalog rows, and token rules shared by the CLI.

#pragma once

#include "json.hpp"

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace fs = std::filesystem;

static const std::unordered_set<std::string> kStop = {
    "a", "an", "and", "are", "for", "how", "in", "is", "of", "on", "or", "the", "to"};

struct Passage {
    std::string doc_id;
    int index;
    std::string text;
};

struct CatalogRow {
    std::string record_type;
    std::string date;
};

struct QueryRow {
    std::string id, query, record_type, date_from, date_to;
    bool golden;
    bool has_window;
    int window;
};

inline std::string read_file(const fs::path& path) {
    std::ifstream in(path);
    if (!in) {
        throw std::runtime_error("cannot open " + path.string());
    }
    std::ostringstream buf;
    buf << in.rdbuf();
    return buf.str();
}

inline std::string lower_ascii(std::string text) {
    for (char& c : text) {
        if (c >= 'A' && c <= 'Z') {
            c = static_cast<char>(c - 'A' + 'a');
        }
    }
    return text;
}

inline std::vector<std::string> tokenize(const std::string& text) {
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

inline std::string trim_copy(const std::string& text) {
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

inline std::vector<std::string> split_passages(const std::string& text) {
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

inline std::vector<Passage> ingest_corpus(const fs::path& corpus_dir) {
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

inline std::unordered_map<std::string, CatalogRow> load_catalog(const fs::path& path) {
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
        catalog[json_str(row, "doc_id")] =
            CatalogRow{json_str(row, "record_type"), json_str(row, "date")};
    }
    return catalog;
}

inline std::vector<QueryRow> load_queries(const fs::path& path) {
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

inline bool passage_allowed(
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

inline int edit_distance(const std::string& left, const std::string& right, int limit) {
    if (left == right) {
        return 0;
    }
    int diff = static_cast<int>(left.size()) - static_cast<int>(right.size());
    if (diff < 0) {
        diff = -diff;
    }
    if (diff > limit) {
        return limit + 1;
    }
    std::vector<int> prev(right.size() + 1);
    for (size_t j = 0; j <= right.size(); ++j) {
        prev[j] = static_cast<int>(j);
    }
    for (size_t i = 1; i <= left.size(); ++i) {
        std::vector<int> cur(right.size() + 1, static_cast<int>(i));
        int row_min = static_cast<int>(i);
        for (size_t j = 1; j <= right.size(); ++j) {
            int cost = left[i - 1] == right[j - 1] ? 0 : 1;
            int val = std::min({prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost});
            cur[j] = val;
            row_min = std::min(row_min, val);
        }
        if (row_min > limit) {
            return limit + 1;
        }
        prev.swap(cur);
    }
    return prev[right.size()];
}
