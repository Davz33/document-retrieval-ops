#[derive(Clone)]
pub enum Json {
    Null,
    Bool(bool),
    Num(f64),
    Str(String),
    Arr(Vec<Json>),
    Obj(Vec<(String, Json)>),
}

pub fn skip_ws(t: &[u8], i: &mut usize) {
    while *i < t.len() && t[*i].is_ascii_whitespace() {
        *i += 1;
    }
}

pub fn parse_string(t: &[u8], i: &mut usize) -> String {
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

pub fn parse_value(t: &[u8], i: &mut usize) -> Json {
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

pub fn field<'a>(obj: &'a Json, key: &str) -> Option<&'a Json> {
    match obj {
        Json::Obj(pairs) => pairs.iter().find(|(k, _)| k == key).map(|(_, v)| v),
        _ => None,
    }
}

pub fn json_str(obj: &Json, key: &str) -> String {
    match field(obj, key) {
        Some(Json::Str(s)) => s.clone(),
        _ => String::new(),
    }
}
