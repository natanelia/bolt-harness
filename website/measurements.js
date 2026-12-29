(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const options = {
    terminal: [["bh", "Default"], ["chat", "Chat"], ["tui", "Terminal"]],
    search: [["large", "32 MiB file"], ["medium", "8 MiB file"], ["small", "128 KiB file"], ["flat", "1 file · 4 MiB"], ["folder", "1,024 files · 4 MiB"], ["tree", "8,192 files · 4 MiB"]],
    read: [["excerpts", "32 MiB file"]]
  };
  const tools = {
    terminal: [["trial", "NymCode"], ["control", "Earlier NymCode"]],
    search: [["group", "NymCode"], ["codex4", "Codex + rg"], ["rg4", "Direct rg"]],
    read: [["bolt", "NymCode"], ["codex", "Codex + sed"], ["sed", "Direct sed"]]
  };
  const colors = ["#ffb18d", "#baafff", "#7fd6fc", "#87dfb7"];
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

  function detail(data, revision) {
    const [bolt, comparison, direct, parallel] = series;
    const winCount = bolt.times.filter((v,i) => v < comparison.times[i]).length;
    const winner = [...series].sort((a,b) => rank(a.times,50)-rank(b.times,50))[0].name;
    if (kind === "terminal") {
      const memory = (rank(data.memory, 50)/1024).toFixed(2);
      $("scope").textContent = memory + " MiB median PSS at the prompt";
      $("title").textContent = "What changed?";
      const delta = rank(data.memory, 50) - rank(data.controlMemory, 50);
      const change = delta === 0 ? "unchanged" : Math.abs(delta)+" KiB "+(delta > 0 ? "higher" : "lower");
      $("detail").textContent = "NymCode build "+data.revision+" reached the prompt sooner in "+winCount+
        " of 100 pairs. We timed launch through the last cursor move. Median PSS was "+change+
        " compared with build "+data.earlier+" ("+(rank(data.controlMemory,50)/1024).toFixed(2)+
        " MiB). PSS counts private pages and the process’s share of shared pages.";
    } else {
      $("scope").textContent = (parallel ? "NymCode’s default" : "NymCode")+
        " finished ahead of Codex in "+winCount+" of 100 pairs";
      $("title").textContent = "What ran?";
      const faster = winner+" had the lowest median. ";
      const extra = parallel ? "The optional three-reader search beat Codex in "+
        parallel.times.filter((v,i) => v < comparison.times[i]).length+
        " of 100 pairs. Both NymCode paths searched and rechecked all 8,192 files. " : "";
      const workload = kind === "search"
        ? "NymCode’s /find-all checked four literals together in a warm terminal. Codex ran one ripgrep command with four threads. "+direct.name+" ran it outside Codex. The download also includes one-thread runs and four separate NymCode queries. "
        : "A fresh NymCode process read eight ranges in one request. We compared that with one sed invocation through Codex and the same command run directly. All three returned the same 2,048 bytes. ";
      const rss = data.peakRssKib;
      const memory = rss ? " In 100 separate reads, NymCode’s peak RSS was "+rss.p50.toLocaleString("en-US")+
        " KiB at the median and "+rss.p95.toLocaleString("en-US")+" KiB at p95. This counts the fresh NymCode process only." : "";
      $("detail").textContent = faster + extra + workload + "NymCode build "+revision+" screens the source and rechecks the selected bytes. The direct tools perform less work." + memory;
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

  function draw(reset = true) {
    const study = studies[picker.selectedIndex];
    const data = study[condition.value];
    const arms = data.parallel
      ? [["group", "NymCode · default"], ...tools[kind].slice(1), ["parallel", "NymCode · 3 readers"]]
      : tools[kind];
    series = arms.map(([key,name],i) => ({name,times: data[key], color: colors[i]}));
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
    if (reset) input.value = 1;
    inspect(false);
    detail(data, study.bh.revision);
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
  condition.addEventListener("change", () => draw());
  const picker = $("tool-study");
  const studies = [previewCli, alpha11Cli, alpha10Cli, releaseCli, currentTimings, timings];
  for (const [index, study] of studies.entries()) {
    const bolt = study.commands[0].tools.find(tool => tool.id === "bolt");
    picker.add(new Option("NymCode " + bolt.version + " · " + study.bh.revision, String(index)));
  }
  picker.selectedIndex = 0;
  picker.addEventListener("change", () => draw(false));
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
  picker.parentElement.hidden = false;
  $("lab").hidden = false;
})();
