use zeekagent_verification::javascript_probes;

const CLI: &str = r#"const request = JSON.parse(process.argv[2]);
if (!Number.isSafeInteger(request.amount)) throw Error("Check the amount");"#;

#[test]
fn a_cli_probe_suggests_distinct_raw_tokens_that_parse_to_the_same_number() {
    for path in ["invoices/cli.mjs", "convert.js", "processor.cjs"] {
        let hints = javascript_probes(path, CLI);
        assert_eq!(hints.len(), 1);
        assert_eq!(hints[0].kind, "precision_loss");
        assert_eq!(hints[0].line, 1);
        let tokens = hints[0].inputs.as_array().unwrap();
        let number = |v: &serde_json::Value| v.as_str().unwrap().parse::<f64>().unwrap();
        assert_ne!(tokens[0], tokens[1]);
        assert_eq!(number(&tokens[0]), number(&tokens[1]));
    }
}

#[test]
fn parsing_internal_data_or_recovering_the_source_does_not_generate_cli_advice() {
    for source in [
        CLI.replace("process.argv[2]", "record.payload"),
        CLI.replace("process.argv[2]", "process.argv[2], revive"),
        CLI.replace("Number.isSafeInteger", "Number.isFinite"),
        format!("function run(JSON) {{ {CLI} }}"),
        format!("const Number = runtime; {CLI}"),
        format!("/* {CLI} */"),
        format!("const description = `{CLI}`;"),
        format!("if ( {CLI}"),
        format!("{CLI}{}", " ".repeat(128 * 1024)),
    ] {
        assert!(javascript_probes("parse.js", &source).is_empty());
    }
    for path in ["verify.test.js", "test.mjs", "../a.js", "unrelated.txt"] {
        assert!(javascript_probes(path, CLI).is_empty());
    }
}

const DATABASE: &str = r#"import {DatabaseSync} from "node:sqlite";
const schema = `
CREATE TRIGGER IF NOT EXISTS guard_a BEFORE UPDATE ON ledger BEGIN SELECT RAISE(ABORT,'read only'); END;
create trigger guard_b before delete on LEDGER begin select raise(abort,'read only'); end;
`;
"#;

#[test]
fn probes_link_sql_guards_only_on_the_same_table_and_never_export_identifiers() {
    let hints = javascript_probes("account.js", DATABASE);
    assert_eq!(hints.len(), 1);
    assert_eq!(hints[0].kind, "sqlite_replace");
    assert!(!serde_json::to_string(&hints).unwrap().contains("ledger"));
    for sql in [
        DATABASE.replace("LEDGER", "receipts"),
        DATABASE.replace("node:sqlite", "./db.js"),
        DATABASE.replace("on LEDGER", "on ${name}"),
        format!(
            "{DATABASE} const insert='CREATE TRIGGER guard BEFORE INSERT ON ledger BEGIN SELECT 1; END;';"
        ),
    ] {
        assert!(javascript_probes("example.js", &sql).is_empty());
    }
}
