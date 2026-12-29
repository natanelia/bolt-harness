(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  // Each view declares available metrics. Keep unlike measurements separate.
  // A null series denotes an unavailable result, never a zero-length bar.
  const measures = {
    evidence_ns: {
      label: "Evidence", title: "Time to source evidence", divisor: 1e6, unit: "ms",
      note: "We time CLI launch through the scripted provider’s second decoded request. We verify the whole file byte for byte."
    },
    answer_ns: {
      label: "Answer", title: "Time to answer", divisor: 1e6, unit: "ms",
      note: "Timing ends when the output reader receives the complete answer line. Buffered output can arrive just after the process exits."
    },
    result_ns: {
      label: "Result", title: "Time to CLI result", divisor: 1e6, unit: "ms",
      note: "Timing ends at NymCode’s verified private receipt or another CLI’s final scripted answer. Export and independent grading happen later."
    },
    edit_ack_ns: {
      label: "Edit status", title: "Edit acknowledged", divisor: 1e6, unit: "ms",
      note: "For NymCode, we time the first change event. For the other CLIs, we time the scripted provider’s receipt of the edit tool result. The final answer can arrive later."
    },
    artifact_ns: {
      label: "Artifact", title: "Time to artifact", divisor: 1e6, unit: "ms",
      note: "After exit, the driver collects the edited file or invokes NymCode again to export its patch and inverse. Timing includes that work. Independent grading follows."
    },
    wall_ns: {
      label: "Wall time", title: "Launch to exit", divisor: 1e6, unit: "ms",
      note: "Timing includes process startup, argument handling, output and exit. Sandbox setup and terminal rendering are outside the interval."
    },
    maxrss_kib: {
      label: "Peak RSS", title: "Peak resident memory", divisor: 1024, unit: "MiB",
      note: "Linux reports a process peak at exit. The largest child can set this figure. It cannot measure simultaneous usage across the process tree."
    },
    screen_ns: {
      label: "Screen", title: "First interactive screen", divisor: 1e6, unit: "ms",
      note: "Timing ends when the terminal receives enough output to identify an editor or a sign-in choice. It excludes display rendering and sign-in."
    },
    first_byte_ns: {
      label: "First byte", title: "First terminal byte", divisor: 1e6, unit: "ms",
      note: "The first terminal byte can be a control sequence that appears well before the terminal has any readable text."
    },
    pss_kib: {
      label: "PSS", title: "Memory at the first screen", divisor: 1024, unit: "MiB",
      note: "A separate run samples the CLI and its helpers after the screen or warning appears. Proportional set size (PSS) divides shared pages among processes. We show percentiles only for clients with all 100 samples."
    },
    wait4_maxrss_kib: {
      label: "Peak RSS", title: "Peak resident memory", divisor: 1024, unit: "MiB",
      note: "Linux reports peak resident memory through the forced stop after the observed screen. It cannot measure simultaneous usage across the process tree."
    }
  };
  const scopes = {
    "read-task": "Find the value of LABEL in a 2,204-byte Python file. A local script stands in for the model.",
    "edit-task": "Change LABEL from Grey to Gray and preserve FALLBACK. NymCode uses two scripted replies. The other clients use three. We independently check the exact output bytes.",
    terminal: "We count editors and sign-in choices as interactive screens. Offline warnings get a separate diagnostic time."
  };
  const editNotes = {
    wall_ns: "Timing includes startup, reading, editing and shutdown. The artifact measurement also includes collection after exit and NymCode’s separate export.",
    maxrss_kib: "Linux reports a process peak for the editing command. This excludes NymCode’s separate export and cannot measure simultaneous usage across the process tree."
  };
  const compact = {"read-task": "Read", "edit-task": "Edit", terminal: "Screen", first_byte_ns: "Byte", wait4_maxrss_kib: "RSS", wall_ns: "Wall", maxrss_kib: "RSS"};
  const studies = [previewCli.commands, alpha11Cli.commands, alpha10Cli.commands, releaseCli.commands, currentTimings.commands, timings.commands];
  const picker = byId("study");
  let views = studies[0];
  const number = new Intl.NumberFormat("en-US", {minimumFractionDigits: 3, maximumFractionDigits: 3});
  const integer = new Intl.NumberFormat("en-US");
  let view = views[0];
  let metric = view.metrics[0];

  function element(tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function shape(tag, attributes) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    return node;
  }

  function select(group, key) {
    for (const button of group.children) {
      button.setAttribute("aria-pressed", String(button.value === key));
    }
  }

  function readableLabel(id, label) {
    if (id === "version") return "Version";
    if (id === "help") return "Help";
    return label;
  }

  function controls(group, options, selected, onChange) {
    group.toggleAttribute("data-five", options.length >= 5);
    group.replaceChildren(...options.map(({id, label}) => {
      const button = element("button", readableLabel(id, label));
      if (options.length >= 5 && compact[id]) {
        button.setAttribute("aria-label", label);
        button.replaceChildren(element("span", label, "full-label"), element("span", compact[id], "short-label"));
      }
      button.type = "button";
      button.value = id;
      button.setAttribute("aria-controls", "observations");
      button.addEventListener("click", () => {
        if (button.getAttribute("aria-pressed") === "true") return;
        select(group, id);
        onChange(id);
      });
      return button;
    }));
    select(group, selected);
    group.onkeydown = event => {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      event.preventDefault();
      const buttons = [...group.children];
      const step = event.key === "ArrowRight" ? 1 : -1;
      const next = buttons[(buttons.indexOf(event.target) + step + buttons.length) % buttons.length];
      next.focus();
      next.click();
    };
  }

  // A common log axis keeps individual runs visible across three orders of
  // magnitude. Recompute from *all* observations, including the slowest runs.
  function axis(values) {
    const low = Math.floor(Math.log10(Math.min(...values)));
    const high = Math.max(low + 1, Math.ceil(Math.log10(Math.max(...values)) * 2) / 2);
    const position = n => (100 * (Math.log10(n) - low) / (high - low)).toFixed(4) + "%";
    const ticks = [];
    for (let power = low; power <= high; power++) {
      const value = 10 ** power;
      const tick = element("span", value.toLocaleString("en-US"));
      tick.style.left = position(value);
      ticks.push(tick);
    }
    byId("axis-ticks").replaceChildren(...ticks);
    return position;
  }

  function plot(values, median, p95, position) {
    const svg = shape("svg", {"aria-hidden": "true", class: "distribution"});
    for (const value of values) {
      const x = position(value);
      svg.append(shape("line", {x1: x, x2: x, y1: "20%", y2: "80%", class: "observation"}));
    }
    const start = position(median);
    const end = position(p95);
    svg.append(
      shape("line", {x1: start, x2: end, y1: "50%", y2: "50%", class: "interval"}),
      shape("circle", {cx: end, cy: "50%", r: 7, class: "high"}),
      shape("circle", {cx: start, cy: "50%", r: 4, class: "median"})
    );
    return svg;
  }

  function value(label, n, unit) {
    const node = element("span", "", "percentile");
    node.append(element("span", label + " ", "sr-only"), number.format(n), element("span", " " + unit, "sr-only"));
    return node;
  }

  function render() {
    const {title, divisor, unit, note} = measures[metric];
    const series = view.tools.map(tool => {
      const values = tool.series?.[metric];
      return values?.length ? values.map(v => v / divisor) : null;
    });
    const points = series.filter(Boolean).flat();
    const position = points.length ? axis(points) : null;
    if (!position) byId("axis-ticks").replaceChildren();
    const study = picker.selectedOptions[0].textContent;
    byId("quantity").replaceChildren(title, element("span", " " + unit),
      element("span", " for " + readableLabel(view.id, view.label) + ", " + study, "sr-only"));
    byId("observations").replaceChildren(...view.tools.map((tool, i) => {
      const row = element("li", "", "compare-row");
      row.dataset.tool = tool.id;
      const name = element("span", tool.name, "tool");
      const values = series[i];
      if (view.id === "terminal") {
        name.append(element("small", tool.outcome || "Unknown screen", "screen-kind"));
      } else if (view.id === "edit-task" && values) {
        name.append(element("small", tool.id === "bolt" ? "Private patch" : "Temporary file", "edit-kind"));
      } else {
        name.append(element("small", tool.version));
      }
      row.append(name);
      if (!values) {
        const message = metric === "pss_kib" ? tool.pssReason : tool.reason;
        const reason = element("span", message || "Unavailable", "unavailable");
        const dash = element("span", "—", "missing");
        dash.setAttribute("aria-hidden", "true");
        row.append(reason, dash, dash.cloneNode(true));
        return row;
      }
      const sorted = [...values].sort((a,b) => a - b);
      const p50 = sorted[Math.ceil(values.length * .5) - 1];
      const p95 = sorted[Math.ceil(values.length * .95) - 1];
      row.append(plot(values, p50, p95, position), value("Median", p50, unit), value("p95", p95, unit));
      return row;
    }));
    let explanation = note;
    if (view.id === "edit-task") explanation = editNotes[metric] || note;
    if (view.id === "read-task" && metric === "wall_ns") {
      explanation = "Timing includes startup, the file read, both scripted replies and shutdown. Setup of the sandbox, fixture and local provider happens first.";
    }
    const legend = view.rounds === 1 ? "Only one run is available. " :
      "Each tick shows one of " + view.rounds + " runs. A dot marks the median and a ring marks the 95th percentile. ";
    byId("metric-note").textContent = legend + explanation;
  }

  function changeView(id) {
    const next = views.find(item => item.id === id);
    if (view.metrics[0] !== next.metrics[0] || !next.metrics.includes(metric)) metric = next.metrics[0];
    view = next;
    byId("compare").dataset.workload = id;
    const mcp = byId("mcp-note");
    mcp.hidden = views !== releaseCli.commands;
    mcp.textContent = mcp.hidden ? "" : releaseCli.mcp;
    byId("scenario").textContent = scopes[id] || "";
    byId("scenario").hidden = !scopes[id];
    byId("profile").textContent = id === "read-task" || id === "edit-task" ? "Scripted · No inference" : "Signed out";
    controls(byId("metrics"), view.metrics.map(key => ({id: key, label: measures[key].label})), metric, key => {
      metric = key;
      render();
    });
    byId("versions").replaceChildren(...view.tools.map(tool => {
      const row = element("li", "");
      const output = tool.detail || (tool.bytes != null
        ? integer.format(tool.bytes) + " bytes · " + tool.stream
        : tool.reason || "Unavailable");
      row.append(element("span", tool.name), element("span", tool.version), element("span", output));
      return row;
    }));
    byId("output-note").textContent = "NymCode build " + view.revision + ". " +
      (view.note || "Output length varies by tool. We matched each run against that tool’s warm-up output. Preview binaries may share a version number across builds.");
    render();
  }

  // Keep workload and metric fixed when switching between independent captures.
  for (const [index, study] of studies.entries()) {
    const bolt = study[0].tools.find(tool => tool.id === "bolt");
    picker.add(new Option("NymCode " + bolt.version + " · " + study[0].revision, String(index)));
  }
  picker.selectedIndex = 0;
  picker.addEventListener("change", () => {
    views = studies[picker.selectedIndex];
    changeView(view.id);
  });
  controls(byId("commands"), views, view.id, changeView);
  byId("compare").toggleAttribute("data-expanded", views.length > 2);
  for (const description of document.querySelectorAll("[data-method]")) {
    description.hidden = !views.some(item => item.id === description.dataset.method);
  }
  changeView(view.id);
  picker.parentElement.hidden = false;
  byId("compare").hidden = false;
})();
