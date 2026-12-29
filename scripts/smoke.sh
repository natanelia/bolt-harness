#!/bin/sh
# Invoked by compat.py with a fresh private directory and a nymcode shell function.
# Exercise portable behavior without credentials, inference or repository code.
set -eu
mkdir -p checkout/src
printf '%s\n' 'export const label = "Grey";' 'export const saved = 42;' > checkout/src/view.ts
cp checkout/src/view.ts original
cat > cases.json <<'CASES'
{"kind":"text","cases":[
 {"name":"old","path":"src/view.ts","literal":"Grey","before":1,"after":0},
 {"name":"new","path":"src/view.ts","literal":"Gray","before":0,"after":1},
 {"name":"preserve","path":"src/view.ts","literal":"saved = 42","before":1,"after":1}
]}
CASES
cat > inspect <<'ACTIONS'
{"op":"inspect","path":"src/view.ts"}
{"op":"finish","answer":"Declared in view.ts.","refs":["s1"]}
ACTIONS
cat > actions <<'ACTIONS'
{"op":"inspect","path":"src/view.ts"}
{"op":"change","base":"r0","edits":[{"span":"s1","old":"Grey","new":"Blue"}]}
{"op":"inspect","path":"src/view.ts"}
{"op":"change","base":"r1","edits":[{"span":"s2","old":"Blue","new":"Gray"}]}
ACTIONS
check_result() {
  if ! grep -q '"status":"'"$1"'"' "$2" || [ "$(grep -c '"event":"terminal"' "$2")" != 1 ]; then
    tail -c 700 "$2"
    exit 1
  fi
}
nymcode --version > nymcode-version.txt
cat nymcode-version.txt
nymcode login --help > login-help.txt
grep -q -- '--no-browser' login-help.txt
grep -q -- '--enable-plan' login-help.txt
nymcode models --help > models-help.txt
grep -q -- '--account' models-help.txt
if nymcode --json login > denied.jsonl; then exit 1; else test "$?" = 2; fi
check_result blocked denied.jsonl
echo 'ChatGPT sign-in help and noninteractive denial passed'
nymcode doctor
nymcode --state state --json ask 'Find the label' --provider session --base checkout --context src < inspect > ask.jsonl || { tail -c 650 ask.jsonl; exit 1; }
check_result answered ask.jsonl
grep -q '"line":1' ask.jsonl
echo 'Investigation and versioned citation passed'
# Historical alpha.6 carriers predate optional tool selection. The package
# verifier requires the following markers for alpha.7 and later previews.
if ! grep -Eq '^nymcode 5[.]0[.]0-alpha[.][1-6][[:space:]]*$' nymcode-version.txt; then
  cat > SKILL.md <<'SKILL'
