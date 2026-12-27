//! Bounded decoder for the canonical scalar, sequence and mapping encodings
//! in stopped snapshots. Extension names are data, never call targets.
use super::{Error::Payload, MAX, Result};
use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::{Map, Number, Value, json};

const TAG: &str = "$zeek.legacy";
const NODE_LIMIT: usize = MAX / 32;

pub(super) fn bytes(data: &[u8]) -> Value {
    json!({ TAG:"Bytes","data":STANDARD.encode(data) })
}

struct Reader<'a> {
    data: &'a [u8],
    typed: usize,
}

pub(super) fn decode(data: &[u8]) -> Result<Value> {
    if data.len() > MAX {
        return Err(Payload);
    }
    let mut reader = Reader { data, typed: 0 };
    let mut remaining = NODE_LIMIT;
    let value = reader.item(0, &mut remaining)?;
    if !reader.data.is_empty() {
        return Err(Payload);
    }
    Ok(value)
}

impl<'a> Reader<'a> {
    fn take(&mut self, len: usize) -> Result<&'a [u8]> {
        let (head, tail) = self.data.split_at_checked(len).ok_or(Payload)?;
        self.data = tail;
        Ok(head)
    }
    fn byte(&mut self) -> Result<u8> {
        Ok(self.take(1)?[0])
    }
    fn uint(&mut self, n: usize) -> Result<u64> {
        let mut buf = [0; 8];
        buf[8 - n..].copy_from_slice(self.take(n)?);
        Ok(u64::from_be_bytes(buf))
    }
    fn length(&mut self, n: usize, min: usize) -> Result<usize> {
        let count = self.uint(n)? as usize;
        if count < min || count > self.data.len() {
            return Err(Payload);
        }
        Ok(count)
    }
    fn string(&mut self, len: usize) -> Result<Value> {
        let value = std::str::from_utf8(self.take(len)?).map_err(|_| Payload)?;
        Ok(Value::String(value.to_owned()))
    }
    fn collection(
        &mut self,
        kind: u8,
        n: usize,
        level: usize,
        budget: &mut usize,
    ) -> Result<Value> {
        let map = matches!(kind, 0x80..=0x8f | 0xde | 0xdf);
        let count = if map { n * 2 } else { n };
        if count > self.data.len() || count > *budget {
            return Err(Payload);
        }
        if map {
            let mut values = Map::new();
            for _ in 0..n {
                let Value::String(key) = self.item(level + 1, budget)? else {
                    return Err(Payload);
                };
                if key == TAG || values.contains_key(&key) {
                    return Err(Payload);
                }
                values.insert(key, self.item(level + 1, budget)?);
            }
            Ok(Value::Object(values))
        } else {
            let mut result = Vec::with_capacity(n.min(4096));
            for _ in 0..n {
                result.push(self.item(level + 1, budget)?);
            }
            Ok(Value::Array(result))
        }
    }
    fn extension(&mut self, n: usize, level: usize, budget: &mut usize) -> Result<Value> {
        if self.typed >= 32 {
            return Err(Payload);
        }
        let code = self.byte()?;
        let mut sub = Reader {
            data: self.take(n)?,
            typed: self.typed + 1,
        };
        let Value::Array(mut pair) = sub.item(level + 1, budget)? else {
            return Err(Payload);
        };
        if !sub.data.is_empty() || pair.len() != if code == 5 { 4 } else { 3 } {
            return Err(Payload);
        }
        if code == 5 && pair[3] != "model_validate_json" {
            return Err(Payload);
        }
        let owner = pair[0].as_str().ok_or(Payload)?;
        let name = pair[1].as_str().ok_or(Payload)?;
        match (code, owner, name) {
            (1, "langgraph.types", "Send") if pair[2].is_array() => (),
            (2, "langgraph.types", "Interrupt" | "Overwrite")
            | (5, "langchain_core.messages.ai", "AIMessage")
            | (5, "langchain_core.messages.human", "HumanMessage")
            | (5, "langchain_core.messages.modifier", "RemoveMessage")
            | (5, "langchain_core.messages.system", "SystemMessage")
            | (5, "langchain_core.messages.tool", "ToolMessage")
                if pair[2].is_object() => {}
            _ => return Err(Payload),
        }
        let name = name.to_string();
        let content = pair.swap_remove(2);
        Ok(json!({ TAG:name,"data":content }))
    }
    fn item(&mut self, level: usize, budget: &mut usize) -> Result<Value> {
        if level > 96 || *budget == 0 {
            return Err(Payload);
        }
        *budget -= 1;
        let code = self.byte()?;
        match code {
            0x00..=0x7f => Ok(Value::from(code)),
            0xe0..=0xff => Ok(Value::from(code as i8)),
            0x80..=0x9f => self.collection(code, (code & 15) as usize, level, budget),
            0xa0..=0xbf => self.string((code & 31) as usize),
            0xc0 => Ok(Value::Null),
            0xc2 | 0xc3 => Ok(Value::Bool(code == 0xc3)),
            0xc4..=0xc9 => {
                let sizes = [(1, 0), (2, 256), (4, 65536)];
                let (w, min) = sizes[(code as usize - 0xc4) % 3];
                let n = self.length(w, min)?;
                if code <= 0xc6 {
                    return Ok(bytes(self.take(n)?));
                }
                if matches!(n, 1 | 2 | 4 | 8 | 16) {
                    return Err(Payload);
                }
                self.extension(n, level, budget)
            }
            0xcb => {
                let number = f64::from_bits(self.uint(8)?);
                Number::from_f64(number).map(Value::Number).ok_or(Payload)
            }
            0xcc..=0xcf => {
                let n = code as usize - 0xcc;
                let number = self.uint(1 << n)?;
                if number < [128, 256, 65536, 1u64 << 32][n] {
                    return Err(Payload);
                }
                Ok(Value::from(number))
            }
            0xd0..=0xd3 => {
                let n = code as usize - 0xd0;
                let width = 1usize << n;
                let shift = 64 - width * 8;
                let value = ((self.uint(width)? << shift) as i64) >> shift;
                if value >= [-32, -128, -32768, i32::MIN as i64][n] {
                    return Err(Payload);
                }
                Ok(Value::from(value))
            }
            0xd4..=0xd8 => self.extension(1usize << (code - 0xd4), level, budget),
            0xd9..=0xdb => {
                let (width, min) = [(1, 32), (2, 256), (4, 65536)][code as usize - 0xd9];
                let n = self.length(width, min)?;
                self.string(n)
            }
            0xdc..=0xdf => {
                let n = if code % 2 == 0 {
                    self.length(2, 16)?
                } else {
                    self.length(4, 65536)?
                };
                self.collection(code, n, level, budget)
            }
            _ => Err(Payload),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keeps_binary_distinct_from_strings() {
        assert_eq!(
            decode(&[0xc4, 2, 0, 255]).unwrap(),
            json!({"$zeek.legacy":"Bytes","data":"AP8="})
        );
    }

    #[test]
    fn only_accepts_shortest_lengths_and_numbers() {
        for bytes in [
            &[0xcc, 1][..],
            &[0xd1, 255, 222],
            &[0xdd, 0, 0, 0, 0],
            &[0xd9, 1, 65],
            &[0xc5, 0, 0],
        ] {
            assert!(decode(bytes).is_err());
        }
        assert_eq!(decode(&[0xd0, 223]).unwrap(), json!(-33));
        assert_eq!(decode(&[0xcc, 128]).unwrap(), json!(128));
    }

    #[test]
    fn rejects_forged_tags_before_interpretation() {
        assert!(decode(b"\x81\xac$zeek.legacy\xc0").is_err());
        assert!(decode(b"\x82\xa1a\xc0\xa1a\xc0").is_err());
    }

    #[test]
    fn long_nesting_is_bounded() {
        let mut value = vec![0x91; 100];
        value.push(0xc0);
        assert!(decode(&value).is_err());
    }
}
