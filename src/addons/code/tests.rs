use super::*;
use crate::problem::Status;
use serde_json::json;

fn pure(source: &str) -> Result<Value> {
    execute(source, &Value::Null, |_, _| panic!("unexpected dispatch"))
}

#[test]
fn pack_validation_checks_calls_in_every_branch_without_consulting_the_host() {
    for method in ["search", "read", "workspace", "checks"] {
        validate_pack(&format!("return await tools.{method}({{}});"), 1).unwrap();
    }
    for method in ["extension", "mcp"] {
        let call = format!("await tools.{method}({{name:'private-name'}})");
        for program in [
            format!("return {call};"),
            format!("if (false) {{ return {call}; }} return null;"),
            format!("return input || {call};"),
        ] {
            // General Code Mode still accepts calls supplied by its host.
            validate(&program).unwrap();
            let error = validate_pack(&program, 2).unwrap_err();
            assert_eq!(error.status, Status::Blocked);
            assert!(
                error
                    .reason
                    .contains(&format!("Extension tool 2 cannot call tools.{method}."))
            );
            assert!(!error.reason.contains("private-name"));
        }
    }
    validate_pack("return 'tools.mcp({}) and tools.extension({})';", 1).unwrap();
    assert!(validate_pack("return await tools.unknown({});", 1).is_err());
}

fn rejected(source: &str) {
    assert!(validate(source).is_err(), "{source}");
    assert!(pure(source).is_err());
}

#[test]
fn search_then_read_dispatches_exactly_the_selected_span() {
    let source = r#"
        const hits = await tools.search({query: input.query});
        if (hits.truncated || hits.hits.length !== 1) return null;
        const first = hits.hits[0];
        return await tools.read({path:first.path, start:first.line, end:first.line});
    "#;
    validate(source).unwrap();
    let mut calls = Vec::new();
    let result = execute(source, &json!({"query":"charge"}), |op, args| {
        calls.push((op.to_owned(), args));
        Ok(match op {
            "search" => json!({"hits":[{"path":"fee.py", "line":7}], "truncated":false}),
            "read" => json!({"span":"s1", "text":"def charge():"}),
            _ => panic!(),
        })
    })
    .unwrap();
    assert_eq!(
        calls,
        [
            ("search".into(), json!({"query":"charge"})),
            ("read".into(), json!({"path":"fee.py","start":7,"end":7})),
        ]
    );
    assert_eq!(result, json!({"span":"s1", "text":"def charge():"}));
    let result = execute(source, &json!({"query":"charge"}), |op, _| {
        assert_eq!(op, "search");
        Ok(json!({"truncated":true}))
    })
    .unwrap();
    assert!(result.is_null());
}

#[test]
fn branches_short_circuit_and_locals_do_not_escape() {
    let source = r#"
        // Both branches declare the same local.
        if (input) { const temp = false && await tools.workspace({}); }
        else { const temp = true || await tools.checks({}); }
        const temp = input ? "left" : "right";
        if (input) return temp;
        else if (temp === 'right') return temp;
        else return await tools.extension({});
    "#;
    for (flag, expected) in [(true, "left"), (false, "right")] {
        assert_eq!(
            execute(source, &json!(flag), |_, _| panic!()).unwrap(),
            expected
        );
    }
    rejected("if (true) { const inner = 1; } return inner;");
    rejected("const same = 2; if (true) { const same = 3; } return same;");
    rejected("const same = 2; const same = 3; return same;");
}

#[test]
fn data_expressions_preserve_json_types_and_js_precedence() {
    let source = r#"
        /* No globals or implicit calls. */
        const obj = {"long key": [-2, 'it\'s', null, false,],};
        const line = obj["long key"][0];
        return {line, yes: line >= -2 && line < 0 || false, no: "2" === 2,
                units:"a🔎".length, empty: ![], first: obj['long key'][1],
                escaped: "\u00fc", flag: !null && null !== false,
                choice: true ? false ? 1 : 2 : 3};
    "#;
    assert_eq!(
        pure(source).unwrap(),
        json!({
            "line":-2, "yes":true, "no":false, "units":3, "empty":false,
            "first":"it's", "escaped":"ü", "flag":true, "choice":2
        })
    );
}

#[test]
fn reject_incomplete_or_unsupported_code_before_any_call() {
    let prefix = "const initial = await tools.workspace({}); ";
    for suffix in [
        "",
        "if (true) return 1;",
        "return absent;",
        "return 1; return 2;",
        "return tools.read({});",
        "return await tools['read']({});",
        "return await tools.read({}).span;",
        "return await tools.eval({});",
        "return await tools.read({path:a});",
        "return eval(input);",
        "return this;",
        "return initial.__proto__;",
        "return {prototype: input};",
        r#"return initial["\u0063onstructor"];"#,
        "return input[initial];",
        "return initial[0;",
        "return {x:1, 'x':2};",
        "return {x:1,}; garbage",
        "return '<bad;",
        "return\nawait tools.checks({});",
        "return 1 /*",
        "return /regex/;",
        "while (true) {}",
        "for (;;) {}",
        "import x from 'host';",
        "const input = 0; return input;",
        "const tools = {}; return tools;",
        "return 9007199254740992;",
        "return -01;",
        "return input == 1;",
        "return false ? unknown : 1;",
        "if (false) { return process.env; } return 0;",
    ] {
        rejected(&format!("{prefix}{suffix}"));
    }
}