---
name: label-review
description: Inspect the two selected lines.
---
PreserveThisPrivateNote
SKILL
  cat > source.json <<'PACK'
{"schema":"bolt.extension/1","name":"source","tools":[
 {"name":"definition","description":"Find one definition.","program":"const r = await tools.search({query:input.query}); if (r.matches !== 1) { return r.matches; } const h = r.hits[0]; return await tools.read({path:h.path,start:h.line,end:h.line});"}
]}
PACK
  nymcode --json skills --base checkout --skill SKILL.md --code-mode --extension source.json > preview.jsonl
  check_result answered preview.jsonl
  grep -Eq '"id":"[a-f0-9]{64}","name":"label-review"' preview.jsonl
  grep -Fq '"name":"source.definition"' preview.jsonl
  if grep -Eq 'PreserveThisPrivateNote|Inspect the two selected lines|await tools' preview.jsonl; then exit 1; fi
  echo 'Skill selection and private preview passed'

  nymcode --json --no-history code --base checkout --read src/view.ts --program 'return await tools.workspace({});' > code.jsonl
  check_result answered code.jsonl
  grep -Fq '"advisory":true,"calls":1' code.jsonl
  grep -Fq '"editable":false,"path":"src/view.ts"' code.jsonl

  # Put the nested JSON on stdin so Wine and native shells see identical bytes.
  cat > addon-actions <<'ACTIONS'
{"op":"run","name":"code","input":"return await tools.extension({name:\"source.definition\",input:{query:\"Grey\"}});"}
{"op":"run","name":"extension","input":"{\"name\":\"source.definition\",\"input\":{\"query\":\"saved\"}}"}
{"op":"finish","answer":"Both declarations are in view.ts.","refs":["s1","s2"]}
ACTIONS
  nymcode --state state --json ask 'Find the label and saved value' --max-decisions 3 --provider session \
    --base checkout --read src/view.ts --skill SKILL.md --code-mode --extension source.json \
    < addon-actions > addons.jsonl || { tail -c 650 addons.jsonl; exit 1; }
  check_result answered addons.jsonl
  test "$(grep -c 'PreserveThisPrivateNote' addons.jsonl)" = 1
  grep -q '"event":"decision_required".*PreserveThisPrivateNote' addons.jsonl
  test "$(grep -c '"event":"observation"' addons.jsonl)" = 2
  grep -q '"advisory":true,"calls":3,"tool":"code".*"span":"s1".*Grey' addons.jsonl
  grep -q '"advisory":true,"calls":2,"tool":"extension".*"span":"s2".*saved = 42' addons.jsonl
  grep -q '"event":"terminal".*"code_mode":true.*"name":"label-review".*"line":1.*"line":2' addons.jsonl
  cmp original checkout/src/view.ts
  echo 'Code Mode, extension lookup and two citations passed'

  if ! grep -Eq '^nymcode 5[.]0[.]0-alpha[.][1-7][[:space:]]*$' nymcode-version.txt; then
    nymcode --json --no-history code --base checkout --read src/view.ts --extension source.json \
      --call source.definition --input '{"query":"Grey"}' > direct.jsonl
    check_result answered direct.jsonl
    grep -Fq '"advisory":true,"calls":2,"name":"source.definition"' direct.jsonl
    grep -q '"tool":"extension".*"editable":false.*"path":"src/view.ts".*"span":"s1".*Grey' direct.jsonl
    if grep -Fq '"code_mode":true' direct.jsonl; then exit 1; fi
    echo 'Direct extension invocation under read-only selection passed'

    nymcode --state history --json session new --base checkout > created.jsonl
    check_result answered created.jsonl
    session=$(sed -n 's/.*"session":"\([a-f0-9]\{32\}\)".*/\1/p' created.jsonl)
    test "${#session}" = 32
    nymcode --state history --json ask 'Locate the declaration' --provider session --session "$session" \
      --base checkout --read src/view.ts < inspect > turn.jsonl
    check_result answered turn.jsonl
    latest=$(tail -n 1 turn.jsonl | sed -n 's/.*"task":"\([a-f0-9]\{32\}\)".*/\1/p')
    test "${#latest}" = 32
    nymcode --state history --json sessions --base checkout --limit 1 > page.jsonl
    check_result answered page.jsonl
    grep -Fq '"context_restored":false,"current":false,"effects_replayed":0,"freshness":"historical","grants_restored":0,"incomplete":false' page.jsonl
    grep -Fq '"sessions":[{"latest":"'"$latest"'","recorded":"answered","session":"'"$session"'","turns":1}]' page.jsonl
    nymcode --state history --json session "$session" --base checkout > replay.jsonl
    check_result answered replay.jsonl
    grep -Fq '"journals_checked":1,"latest":"'"$latest"'"' replay.jsonl
    echo 'Project session navigation and latest checkpoint passed'
  fi

  # Probe without a launcher descriptor or a running MCP service.
  unset NYMCODE_MCP_FD
  if nymcode --json mcp-probe --base checkout </dev/null > mcp.jsonl; then exit 1; else test "$?" = 2; fi
  check_result blocked mcp.jsonl
  test "$(grep -c '"schema":"bolt.event/1"' mcp.jsonl)" = 1
  if grep -Fq '"inventory":' mcp.jsonl; then exit 1; fi
  if grep -Fq 'via NYMCODE_MCP_FD.' mcp.jsonl; then
    echo 'MCP preflight blocked without launcher descriptor'
  elif grep -Fq 'MCP socketpair channel is unavailable on this platform.' mcp.jsonl; then
    echo 'MCP preflight blocked on unsupported platform'
  else
    exit 1
  fi
