(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const options = {
    terminal: [["bh", "bh"], ["chat", "bh chat"], ["tui", "bh tui"]],
    search: [["large", "32 MiB file"], ["medium", "8 MiB file"], ["small", "128 KiB file"], ["tree", "8,192 files · 4 MiB"]],
    read: [["excerpts", "32 MiB file"]]
  };
  const tools = {
    terminal: [["trial", "Bolt"], ["control", "Earlier Bolt"]],
    search: [["group", "Bolt"], ["codex4", "Codex + rg"], ["rg4", "Direct rg"]],
    read: [["bolt", "Bolt"], ["codex", "Codex + sed"], ["sed", "Direct sed"]]
  };
  const colors = ["#bdff49", "#a69bff", "#78c8ef"];
  const tasks = {terminal: "Time to first prompt", search: "Four literal searches", read: "Eight file excerpts"};
  const buttons = [...document.querySelectorAll("[data-kind]")];
  const switches = [...document.querySelectorAll("[data-stat]")];
  const condition = $("condition");
  const input = $("inspect");
  const hint = $("hover").textContent;
  const fmt = n => (n/1e6).toFixed(2);
  const rank = (data, n) => [...data].sort((a,b) => a-b)[n-1];
  let kind, series, max;
  let percentile = 50;

  function text(tag, label, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = label;
    return node;
  }

  function label(arm) {
    const node = text("span", arm.name, "label");
    node.style.setProperty("--ink", arm.color);
    node.prepend(document.createElement("i"));
    return node;
  }

  function summarize() {
    for (const button of switches)
      button.setAttribute("aria-pressed", String(Number(button.dataset.stat) === percentile));
    $("central").textContent = fmt(rank(series[0].times, percentile));
    $("metric").textContent = tasks[kind];
    const rows = series.map(arm => {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.append(label(arm));
      tr.append(th);
      for (const p of [50,95]) {
        const td = text("td", fmt(rank(arm.times, p))+" ms");
        if (p === percentile) td.setAttribute("aria-current","true");
        tr.append(td);
      }
      return tr;
    });
    $("rows").replaceChildren(...rows);
  }

  function detail(data, id) {
    const [bolt, comparison, direct] = series;
    const winCount = bolt.times.filter((v,i) => v < comparison.times[i]).length;
    const winner = [...series].sort((a,b) => rank(a.times,50)-rank(b.times,50))[0].name;
    if (kind === "terminal") {
      const memory = (rank(data.memory, 50)/1024).toFixed(2);
      $("scope").textContent = memory + " MiB median PSS at the prompt";
      $("title").textContent = "What changed?";
      $("detail").textContent = "Bolt opened the terminal sooner in "+winCount+" of 100 pairs. Build 77b59e8 opens an empty chat without running the argument parser. The earlier build was b4b56f4. Both honor the same permissions. We timed launch through the last cursor move. The first file preview alone took longer in the new build, even though the combined active time fell. PSS measures the process’s proportional share of resident memory.";
    } else {
      $("scope").textContent = "Bolt finished ahead of Codex in "+winCount+" of 100 pairs";
      $("title").textContent = "What ran?";
      const faster = winner+" had the lowest median. ";
      const workload = kind === "search"
        ? "Bolt’s /find-all checked four literals together in a warm terminal. Codex ran one ripgrep command with four threads. "+direct.name+" ran it outside Codex. "+(id === "tree" ? "This earlier tree test used Bolt build 8271136. " : "This single-file test used Bolt build b4b56f4. ")
        : "A fresh Bolt process read eight ranges in one request. We compared that with one sed invocation through Codex and the same command run directly. All three returned the same 2,048 bytes. The Bolt build was b4b56f4. ";
      $("detail").textContent = faster + workload + "Both Bolt tests screen the source and recheck every selected byte. The direct tools perform less work.";
    }
  }

  function inspect(visible) {
    const index = Number(input.value)-1;
    const name = "Run "+(index+1)+" · "+series.map(a => a.name+" "+fmt(a.times[index])+" ms").join(" · ");
    input.setAttribute("aria-valuetext", name);
    $("hover").textContent = visible ? name : hint;
    const cursor = $("cursor");
    cursor.hidden = !visible;
    if (!visible) return;
    cursor.style.left = index/99*100+"%";
    cursor.replaceChildren(...series.map(arm => {
      const dot = document.createElement("i");
      dot.style.top = 100*(1-arm.times[index]/max)+"%";
      dot.style.background = arm.color;
      return dot;
    }));
  }

  function draw() {
    const data = timings[condition.value];
    series = tools[kind].map(([key,name],i) => ({name,times: data[key], color: colors[i]}));
    const peak = Math.max(...series.flatMap(a => a.times))/1e6;
    // Keep a shared linear scale. Even a single slow trial stays visible.
    const magnitude = 10**Math.floor(Math.log10(peak/4));
    const step = Math.ceil(peak/(4*magnitude))*magnitude;
    max = 4*step*1e6;
    $("grid").replaceChildren(...[4,3,2,1,0].map(n => {
      const tick = document.createElement("div");
      tick.style.top = (4-n)*25+"%";
      tick.append(text("span", Number((n*step).toFixed(2))+(n===4?" ms":"")));
      return tick;
    }));
    $("legend").replaceChildren(...series.map(label));
    $("trace").replaceChildren(...[...series].reverse().map(arm => {
      const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
      line.setAttribute("points",arm.times.map((t,i) => (i*10)+","+(220*(1-t/max)).toFixed(2)).join(" "));
      line.setAttribute("fill","none");
      line.setAttribute("stroke",arm.color);
      line.setAttribute("stroke-width",arm === series[0] ? "2" : "1.3");
      line.setAttribute("vector-effect","non-scaling-stroke");
      line.setAttribute("stroke-linejoin","round");
      return line;
    }));
    input.value = 1;
    inspect(false);
    detail(data, condition.value);
    summarize();
  }

  function choose(task) {
    if (kind === task) return;
    kind = task;
    for (const button of buttons) button.setAttribute("aria-pressed", String(button.dataset.kind === kind));
    $("pick").hidden = options[kind].length === 1;
    $("axis").textContent = kind === "terminal" ? "Launch" : "Input";
    condition.replaceChildren(...options[kind].map(([id, label]) => new Option(label,id)));
    draw();
  }

  for (const b of buttons) b.addEventListener("click", () => choose(b.dataset.kind));
  for (const b of switches) b.addEventListener("click", () => {
    percentile = Number(b.dataset.stat);
    summarize();
  });
  condition.addEventListener("change", draw);
  input.addEventListener("pointermove", event => {
    if (event.pointerType !== "mouse") return;
    const box = input.getBoundingClientRect();
    input.value = 1 + Math.round((event.clientX - box.left) / box.width * 99);
    inspect(true);
  });
  input.addEventListener("pointerleave", () => inspect(input.matches(":focus-visible")));
  input.addEventListener("input", () => inspect(true));
  input.addEventListener("focus", () => inspect(true));
  input.addEventListener("blur", () => inspect(false));
  choose("terminal");
  $("lab").hidden = false;
})();
