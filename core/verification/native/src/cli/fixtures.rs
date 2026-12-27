//! Typed nodes for the source inspector tests. Locations use a synthetic
//! document with one newline per offset. There is no script renderer or VM.
use rustpython_ast::{
    self as ast, Constant, Expr,
    ExprContext::{Load, Store},
    Stmt,
    text_size::TextRange,
};

pub fn line(number: u32) -> TextRange {
    TextRange::new((number - 1).into(), number.into())
}

pub fn id(name: &str) -> Expr {
    ast::ExprName {
        range: line(2),
        id: name.into(),
        ctx: Load,
    }
    .into()
}

pub fn target(name: &str) -> Expr {
    ast::ExprName {
        range: line(2),
        id: name.into(),
        ctx: Store,
    }
    .into()
}

pub fn attr(value: Expr, field: &str) -> Expr {
    ast::ExprAttribute {
        range: line(2),
        value: value.into(),
        attr: field.into(),
        ctx: Load,
    }
    .into()
}

pub fn literal(value: Constant) -> Expr {
    ast::ExprConstant {
        range: line(2),
        value,
        kind: None,
    }
    .into()
}

pub fn text(value: &str) -> Expr {
    literal(Constant::Str(value.into()))
}

pub fn number(value: i32) -> Expr {
    if value < 0 {
        ast::ExprUnaryOp {
            range: line(2),
            op: ast::UnaryOp::USub,
            operand: number(-value).into(),
        }
        .into()
    } else {
        literal(Constant::Int(value.into()))
    }
}

pub fn invoke_at(n: u32, func: Expr, args: Vec<Expr>) -> Expr {
    ast::ExprCall {
        range: line(n),
        func: func.into(),
        args,
        keywords: vec![],
    }
    .into()
}

pub fn invoke(func: Expr, args: Vec<Expr>) -> Expr {
    invoke_at(2, func, args)
}

pub fn call(name: &str, args: Vec<Expr>) -> Expr {
    invoke(id(name), args)
}

pub fn method(base: Expr, name: &str, args: Vec<Expr>) -> Expr {
    invoke(attr(base, name), args)
}

pub fn statement(value: Expr) -> Stmt {
    ast::StmtExpr {
        range: line(2),
        value: value.into(),
    }
    .into()
}

pub fn returned(value: Expr) -> Stmt {
    ast::StmtReturn {
        range: line(2),
        value: Some(value.into()),
    }
    .into()
}

pub fn assign_to(dest: Expr, value: Expr) -> Stmt {
    ast::StmtAssign {
        range: line(2),
        targets: vec![dest],
        value: value.into(),
        type_comment: None,
    }
    .into()
}

pub fn assign(name: &str, value: Expr) -> Stmt {
    assign_to(target(name), value)
}

pub fn binary(left: Expr, op: ast::Operator, right: Expr) -> Expr {
    ast::ExprBinOp {
        range: line(2),
        left: left.into(),
        op,
        right: right.into(),
    }
    .into()
}

pub fn parameters(names: &[&str]) -> Box<ast::Arguments> {
    let mut parameters = ast::Arguments::empty(Default::default());
    for &name in names {
        let arg = ast::Arg {
            range: line(1),
            arg: name.into(),
            annotation: None,
            type_comment: None,
        };
        parameters.args.push(ast::ArgWithDefault {
            range: Default::default(),
            def: arg,
            default: None,
        });
    }
    Box::new(parameters)
}

pub fn function(n: u32, name: &str, params: &[&str], body: Vec<Stmt>) -> Stmt {
    ast::StmtFunctionDef {
        range: line(n),
        name: name.into(),
        args: parameters(params),
        body,
        decorator_list: vec![],
        returns: None,
        type_comment: None,
        type_params: vec![],
    }
    .into()
}

pub fn class(name: &str, bases: Vec<Expr>, body: Vec<Stmt>) -> Stmt {
    ast::StmtClassDef {
        range: line(1),
        name: name.into(),
        bases,
        body,
        decorator_list: vec![],
        keywords: vec![],
        type_params: vec![],
    }
    .into()
}

pub fn decorated(mut stmt: Stmt, name: &str) -> Stmt {
    let list = match &mut stmt {
        Stmt::ClassDef(cls) => &mut cls.decorator_list,
        Stmt::FunctionDef(f) => &mut f.decorator_list,
        _ => panic!("not a declaration"),
    };
    list.push(id(name));
    stmt
}

pub fn lookup(value: Expr, slice: Expr) -> Expr {
    ast::ExprSubscript {
        range: line(4),
        value: value.into(),
        slice: slice.into(),
        ctx: Load,
    }
    .into()
}

pub fn iterate(target: Expr, iter: Expr, body: Vec<Stmt>) -> Stmt {
    ast::StmtFor {
        range: line(3),
        target: target.into(),
        iter: iter.into(),
        body,
        orelse: vec![],
        type_comment: None,
    }
    .into()
}

pub fn resource(value: Expr, binding: &str, body: Vec<Stmt>) -> Stmt {
    ast::StmtWith {
        range: line(2),
        items: vec![ast::WithItem {
            range: Default::default(),
            context_expr: value,
            optional_vars: Some(target(binding).into()),
        }],
        body,
        type_comment: None,
    }
    .into()
}
