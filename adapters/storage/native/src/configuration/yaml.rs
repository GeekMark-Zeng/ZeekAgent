//! Strict, bounded YAML subset shared by settings and managed resources.
//! Read events directly: an alias must never be expanded before it is rejected.
use super::{Error, Result, invalid, too_large};
use serde_json::{Map, Number, Value, json};
use yaml_rust2::{
    Yaml, YamlEmitter,
    parser::{Event, Parser},
    scanner::TScalarStyle,
};

const MAX_DEPTH: usize = 72;
const MAX_NODES: usize = 262144;

fn malformed() -> Error {
    invalid("Use a single safe YAML document with unique string keys.")
}

fn scalar(text: String, style: TScalarStyle) -> Result<Value> {
    if style != TScalarStyle::Plain {
        return Ok(Value::String(text));
    }
    match text.as_str() {
        "" | "~" | "null" | "Null" | "NULL" => return Ok(Value::Null),
        "yes" | "Yes" | "YES" | "on" | "On" | "ON" | "true" | "True" | "TRUE" => {
            return Ok(json!(true));
        }
        "no" | "No" | "NO" | "off" | "Off" | "OFF" | "false" | "False" | "FALSE" => {
            return Ok(json!(false));
        }
        _ => {}
    }
    let value = text.as_str();
    let n = value.trim_start_matches(['-', '+']);
    if matches!(n.to_ascii_lowercase().as_str(), ".inf" | ".nan") {
        return Err(malformed());
    }
    // PyYAML's safe loader would emit a timestamp object for an unquoted date.
    if n.len() >= 10
        && n.as_bytes()[..10].iter().enumerate().all(|(i, c)| {
            if i == 4 || i == 7 {
                *c == b'-'
            } else {
                c.is_ascii_digit()
            }
        })
        && (n.len() == 10 || matches!(n.as_bytes()[10], b'T' | b't' | b' ' | b'\t'))
    {
        return Err(malformed());
    }
    if matches!(n.as_bytes().first(), Some(b'0'..=b'9' | b'.')) {
        let digits = value.replace('_', "");
        let raw = digits.trim_start_matches(['-', '+']);
        let radix = if let Some(hex) = raw.strip_prefix("0x") {
            Some((hex, 16))
        } else if let Some(binary) = raw.strip_prefix("0b") {
            Some((binary, 2))
        } else if raw.len() > 1 && raw.starts_with('0') && raw.bytes().all(|c| c.is_ascii_digit()) {
            if raw.bytes().any(|c| c > b'7') {
                return Ok(Value::String(text));
            }
            Some((raw, 8))
        } else {
            None
        };
        if let Some((part, base)) = radix
            && !part.is_empty()
            && part.chars().all(|c| c.is_digit(base))
        {
            let count = u64::from_str_radix(part, base).map_err(|_| malformed())?;
            if digits.starts_with('-') {
                return Ok(json!(
                    i64::try_from(-i128::from(count)).map_err(|_| malformed())?
                ));
            }
            return Ok(json!(count));
        }
        if !raw.is_empty() && raw.bytes().all(|c| c.is_ascii_digit()) {
            return digits
                .parse::<i64>()
                .map(|n| json!(n))
                .or_else(|_| digits.parse::<u64>().map(|n| json!(n)))
                .map_err(|_| malformed());
        }
        if raw.contains('.')
            && let Ok(real) = digits.parse::<f64>()
        {
            return Number::from_f64(real)
                .map(Value::Number)
                .ok_or_else(malformed);
        }
    }
    Ok(Value::String(text))
}

struct Input<'a> {
    parser: Parser<std::str::Chars<'a>>,
    nodes: usize,
}
impl Input<'_> {
    fn next(&mut self) -> Result<Event> {
        self.parser
            .next_token()
            .map(|x| x.0)
            .map_err(|_| malformed())
    }

    fn node(&mut self, event: Event, depth: usize) -> Result<Value> {
        self.nodes += 1;
        if depth > MAX_DEPTH || self.nodes > MAX_NODES {
            return Err(too_large());
        }
        match event {
            Event::Scalar(text, style, 0, None) => scalar(text, style),
            Event::MappingStart(0, None) => {
                let mut map = Map::new();
                loop {
                    let key = self.next()?;
                    if key == Event::MappingEnd {
                        break;
                    }
                    let Value::String(key) = self.node(key, depth + 1)? else {
                        return Err(malformed());
                    };
                    if map.contains_key(&key) || key == "<<" {
                        return Err(malformed());
                    }
                    let v = self.next()?;
                    map.insert(key, self.node(v, depth + 1)?);
                }
                Ok(Value::Object(map))
            }
            Event::SequenceStart(0, None) => {
                let mut list = Vec::new();
                loop {
                    let item = self.next()?;
                    if item == Event::SequenceEnd {
                        break;
                    }
                    list.push(self.node(item, depth + 1)?);
                }
                Ok(Value::Array(list))
            }
            _ => Err(malformed()),
        }
    }
}

pub(crate) fn parse(bytes: &[u8]) -> Result<Value> {
    if bytes.len() > super::files::LIMIT {
        return Err(too_large());
    }
    let raw = std::str::from_utf8(bytes).map_err(|_| malformed())?;
    if raw.contains('\0') {
        return Err(malformed());
    }
    let mut input = Input {
        parser: Parser::new_from_str(raw),
        nodes: 0,
    };
    if input.next()? != Event::StreamStart {
        return Err(malformed());
    }
    match input.next()? {
        Event::StreamEnd => return Ok(Value::Null),
        Event::DocumentStart => (),
        _ => return Err(malformed()),
    }
    let first = input.next()?;
    let value = input.node(first, 0)?;
    if input.next()? != Event::DocumentEnd || input.next()? != Event::StreamEnd {
        return Err(malformed());
    }
    Ok(value)
}

fn as_yaml(value: &Value) -> Yaml {
    match value {
        Value::Object(map) => Yaml::Hash(
            map.iter()
                .map(|(k, v)| (Yaml::String(k.clone()), as_yaml(v)))
                .collect(),
        ),
        Value::Array(items) => Yaml::Array(items.iter().map(as_yaml).collect()),
        Value::String(s) => Yaml::String(s.clone()),
        Value::Number(n) => n
            .as_i64()
            .map(Yaml::Integer)
            .unwrap_or_else(|| Yaml::Real(n.to_string())),
        Value::Bool(flag) => Yaml::Boolean(*flag),
        Value::Null => Yaml::Null,
    }
}

pub(crate) fn encode(value: &Value) -> Result<Vec<u8>> {
    let mut output = String::new();
    YamlEmitter::new(&mut output)
        .dump(&as_yaml(value))
        .map_err(|_| malformed())?;
    output.push('\n');
    // YAML 1.1 and 1.2 disagree on unquoted words such as "on". Use quoted
    // flow syntax for such a resource rather than changing the stored type.
    if parse(output.as_bytes()).as_ref().ok() != Some(value) {
        output = serde_json::to_string_pretty(value)?;
        output.push('\n');
        if parse(output.as_bytes())? != *value {
            return Err(malformed());
        }
    }
    Ok(output.into_bytes())
}
