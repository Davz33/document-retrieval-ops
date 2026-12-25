// Tiny JSON reader for catalog.json and queries.json.

#pragma once

#include <cctype>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

struct Json {
    enum Kind { NUL, BOOL, NUM, STR, ARR, OBJ } kind = NUL;
    bool b = false;
    double n = 0;
    std::string s;
    std::vector<Json> a;
    std::vector<std::pair<std::string, Json>> o;
};

inline void skip_ws(const std::string& t, size_t& i) {
    while (i < t.size() && std::isspace(static_cast<unsigned char>(t[i]))) ++i;
}

inline Json parse_value(const std::string& t, size_t& i);

inline std::string parse_string(const std::string& t, size_t& i) {
    if (i >= t.size() || t[i] != '"') throw std::runtime_error("expected string");
    ++i;
    std::string out;
    while (i < t.size() && t[i] != '"') {
        if (t[i] == '\\' && i + 1 < t.size()) ++i;
        out.push_back(t[i++]);
    }
    if (i >= t.size()) throw std::runtime_error("unterminated string");
    ++i;
    return out;
}

inline Json parse_value(const std::string& t, size_t& i) {
    skip_ws(t, i);
    Json v;
    if (i >= t.size()) throw std::runtime_error("unexpected end of json");
    if (t[i] == '"') {
        v.kind = Json::STR;
        v.s = parse_string(t, i);
        return v;
    }
    if (t[i] == '{') {
        v.kind = Json::OBJ;
        ++i;
        skip_ws(t, i);
        if (i < t.size() && t[i] == '}') {
            ++i;
            return v;
        }
        while (i < t.size()) {
            skip_ws(t, i);
            std::string key = parse_string(t, i);
            skip_ws(t, i);
            if (i >= t.size() || t[i] != ':') {
                throw std::runtime_error("expected colon");
            }
            ++i;
            v.o.emplace_back(key, parse_value(t, i));
            skip_ws(t, i);
            if (i < t.size() && t[i] == ',') {
                ++i;
                continue;
            }
            if (i < t.size() && t[i] == '}') {
                ++i;
                return v;
            }
            throw std::runtime_error("expected comma or closing brace");
        }
    }
    if (t[i] == '[') {
        v.kind = Json::ARR;
        ++i;
        skip_ws(t, i);
        if (i < t.size() && t[i] == ']') {
            ++i;
            return v;
        }
        while (i < t.size()) {
            v.a.push_back(parse_value(t, i));
            skip_ws(t, i);
            if (i < t.size() && t[i] == ',') {
                ++i;
                continue;
            }
            if (i < t.size() && t[i] == ']') {
                ++i;
                return v;
            }
            throw std::runtime_error("expected comma or closing bracket");
        }
    }
    if (t.compare(i, 4, "true") == 0) {
        v.kind = Json::BOOL;
        v.b = true;
        i += 4;
        return v;
    }
    if (t.compare(i, 5, "false") == 0) {
        v.kind = Json::BOOL;
        v.b = false;
        i += 5;
        return v;
    }
    if (t.compare(i, 4, "null") == 0) {
        v.kind = Json::NUL;
        i += 4;
        return v;
    }
    size_t start = i;
    if (t[i] == '-') {
        ++i;
    }
    while (i < t.size() && (std::isdigit(static_cast<unsigned char>(t[i])) || t[i] == '.')) {
        ++i;
    }
    v.kind = Json::NUM;
    v.n = std::stod(t.substr(start, i - start));
    return v;
}

inline const Json* field(const Json& obj, const std::string& key) {
    for (const auto& kv : obj.o) {
        if (kv.first == key) {
            return &kv.second;
        }
    }
    return nullptr;
}

inline std::string json_str(const Json& obj, const std::string& key) {
    const Json* v = field(obj, key);
    if (v == nullptr || v->kind != Json::STR) {
        return "";
    }
    return v->s;
}