#[test]
fn only_static_forward_work_is_admitted() {
    let first = "const ok = await tools.checks({}); ";
    rejected(&format!(
        "{first}return {}true{};",
        "(".repeat(64),
        ")".repeat(64)
    ));
    rejected(&format!("{first}return input{};", ".x".repeat(MAX_OPS)));
    rejected(&format!("{first}return 1;{}", " ".repeat(MAX_PROGRAM)));
    let calls = |n| format!("return [{}];", "await tools.checks({}),".repeat(n));
    let mut count = 0;
    let result = execute(&calls(8), &Value::Null, |_, _| {
        count += 1;
        Ok(json!(count))
    })
    .unwrap();
    assert_eq!(result, json!([1, 2, 3, 4, 5, 6, 7, 8]));
    rejected(&calls(9));
}

#[test]
fn refusals_and_invalid_data_stop_further_dispatch() {
    let code = "const answer = await tools.checks({}); return await tools.workspace({});";
    let denied = Problem::blocked("Denied by host");
    let error = execute(code, &Value::Null, |name, _| {
        assert_eq!(name, "checks");
        Err(denied.clone())
    })
    .unwrap_err();
    assert_eq!(error, denied);
    for bad in [
        json!("x".repeat(MAX_VALUE)),
        json!({"__proto__":0}),
        json!("password=withheld"),
        json!(vec![0; 2048]),
    ] {
        assert!(execute(code, &bad, |_, _| panic!()).is_err());
        let error = execute(code, &Value::Null, |name, _| {
            assert_eq!(name, "checks");
            Ok(bad.clone())
        })
        .unwrap_err();
        assert!(!error.reason.contains("withheld"));
    }
    rejected(r#"return "\u0070assword=withheld";"#);
    for source in [
        "return await tools.read([]);",
        "return {}.missing;",
        "return [1][1];",
        "return null.length;",
        "return {} === {};",
        "return '1' > 0;",
    ] {
        assert!(pure(source).is_err());
    }
}

#[test]
fn value_budget_measures_escaped_output_and_repeated_copies() {
    let bytes = json!({"probe":[null,true,false,-47,"x\\\t\n\"\r字"]});
    let encoded = serde_json::to_vec(&bytes).unwrap().len();
    let mut budget = Budget {
        bytes: encoded,
        values: 7,
    };
    budget.charge(&bytes, MAX_VALUE).unwrap();
    assert_eq!((budget.bytes, budget.values), (0, 0));
    let limit = "\n".repeat((MAX_OUTPUT - 2) / 2);
    let echo = |v| execute("return input;", &v, |_, _| panic!());
    assert_eq!(echo(json!(limit)).unwrap(), limit);
    assert_eq!(
        echo(json!(limit + "x")).unwrap_err().status,
        Status::Exhausted
    );
    let many = (0..10)
        .map(|i| format!("const v{i} = input; "))
        .collect::<String>();
    let err = execute(
        &(many + "return 0;"),
        &json!("x".repeat(MAX_VALUE - 2)),
        |_, _| panic!(),
    )
    .unwrap_err();
    assert_eq!(err.status, Status::Exhausted);
}

#[test]
fn projections_do_not_copy_unrelated_large_fields() {
    let source = format!(
        "const large = await tools.workspace({{}}); return [{}large.marker.length];",
        "large.rows[0].id,".repeat(12)
    );
    let result = execute(&source, &Value::Null, |name, _| {
        assert_eq!(name, "workspace");
        Ok(json!({"padding":"x".repeat(60*1024), "rows":[{"id":2}], "marker":"🔎"}))
    })
    .unwrap();
    assert_eq!(result, json!(vec![2; 13]));
    let input = json!({"items":[{"name":"value"}]});
    let evaluate = |source| execute(source, &input, |_, _| panic!());
    assert_eq!(evaluate("return input.items[0]['name'];").unwrap(), "value");
    assert_eq!(evaluate("return input.items.length;").unwrap(), 1);
    assert_eq!(
        evaluate("return (false || input).items[0].name;").unwrap(),
        "value"
    );
    assert!(evaluate("return input.items[1].name;").is_err());
    assert!(evaluate("return input.items['missing'];").is_err());
}

#[test]
fn nested_values_and_unknown_capabilities_cannot_bypass_limits() {
    for value in [
        json!(9_007_199_254_740_992_u64),
        json!(9_007_199_254_740_992.0),
    ] {
        assert!(execute("return await tools.checks({});", &value, |_, _| panic!()).is_err());
    }
    let nested = (0..MAX_DEPTH).fold(Value::Null, |v, _| Value::Array(vec![v]));
    assert_eq!(
        execute("return 1;", &nested, |_, _| panic!())
            .unwrap_err()
            .status,
        Status::Exhausted
    );
    for word in [
        "while", "function", "for", "class", "yield", "input", "tools", "eval",
    ] {
        rejected(&format!("const {word} = 1; return {word};"));
    }
    let program = "return await tools.mcp({name:'approved-tool'});";
    let stopped = execute(program, &Value::Null, |name, args| {
        assert_eq!(name, "mcp");
        assert_eq!(args, json!({"name":"approved-tool"}));
        Err(Problem::blocked("Unavailable in this scope."))
    });
    assert_eq!(stopped.unwrap_err().status, Status::Blocked);
}
