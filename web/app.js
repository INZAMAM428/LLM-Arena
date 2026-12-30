const $ = (id) => document.getElementById(id),
  colors = ["#367ae8", "#8b64d9", "#119579", "#d97706", "#c74665", "#437784"];
let run,
  timer,
  limit = 10,
  selected,
  epoch = 0;
function add(parent, tag, value, cls) {
  const el = document.createElement(tag);
  if (value != null) el.textContent = value;
  if (cls) el.className = cls;
  parent.append(el);
  return el;
}
const human = (n) => (n == null ? "—" : (n / 1048576).toFixed(0) + " MiB");
const fmt = (n, k = 0) => (n == null ? "—" : n.toFixed(k));
const short = (m) =>
  m.info.name.replace(/-instruct-q4_k_m$/i, "").replace(/^qwen/i, "Qwen");
const outcome = (r) =>
  r.error ? "Error" : r.correct ? "Correct" : "Incorrect";
const active = () => ["running", "queued"].includes(run.state);
function identity(tr, m) {
  const td = add(tr, "td");
  td.style.setProperty("--color", colors[run.models.indexOf(m)]);
  add(td, "i", null, "dot");
  td.append(short(m));
  td.title = m.info.name;
  return td;
}
async function api(url, body) {
  const res = await fetch(
    "/api/" + url,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Arena": "1" },
          body: JSON.stringify(body),
        }
      : {},
  );
  const data = await res.json();
  if (!res.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "Check the benchmark settings.",
    );
  return data;
}
function render() {
  $("tag").textContent =
    selected === "reference"
      ? "Reference run  /  Measured on CPU"
      : "Local run  /  " + run.id.slice(0, 8);
  $("meta").replaceChildren();
  for (const t of [
    run.state,
    run.models.length + " models",
    run.tasks.length + " tasks",
    run.settings.repeats + "× per task",
    run.done + " / " + run.total + " attempts",
    run.platform.os + " · " + run.platform.arch,
  ])
    add($("meta"), t === run.state ? "b" : "span", t);
  $("live").hidden = !active();
  $("progress").max = run.total;
  $("progress").value = run.done;
  $("history").disabled = $("new").disabled = active();
  $("warning").textContent = [
    run.error,
    ...run.models.map((m) => m.error && m.info.name + " · " + m.error),
    run.done < run.total ? "Partial scores reflect attempted tasks only." : "",
  ]
    .filter(Boolean)
    .join(" ");
  const metric = $("sort").value,
    sign = metric.endsWith("_ms") ? 1 : -1;
  const value = (m) =>
    m.summary[metric] == null ? Infinity : sign * m.summary[metric];
  const sorted = [...run.models].sort((a, b) => value(a) - value(b));
  $("board").replaceChildren();
  $("matrix").replaceChildren();
  $("details").replaceChildren();
  const head = add($("matrix"), "tr");
  for (const h of ["Model", ...run.settings.categories]) add(head, "th", h);
  add(
    $("details"),
    "p",
    "Strict answers only. Errors count as incorrect. Latency excludes setup, warmup and runtime errors. Memory shows peak process RSS for llama.cpp and loaded model size for Ollama.",
  );
  add(
    $("details"),
    "p",
    run.started +
      " · Seed " +
      run.settings.seed +
      " · Suite " +
      run.suite_sha256,
  );
  for (const m of sorted) {
    const s = m.summary,
      i = m.info,
      tr = add($("board"), "tr");
    add(identity(tr, m), "small", i.backend + " · " + m.status);
    const cell = add(tr, "td"),
      bar = add(cell, "span", null, "bar");
    bar.style.setProperty("--color", colors[run.models.indexOf(m)]);
    add(bar, "i").style.width = (s.accuracy || 0) * 100 + "%";
    add(cell, "strong", s.count ? fmt(s.accuracy * 100, 1) + "%" : "—");
    for (const v of [
      s.correct + " / " + s.count,
      fmt(s.p50_ms),
      fmt(s.p95_ms),
      fmt(s.tokens_s, 1),
      human(i.peak_rss_bytes ?? i.loaded_bytes),
      s.errors,
    ])
      add(tr, "td", v);
    add(
      $("details"),
      "p",
      [
        i.name,
        i.runtime_version,
        "Setup " + fmt(m.setup_ms) + " ms",
        "Warmup " + fmt(m.warmup_ms) + " ms",
        i.digest,
      ]
        .filter(Boolean)
        .join(" · "),
    );
    const row = add($("matrix"), "tr");
    identity(row, m);
    for (const cat of run.settings.categories) {
      const c = s.categories[cat];
      const btn = add(
        add(row, "td"),
        "button",
        c ? c.correct + " / " + c.count : "—",
        "level" + (c ? Math.ceil((4 * c.correct) / c.count) : 0),
      );
      btn.disabled = !c;
      btn.title = short(m) + " · " + cat;
      btn.onclick = () => {
        filters(m.key, cat);
        $("review").scrollIntoView();
      };
    }
  }
  review();
}
function filters(model = "", group = "") {
  $("model").value = model;
  $("group").value = group;
  $("outcome").value = "";
  limit = 10;
  review();
}
function records() {
  const tasks = new Map(run.tasks.map((t) => [t.id, t]));
  return run.models.flatMap((m) =>
    m.rows.map((r) => ({ m, r, t: tasks.get(r.id) })),
  );
}
function review() {
  const rows = records().filter(
    ({ m, r }) =>
      (!$("model").value || m.key === $("model").value) &&
      (!$("group").value || r.category === $("group").value) &&
      (!$("outcome").value || outcome(r) === $("outcome").value),
  );
  $("answers").replaceChildren();
  $("count").textContent = "(" + rows.length + ")";
  if (!rows.length) add($("answers"), "p", "No matching responses.");
  for (const { m, r, t } of rows.slice(0, limit)) {
    const a = add($("answers"), "article"),
      top = add(a, "div", null, "flex");
    add(top, "span", outcome(r), outcome(r).toLowerCase());
    add(
      top,
      "small",
      [
        short(m),
        r.category,
        r.id,
        "Repeat " + r.repeat,
        fmt(r.latency_ms) + " ms",
        r.finish,
      ]
        .filter(Boolean)
        .join(" · "),
    );
    add(a, "b", t.prompt);
    const pair = add(a, "div", null, "pair");
    for (const [name, value] of [
      [
        "Expected",
        typeof t.expected === "string"
          ? t.expected
          : JSON.stringify(t.expected),
      ],
      [r.error ? "Runtime error" : "Model response", r.error || r.answer],
    ]) {
      const box = add(pair, "div");
      add(box, "small", name);
      add(box, "pre", value);
    }
  }
  $("more").hidden = limit >= rows.length;
}
async function load(id, fresh = true) {
  clearTimeout(timer);
  const seq = ++epoch;
  try {
    const result = await api("runs/" + id);
    if (seq !== epoch) return;
    run = result;
    selected = id;
    $("alert").textContent = "";
    if (fresh) {
      $("model").replaceChildren(
        new Option("All models", ""),
        ...run.models.map((m) => new Option(short(m), m.key)),
      );
      $("group").replaceChildren(
        new Option("All tasks", ""),
        ...run.settings.categories.map((c) => new Option(c, c)),
      );
      $("outcome").value = "";
      limit = 10;
      $("stop").disabled = false;
    }
    render();
    if (active()) timer = setTimeout(() => load(id, false), 850);
    else if (!fresh) await historyList(id);
  } catch (e) {
    $("alert").textContent = e.message;
    timer = setTimeout(() => load(id, fresh), 3000);
  }
}
async function historyList(id) {
  const items = await api("history");
  $("history").replaceChildren(
    ...items.map(
      (x) =>
        new Option(
          x.id === "reference"
            ? "CPU reference · 3 models"
            : new Date(x.date).toLocaleString() + " · " + x.state,
          x.id,
        ),
    ),
  );
  $("history").value = id || items[0].id;
}
$("history").onchange = () => load($("history").value);
$("sort").onchange = render;
for (const id of ["model", "group", "outcome"])
  $(id).onchange = () => {
    limit = 10;
    review();
  };