fi
cat > batch <<'ACTIONS'
{"op":"inspect","queries":["Grey","saved","missing","export const"],"include_line":true}
{"op":"finish","answer":"Both selected declarations were checked.","refs":["s1","s2"]}
ACTIONS
nymcode --state state --json ask 'Locate declarations' --max-decisions 2 --provider session --base checkout --context src < batch > batch.jsonl || { tail -c 650 batch.jsonl; exit 1; }
check_result answered batch.jsonl
test "$(grep -c '"event":"observation"' batch.jsonl)" = 1
grep -q '"matches":0' batch.jsonl
grep -q '"matches":2' batch.jsonl
grep -q '"span":"s2"' batch.jsonl
echo 'Four independent literal searches passed'
cat > repair <<'ACTIONS'
{"op":"inspect","queries":["Grey","saved = 42","missing"],"include_line":true}
{"op":"change","base":"r0","edits":[{"span":"s1","old":"Grey","new":"Gray"}]}
ACTIONS
nymcode --state state --json fix 'Correct label' --max-decisions 2 --provider session --base checkout --scope src --contract cases.json < repair > repair.jsonl || { tail -c 650 repair.jsonl; exit 1; }
check_result verified repair.jsonl
grep -q '"editable":true' repair.jsonl
grep -q '"decisions":2' repair.jsonl
grep -q '"checks":2' repair.jsonl
cmp checkout/src/view.ts original
echo 'Grouped search and exact private repair passed'
cat > direct <<'ACTIONS'
{"op":"change","base":"r0","edits":[{"span":"s1","old":"Grey","new":"Gray"}]}
ACTIONS
nymcode --state state --json fix 'Correct label' --max-decisions 1 --provider session --base checkout --scope src --contract cases.json --focus src/view.ts < direct > focus.jsonl || { tail -c 650 focus.jsonl; exit 1; }
check_result verified focus.jsonl
grep -q '"decisions":1' focus.jsonl
grep -q '"checks":2' focus.jsonl
cmp checkout/src/view.ts original
echo 'Focused first decision and two checks passed'
# One submitted edit from preselected search hits, identical to the
# ordinary inspect/change pair. Test the actual single-line private span.
nymcode --state state --json fix 'Correct label' --max-decisions 1 --provider session --base checkout --scope src --contract cases.json --focus-query Grey --focus-query 'saved = 42' < direct > selected.jsonl || { tail -c 650 selected.jsonl; exit 1; }
check_result verified selected.jsonl
grep -q '"decisions":1' selected.jsonl
grep -q '"checks":2' selected.jsonl
grep -q '"span":"s1"' selected.jsonl
grep -q '"span":"s2"' selected.jsonl
for label in focus selected; do
  sed -n 's/.*"patch_digest":"\([a-f0-9]*\)".*/\1/p' "$label.jsonl" > "$label.sha"
