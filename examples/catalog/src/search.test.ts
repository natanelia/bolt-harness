import test from "node:test";
import assert from "node:assert/strict";
import { search } from "./search.ts";

const products = [
  { sku: "K1", name: "Café noir", active: true },
  { sku: "K2", name: "Café latte", active: false },
  { sku: "K3", name: "Ice CAFE", active: true }
];

test("accent and case folding", () => {
  assert.deepEqual(search(products, " CAFÉ "), ["K1", "K3"]);
});
test("inactive products are excluded", () => {
  assert.deepEqual(search(products, "latte"), []);
});
test("empty search", () => {
  assert.deepEqual(search(products, ""), []);
});
