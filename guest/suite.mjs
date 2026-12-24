// Frozen adapter for flat node:test suites. Runs only in a guest.
import { run } from "node:test";
import { pathToFileURL } from "node:url";

export async function run_suite(entry) {
  const file = "/src/" + entry;
  const rows = [];
  const starts = [];
  let expected;
  const stream = run({files: [file], concurrency: 1, isolation: "none"});
  for await (const {type, data} of stream) {
    if (type === "test:plan" && data.nesting === 0) expected = data.count;
    if (type === "test:start") starts.push(data.name);
    if (type !== "test:pass" && type !== "test:fail") continue;
    if (data.skip || data.todo || data.nesting || data.file !== file || rows.length >= 64) {
      throw new Error("unsupported test entry");
    }
    if (type === "test:pass") {
      rows.push({name:data.name, state:"pass"});
      continue;
    }
    const error = data.details?.error?.cause;
    if (error?.code !== "ERR_ASSERTION") throw new Error("test error");
    const location = [pathToFileURL(file).href, file].map(path =>
      String(error.stack).split(path + ":")[1]).find(Boolean);
    const line = Number(location?.split(":")[0]);
    if (!Number.isInteger(line) || line <= 0) throw new Error("unknown assertion");
    rows.push({name:data.name, state:"assertion", line, detail:String(error.message).slice(0,180)});
  }
  if (rows.length < 1 || rows.length !== expected || starts.length !== rows.length ||
      rows.some((row,i) => row.name !== starts[i])) {
    throw new Error("incomplete inventory");
  }
  return rows;
}