done
test -s selected.sha
cmp focus.sha selected.sha
echo 'Preselected searches and identical private patch passed'
# Only the TypeScript filename may be returned, and no file content.
mkdir -p names/src
cp original names/src/view.ts
printf '%s\n' 'do not display' > names/src/ignored.py
nymcode --json files --base names --context src --glob '*.ts' --limit 256 > names.jsonl
check_result answered names.jsonl
grep -Fq '"paths":["src/view.ts"]' names.jsonl
grep -q '"source_bytes":0' names.jsonl
grep -q '"contents_checked":false' names.jsonl
if grep -Eq 'ignored[.]py|do not display|Grey' names.jsonl; then exit 1; fi
nymcode --json read src/view.ts --lines 2,1 --base names > spans.jsonl
check_result answered spans.jsonl
grep -q '"start":2.*saved = 42.*"start":1.*Grey' spans.jsonl
echo 'Filtered name listing and ordered line ranges passed'
# Exercise the deletion-only grant and independently replay the exported diff.
printf '%s\n' '// retired' > names/src/retired.ts
cp names/src/retired.ts retained
cat > removal.json <<'CASES'
{"kind":"text","cases":[
 {"name":"retire","path":"src/retired.ts","measure":"presence","before":1,"after":0},
 {"name":"preserve","path":"src/view.ts","literal":"saved = 42","before":1,"after":1}
]}
CASES
cat > remove_private <<'ACTIONS'
{"op":"change","base":"r0","edits":[{"span":"s1","delete":true}]}
ACTIONS
nymcode --state state --json fix 'Retire the duplicate' --max-decisions 1 --provider session --base names --read src/view.ts --delete src/retired.ts --contract removal.json --focus src/retired.ts < remove_private > removed.jsonl || { tail -c 650 removed.jsonl; exit 1; }
check_result verified removed.jsonl
grep -q '"deletable":true' removed.jsonl
removed=$(sed -n '1s/.*"task":"\([a-f0-9]*\)".*/\1/p' removed.jsonl)
test "${#removed}" -eq 32
nymcode --state state --json export "$removed" --out removed-bundle --with-undo > removed-export.jsonl
check_result answered removed-export.jsonl
test -s removed-bundle/undo.patch
nymcode --state state --json check --base names --read src/view.ts --delete src/retired.ts --contract removal.json --patch removed-bundle/change.patch > checked-removal.jsonl
check_result verified checked-removal.jsonl
grep -q '"decisions":0' checked-removal.jsonl
cmp retained names/src/retired.ts
cmp original names/src/view.ts
echo 'Private deletion and independent patch replay passed'
mkdir pages
i=0
while [ "$i" -lt 1024 ]; do
  printf '%063d\n' "$i"
  i=$((i + 1))
done > pages/first.ts
cp pages/first.ts pages/second.py
cat > reads <<'ACTIONS'
{"op":"inspect","files":["second.py","first.ts"]}
{"op":"finish","answer":"Read both files.","refs":["s1","s2"]}
ACTIONS
nymcode --state state --json ask 'Read both' --max-decisions 2 --provider session --base pages --context . < reads > pages.jsonl || { tail -c 650 pages.jsonl; exit 1; }
check_result answered pages.jsonl
test "$(grep -c '"event":"observation"' pages.jsonl)" = 4
grep -q '"bytes":131072' pages.jsonl
grep -q '"offset":40960' pages.jsonl
grep -q '"more":false' pages.jsonl
grep -q '"decisions":2' pages.jsonl
echo 'Grouped 128 KiB read and two citations passed'
# Use the same file and length for both observations. Only a line well
# outside the first page changes. Keep the fixture portable to BusyBox.
large_file() {
  printf '%-63s\n' LARGE_PREVIEW
  tail -n +2 pages/first.ts
  i=0
  while [ "$i" -lt 14 ]; do cat pages/first.ts; i=$((i + 1)); done
  head -n 1023 pages/first.ts
  printf '%-63s\n' "$1"
}
large_file LARGE_EDGE > pages/large.ts
nymcode --json read large.ts --base pages --bytes 13 > large.jsonl
check_result answered large.jsonl
grep -Fq '"bytes":1048576,' large.jsonl
grep -Fq '"text":"LARGE_PREVIEW"' large.jsonl
grep -Fq '"revision_scheme":"bolt.live-file/2"' large.jsonl
version=$(sed -n 's/.*"revision":"\([a-f0-9]*\)".*/\1/p' large.jsonl)
test "${#version}" -eq 64
nymcode --json search --base pages --read large.ts --expected-revision "$version" LARGE_EDGE > pinned.jsonl
check_result answered pinned.jsonl
grep -Fq '"revision":"'"$version"'"' pinned.jsonl
grep -Fq '"revision_scheme":"bolt.live-file/2"' pinned.jsonl
grep -Fq '"byte":1048512,' pinned.jsonl
grep -Fq '"line":16384,' pinned.jsonl
large_file LARGE_EDIT > pages/large.ts
if nymcode --json read large.ts --base pages --bytes 13 --expected-revision "$version" > changed.jsonl; then
  exit 1
