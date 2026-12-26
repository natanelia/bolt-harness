use super::*;
use crate::source::Approval;
use std::fs;

fn fixture(files: &[(&str, &str)]) -> (tempfile::TempDir, Approval) {
    let project = tempfile::tempdir().unwrap();
    for &(name, text) in files {
        let path = project.path().join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, text).unwrap();
    }
    let mut approved = Approval::default();
    approved.add("scope", ".").unwrap();
    (project, approved)
}

fn sealed(files: &[(&str, &str)]) -> (Scope, Original) {
    let (project, approved) = fixture(files);
    // The advisory operation must still work after the host directory is gone.
    Scope::seal(project.path(), &approved).unwrap()
}

#[test]
fn a_lone_unrelated_test_cannot_become_the_reproducer() {
    let (scope, base) = sealed(&[
        ("cart.py", "def total(): pass"),
        ("shipping.py", "def cost(): pass"),
        (
            "tests/test_shipping.py",
            "import unittest\nfrom shipping import cost\n",
        ),
    ]);
    let plan = suggest(&scope, &base, "Fix cart.py");
    assert_eq!(plan.source, Some("cart.py"));
    assert_eq!(plan.test, None);
    assert_eq!(
        suggest(&scope, &base, "Fix shipping.py").test,
        Some("tests/test_shipping.py")
    );
}

#[test]
fn voucher_question_uses_the_file_the_test_imports() {
    let (scope, base) = sealed(&[
        ("shop/shipping.py", "def delivery_fee(): pass"),
        ("shop/pricing.py", "def total(): pass"),
        (
            "tests/test_checkout.py",
            "import unittest\nfrom shop.pricing import total\n",
        ),
    ]);
    let original_scope = scope.clone();
    assert_eq!(
        suggest(
            &scope,
            &base,
            "Preserve shipping charges when applying a voucher"
        ),
        Proposal {
            source: Some("shop/pricing.py"),
            test: Some("tests/test_checkout.py"),
            test_count: 1
        }
    );
    assert_eq!(scope, original_scope);
}

#[test]
fn handles_node_imports_and_commonjs() {
    let (scope, base) = sealed(&[
        ("src/search.ts", "export {}"),
        ("src/terms.ts", "export {}"),
        (
            "src/search.test.ts",
            "import test from 'node:test';\nimport { search } from './search.ts';",
        ),
        ("src/route.cjs", "module.exports = {}"),
        (
            "tests/routes.spec.cjs",
            "const {test} = require('node:test');\nconst routes = require('../src/route.cjs');",
        ),
    ]);
    for (goal, source, test) in [
        ("Fix Search.", "src/search.ts", "src/search.test.ts"),
        (
            "Fix src/route.cjs",
            "src/route.cjs",
            "tests/routes.spec.cjs",
        ),
    ] {
        assert_eq!(
            suggest(&scope, &base, goal),
            Proposal {
                source: Some(source),
                test: Some(test),
                test_count: 2
            }
        );
    }
    let plan = suggest(&scope, &base, "Fix this bug");
    assert_eq!(plan.source, None);
    assert_eq!(plan.test, None);
    assert_eq!(plan.test_count, 2);
}

#[test]
fn only_selected_files_and_compatible_runtimes_can_be_suggested() {
    let (project, mut approved) = fixture(&[
        ("src/main.ts", "export {}"),
        ("src/api.py", "def api(): pass"),
        ("src/main.test.ts", "import test from 'node:test';"),
        ("tests/test_api.py", "from unittest import TestCase"),
    ]);
    let (scope, base) = Scope::seal(project.path(), &approved).unwrap();
    let plan = suggest(&scope, &base, "Fix src/api.py");
    assert_eq!(plan.source, Some("src/api.py"));
    assert_eq!(plan.test, Some("tests/test_api.py"));
    assert_eq!(plan.test_count, 1);
    approved.add("glob", "src/*.ts").unwrap();
    let (scope, base) = Scope::seal(project.path(), &approved).unwrap();
    for goal in [
        "Fix src/api.py using tests/test_api.py",
        "Fix ../main.ts",
        "Fix unknown.ts",
    ] {
        assert_eq!(suggest(&scope, &base, goal), Proposal::default());
    }
    let plan = suggest(&scope, &base, "Fix ./src/main.ts");
    assert_eq!(plan.source, Some("src/main.ts"));
    assert_eq!(plan.test, Some("src/main.test.ts"));
    assert_eq!(plan.test_count, 1);
    approved.restrict();
    let (scope, base) = Scope::seal(project.path(), &approved).unwrap();
    assert_eq!(
        suggest(&scope, &base, "Fix this issue"),
        Proposal::default()
    );
}

#[test]
fn duplicate_basenames_need_more_than_a_lexical_tie() {
    let inputs = ["a/cost.test.js", "b/cost.test.js", "c/cost.test.js"];
    for options in [inputs, [inputs[2], inputs[0], inputs[1]]] {
        assert_eq!(
            choose(options.into_iter(), |p| mention("cost.test.js", p, true)),
            (3, None)
        );
        assert_eq!(
            choose(options.into_iter(), |p| mention(
                "Use b/cost.test.js.",
                p,
                true
            )),
            (3, Some("b/cost.test.js"))
        );
        assert_eq!(
            choose(options.into_iter(), |p| mention(
                "Not b/cost.test.jsx",
                p,
                true
            )),
            (3, None)
        );
    }
}

#[test]
fn skip_fixtures_harnesses_comments_and_unsupported_runners() {
    for (path, contents) in [
        ("tests/conftest.py", "import unittest"),
        ("tests/__init__.py", "import unittest"),
        ("generated/test_math.py", "import unittest"),
        ("Fixtures/test_math.py", "import unittest"),
        ("tests/test_math.py", "import pytest"),
        ("tests/test_math.py", "# import unittest"),
        ("src/math.py", "import unittest"),
        ("src/math.test.tsx", "import { test } from 'node:test'"),
        ("src/math.spec.js", "// const test = require('node:test');"),
        ("src/math.test.ts", "import {test} from 'vitest';"),
    ] {
        assert!(!plausible_test(path, contents), "{path}");
    }
    let beyond_header = format!("{}🎁\nimport unittest", " ".repeat(4095));
    assert!(!plausible_test("tests/test_math.py", &beyond_header));
}

#[test]
fn a_suggestion_is_bound_to_the_previewed_seal() {
    let (root, mut grant) = fixture(&[
        ("cart.py", "def sum_items(): pass"),
        ("test_cart.py", "import unittest"),
    ]);
    let (scope, base) = Scope::seal(root.path(), &grant).unwrap();
    assert_eq!(suggest(&scope, &base, "  "), Proposal::default());
    assert_eq!(
        suggest(&scope, &base, &"x".repeat(4097)),
        Proposal::default()
    );
    let path = suggest(&scope, &base, "Fix cart").test.unwrap();
    grant.pin_test(path).unwrap();
    assert_eq!(Scope::seal(root.path(), &grant).unwrap().0, scope);
    fs::write(root.path().join(path), "import unittest\n# modified").unwrap();
    assert!(scope.guard(&base).is_err());
    assert_ne!(Scope::seal(root.path(), &grant).unwrap().0, scope);
}
