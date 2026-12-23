// Collect JSON observations. The guest receives no expected outputs or verdicts.
"use strict";
const fs = require("node:fs");
const {pathToFileURL} = require("node:url");
const request = JSON.parse(fs.readFileSync("/task.json", "utf8"));
if (process.getuid() !== 65534) process.exit(125);
const write = fs.writeSync.bind(fs);
const encode = (value) => JSON.stringify(value, (_key, v) => {
  if (!["object", "string", "boolean", "number"].includes(typeof v) ||
      (typeof v === "number" && !Number.isFinite(v))) throw new TypeError("non-JSON result");
  return v;
});
process.chdir("/src");
console.log = console.info = console.warn = () => {};
async function observe() {
  const mod = await import(pathToFileURL("/src/" + request.entry).href);
  const fn = request.function === "default" ? mod.default :
    (mod[request.function] ?? mod.default?.[request.function]);
  if (typeof fn !== "function") throw new TypeError("not a function");
  const rows = [];
  for (const [id, args] of request.inputs.entries()) {
    let row;
    try {
      const value = await fn(...args);
      row = {id, kind: "return", value};
    } catch (err) {
      row = {id, kind: "throw", value: String(err?.name || "Error")};
    }
    row.after = args;
    rows.push(JSON.parse(encode(row)));
  }
  return {error: null, line: null, rows};
}
observe().catch(err => ({error: String(err?.name || "Error"), line: null, rows: []}))
  .then(result => {
    const b = Buffer.from(encode(result));
    let n = 0;
    while (n < b.length) n += write(1, b, n, b.length - n);
  });