else
  test "$?" -eq 5
fi
check_result stale changed.jsonl
if grep -Eq 'LARGE_PREVIEW|LARGE_EDIT|"page":' changed.jsonl; then exit 1; fi
echo 'Pinned 1 MiB search and withheld stale preview passed'
nymcode --state state --json fix 'Correct label' --provider session --base checkout --scope src --contract cases.json < actions > fix.jsonl || { tail -c 650 fix.jsonl; exit 1; }
check_result verified fix.jsonl
grep -q '"edits":2' fix.jsonl
grep -q '"checks":3' fix.jsonl
task=$(sed -n '1s/.*"task":"\([a-f0-9]*\)".*/\1/p' fix.jsonl)
test "${#task}" -eq 32
echo 'Two private revisions and three checks passed'
head -n 2 actions > first
if nymcode --state state --json fix 'Correct label' --provider session --base checkout --scope src --contract cases.json --max-edits 1 < first > failed.jsonl; then exit 1; else test "$?" -eq 1; fi
check_result failed failed.jsonl
prior=$(sed -n '1s/.*"task":"\([a-f0-9]*\)".*/\1/p' failed.jsonl)
test "$(printf '%s' "$prior" | wc -c)" -eq 32
tail -n 2 actions | sed 's/"s2"/"s1"/g' > continued
nymcode --state state --json fix 'Correct label' --provider session --base checkout --scope src --contract cases.json --from "$prior" < continued > child.jsonl || { tail -c 650 child.jsonl; exit 1; }
check_result verified child.jsonl
grep -q "$prior" child.jsonl
grep -q '"checks":3' child.jsonl
grep -q '"decisions":2' child.jsonl
echo 'Private continuation under fresh grants and checks passed'
nymcode --state state --json review "$task" > review.jsonl
check_result verified review.jsonl
grep -q '"event":"patch"' review.jsonl
nymcode --state state --json check --candidate "$task" --base checkout --scope src --contract cases.json > candidate.jsonl
check_result verified candidate.jsonl
grep -q '"decisions":0' candidate.jsonl
grep -q '"checks":2' candidate.jsonl
grep -q "$task" candidate.jsonl
echo 'Independent recheck of retained revision passed'
nymcode --state state --json export "$task" --out bundle --with-undo > export.jsonl
check_result answered export.jsonl
test -s bundle/COMPLETE
test -s bundle/undo.patch
nymcode --state state --json verify-export "$task" --dir bundle > readback.jsonl
check_result answered readback.jsonl
echo 'Guarded export and inverse readback passed'
nymcode --state state --json check --base checkout --scope src --patch bundle/change.patch --contract cases.json > verify.jsonl
check_result verified verify.jsonl
grep -q '"decisions":0' verify.jsonl
cmp original checkout/src/view.ts
echo 'Review, export, independent check and preserved working bytes passed'
if nymcode --state state --json ask 'Deny' --base checkout --file ../cases.json --provider session < inspect > denied.jsonl; then exit 1; else test "$?" -eq 2; fi
check_result blocked denied.jsonl
printf '%s\n' 'let later = 1;' >checkout/src/extra.ts
if nymcode --state state --json review "$task" > stale.jsonl; then exit 1; else test "$?" -eq 5; fi
check_result stale stale.jsonl
echo 'Denied traversal and stale directory checks passed'
echo NYMCODE-PORTABLE-PASS
