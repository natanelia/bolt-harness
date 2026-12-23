// Guest-side observation only. The host owns all assertions.
"use strict";
const fs = require("node:fs");
const task = JSON.parse(fs.readFileSync("/task.json","utf8"));
if (process.getuid() !== 65534) process.exit(125);
let fn;
try {
    const text = task.language === "ts"
        ? require("node:module").stripTypeScriptTypes(task.source)
        : task.source;
    fn = Function('"use strict";\n' + text + '\nreturn removeLinks;')();
} catch { process.exit(20); }
const rows = [];
for (const test of task.cases) {
    const links = test.links;
    const gone = new Set(test.removed);
    let output;
    try { output = fn(links, gone); } catch { process.exit(21); }
    rows.push({id: test.id, output, previous: links});
}
process.stdout.write(JSON.stringify(rows));
