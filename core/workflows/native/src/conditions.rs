use super::{schemas::*, *};
use std::cmp::Ordering;

fn op(value: &Value) -> Result<(&str, Vec<&Value>)> {
    let map = object(value)?;
    if map.len() != 1 {
        return Err(Error::Condition);
    }
    let (name, args) = map.iter().next().unwrap();
    let values = match args {
        Value::Array(list) => list.iter().collect(),
        _ => vec![args],
    };
    Ok((name, values))
}

fn variable<'a>(args: &[&'a Value]) -> Result<&'a str> {
    let [name] = args else {
        return Err(Error::Condition);
    };
    let path = name
        .as_str()
        .filter(|s| !s.contains(['%', '@']))
        .ok_or(Error::Condition)?;
    if !matches!(
        pointer(path)?.first().map(String::as_str),
        Some("input" | "state")
    ) {
        return Err(Error::Condition);
    }
    Ok(path)
}

fn infer(value: &Value, input: &Value, state: &Value) -> Result<u8> {
    match value {
        Value::Null => return Ok(NULL),
        Value::Number(_) => return Ok(NUMBER),
        Value::Bool(_) => return Ok(BOOLEAN),
        Value::String(_) => return Ok(STRING),
        Value::Array(_) => return Err(Error::Condition),
        _ => {}
    }
    let (name, args) = op(value)?;
    if name == "var" {
        let parts = pointer(variable(&args)?)?;
        let parent = if parts[0] == "input" { input } else { state };
        let kind = kinds(select(parent, &parts[1..])?);
        return Ok(if kind & INTEGER != 0 {
            kind | NUMBER
        } else {
            kind
        });
    }
    let types = args
        .iter()
        .map(|e| infer(e, input, state))
        .collect::<Result<Vec<_>>>()?;
    if name == "if" {
        if types.len() < 3
            || types.len() % 2 == 0
            || types[..types.len() - 1]
                .iter()
                .step_by(2)
                .any(|&t| t != BOOLEAN)
        {
            return Err(Error::Condition);
        }
        return Ok(types
            .iter()
            .skip(1)
            .step_by(2)
            .fold(*types.last().unwrap(), |a, &b| a | b));
    }
    let [a, b] = types.as_slice() else {
        return Err(Error::Condition);
    };
    if (a | b) & (OBJECT | ARRAY) != 0
        || a & b == 0
        || (a & BOOLEAN != 0 && b & NUMBER != 0 || b & BOOLEAN != 0 && a & NUMBER != 0)
    {
        return Err(Error::Condition);
    }
    match name {
        "==" | "!=" => Ok(BOOLEAN),
        ">" | ">=" | "<" | "<=" if a == b && matches!(*a, NUMBER | STRING) => Ok(BOOLEAN),
        _ => Err(Error::Condition),
    }
}

pub(super) fn check(expression: &Value, input: &Value, state: &Value) -> Result<()> {
    if infer(expression, input, state)? != BOOLEAN {
        return Err(Error::Condition);
    }
    Ok(())
}

fn evaluate(value: &Value, root: &Value) -> Result<Value> {
    if !value.is_object() {
        return Ok(value.clone());
    }
    let (name, args) = op(value)?;
    if name == "var" {
        return root
            .pointer(variable(&args)?)
            .cloned()
            .ok_or(Error::Condition);
    }
    if name == "if" {
        for pair in args.as_chunks::<2>().0 {
            if evaluate(pair[0], root)? == true {
                return evaluate(pair[1], root);
            }
        }
        return evaluate(args.last().ok_or(Error::Condition)?, root);
    }
    let [left, right] = args.as_slice() else {
        return Err(Error::Condition);
    };
    let left = evaluate(left, root)?;
    let right = evaluate(right, root)?;
    let order = if left.is_number() && right.is_number() {
        numeric(&left, &right)?
    } else if let (Some(a), Some(b)) = (left.as_str(), right.as_str()) {
        a.cmp(b)
    } else if left == right {
        Ordering::Equal
    } else if matches!(name, "==" | "!=") {
        Ordering::Less
    } else {
        return Err(Error::Condition);
    };
    Ok(Value::Bool(match name {
        "==" => order.is_eq(),
        "!=" => !order.is_eq(),
        ">" => order.is_gt(),
        ">=" => order.is_ge(),
        "<" => order.is_lt(),
        "<=" => order.is_le(),
        _ => return Err(Error::Condition),
    }))
}

pub fn branch(spec: &Value, input: &Value, state: &Value) -> Result<Value> {
    let root = json!({"input":input,"state":state});
    for rule in array(&spec["rules"])? {
        if evaluate(&rule["when"], &root)?
            .as_bool()
            .ok_or(Error::Condition)?
        {
            return Ok(json!({"matched":true,"route":rule["to"]}));
        }
    }
    Ok(json!({"matched":false,"route":spec["default_to"]}))
}