$("reset").onclick = () => filters();
$("more").onclick = () => {
  limit += 10;
  review();
};
$("stop").onclick = async () => {
  try {
    await api("runs/" + selected + "/stop", {});
    $("stop").disabled = true;
  } catch (e) {
    $("alert").textContent = e.message;
  }
};
function check(parent, name, value, text, checked) {
  const label = add($(parent), "label"),
    input = add(label, "input");
  Object.assign(input, { type: "checkbox", name, value, checked });
  label.append(" " + text);
}
$("new").onclick = async () => {
  $("issue").textContent = "";
  $("choices").textContent = "Looking for models…";
  $("groups").replaceChildren();
  $("start").disabled = true;
  $("dialog").showModal();
  try {
    const { models, groups } = await api("catalog");
    $("choices").replaceChildren();
    for (const [k, m] of Object.entries(models))
      check("choices", "models", k, m.name + " · " + m.backend, false);
    for (const [k, n] of Object.entries(groups))
      check("groups", "categories", k, k + " (" + n + ")", true);
    if (!Object.keys(models).length)
      add(
        $("choices"),
        "p",
        "No models detected. Start Ollama with a downloaded model, or put GGUF files in models/ and install llama-server. Reopen this panel to refresh.",
      );
    else $("start").disabled = false;
  } catch (e) {
    $("issue").textContent = e.message;
  }
};
$("close").onclick = () => $("dialog").close();
$("options").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  $("start").disabled = true;
  try {
    const { id } = await api("runs", {
      models: f.getAll("models"),
      categories: f.getAll("categories"),
      repeats: +f.get("repeats"),
      seed: +f.get("seed"),
    });
    $("dialog").close();
    await historyList(id);
    await load(id);
  } catch (e) {
    $("issue").textContent = e.message;
  } finally {
    $("start").disabled = false;
  }
};
function download(ext, data) {
  const url = URL.createObjectURL(
    new Blob([data], {
      type: ext === "json" ? "application/json" : "text/csv;charset=utf-8",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "arena-" + run.id + "." + ext;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}
$("json").onclick = () => download("json", JSON.stringify(run, null, 2));
$("csv").onclick = () => {
  const rows = [
    [
      "model",
      "task",
      "group",
      "repeat",
      "prompt",
      "expected",
      "response",
      "correct",
      "error",
      "latency_ms",
      "tokens",
      "decode_s",
      "finish",
    ],
  ];
  for (const { m, t, r } of records())
    rows.push([
      m.info.name,
      r.id,
      r.category,
      r.repeat,
      t.prompt,
      typeof t.expected === "string" ? t.expected : JSON.stringify(t.expected),
      r.answer,
      r.correct,
      r.error,
      r.latency_ms,
      r.tokens,
      r.decode_s,
      r.finish,
    ]);
  const quote = (x) =>
    '"' +
    String(x ?? "")
      .replace(/^\s*[=+@-]/, (s) => "'" + s)
      .replaceAll('"', '""') +
    '"';
  download("csv", rows.map((row) => row.map(quote).join(",")).join("\r\n"));
};
historyList()
  .then(() => load($("history").value))
  .catch((e) => ($("alert").textContent = e.message));
