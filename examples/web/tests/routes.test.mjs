import test from "node:test";
import assert from "node:assert/strict";
import { buildUrl } from "../src/route.mjs";

test("slash inside a segment", () => {
  assert.equal(buildUrl("/products", ["abc/def"], "sort=id"), "/products/abc%2Fdef?sort=id");
});

test("separate path segments", () => {
  assert.equal(buildUrl("/products/", ["new", 45], ""), "/products/new/45");
});

test("empty path", () => {
  assert.equal(buildUrl("", [], ""), "/");
});
