const $ = (s) => document.querySelector(s),
  I = (k) => icons[k] || "",
  fmt = (v) => v.toLocaleString("en-US"),
  pct = (n) => (100 * n).toFixed(1) + "%",
  usd = (n, d = 2) => (n == null ? "N/A" : "$" + n.toFixed(d)),
  secs = (n) => (n / 1000).toFixed(1) + "s",
  title = (s) =>
    s
      .replaceAll("_", " ")
      .replace(/^./, (x) => x.toUpperCase())
      .replace(/\b(sql|json|api|roi|llm)\b/gi, (x) => x.toUpperCase()),
  model = (m) =>
    ({
      "hosted-large": "Hosted Large",
      "hosted-small": "Hosted Small",
      "gemma-3-4b": "Gemma 3 4B",
      "gpt-oss-20b": "GPT-OSS 20B",
    })[m],
  agent = (n) => n + " agent" + (n == 1 ? "" : "s"),
  date = (s) =>
    new Date(s + "T12:00:00").toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
    }),
  unique = (a) => [...new Set(a)],
  sum = (r, k) => r.reduce((v, x) => v + x[k], 0),
  median = (a) => {
    a.sort((x, y) => x - y);
    let m = a.length / 2;
    return (a[Math.floor(m)] + a[Math.ceil(m) - 1]) / 2;
  };
const { exps, tasks } = DATA,
  task = (id) => tasks.find((t) => t.id == id),
  exp = (id) => exps.find((t) => t.id == id),
  colors = ["#10a998", "#ffbf27", "#778fe1", "#f18864", "#aebac9", "#8d9bb2"],
  models = ["hosted-large", "hosted-small", "gpt-oss-20b", "gemma-3-4b"],
  failNames = {
    failed_acceptance_criteria: "Criteria unmet",
    invalid_output_format: "Invalid format",
    incorrect_reasoning: "Reasoning",
    agent_communication_failure: "Agent messages",
    hallucination: "Hallucination",
    api_error: "API error",
    dependency_failure: "Dependency",
  };
let runs = DATA.runs.map(([id, e, t, m, n, f, q, c, l, tokens, tr]) => ({
  id,
  e,
  t,
  m,
  n,
  f,
  q,
  c,
  l,
  tokens,
  tr,
  category: task(t).category,
  diff: task(t).diff,
}));
const original = runs.slice(),
  nav = {
    dashboard: [
      "AI benchmark overview",
      "LayoutDashboard",
      "Compare how AI models and agent teams perform across the same benchmark.",
    ],
    experiments: [
      "Experiments",
      "FlaskConical",
      "Inspect a comparison or simulate a new experiment in your browser.",
    ],
    benchmarks: [
      "Benchmarks",
      "ListChecks",
      "Explore the 30 tasks in the Yardstick Core Benchmark.",
    ],
    traces: [
      "Execution traces",
      "Activity",
      "Select a run to inspect its task, outcome and individual agent steps.",
    ],
    failures: [
      "Failure analysis",
      "TriangleAlert",
      "Find recurring problems and inspect the runs behind each failure.",
    ],
    costs: [
      "Cost analytics",
      "ChartColumn",
      "Compare simulated API spend. Local hardware and electricity are excluded.",
    ],
    roi: [
      "ROI calculator",
      "Calculator",
      "Project monthly costs using the simulated results and your assumptions.",
    ],
  };
let view = "dashboard",
  filters = {},
  page = 0,
  sortKey = "rate",
  ascending = false,
  hidden = "",
  query = "",
  timer;
const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
const brand =
    '<a class="brand" href="#dashboard" aria-label="Yardstick home" onclick="menu(false)"><span class="tape"></span><span class="word"></span></a>',
  badge =
    '<span class="pill sim">' + I("FlaskConical") + "Simulated data</span>",
  btn = (text, icon, action, cl = "") =>
    '<button class="btn ' +
    cl +
    '" onclick="' +
    action +
    '">' +
    I(icon) +
    text +
    "</button>",
  tile = (icon, c) =>
    '<span class="tile" style="--c:' + c + '">' + I(icon) + "</span>",
  dot = (c) => '<i class="dot" style="--c:' + c + '"></i>',
  row = (a, b) =>
    '<div class="between statline"><span>' +
    a +
    "</span><b>" +
    b +
    "</b></div>",
  sel = (label, id, opts, value = "", change = "") =>
    "<label>" +
    label +
    '<select id="' +
    id +
    '" onchange="' +
    change +
    '">' +
    opts
      .map(
        ([k, v]) =>
          '<option value="' +
          k +
          '" ' +
          (k == value ? "selected" : "") +
          ">" +
          v +
          "</option>",
      )
      .join("") +
    "</select></label>";
const short = {
  dashboard: "Overview",
  experiments: "Experiments",
  benchmarks: "Benchmarks",
  traces: "Traces",
  failures: "Failures",
  costs: "Costs",
  roi: "ROI calculator",
};
const mobile = $("#drawer");
function menu(on) {
  if (on && !mobile.open) mobile.showModal();
  if (!on && mobile.open) mobile.close();
  $("#burger")?.setAttribute("aria-expanded", String(on));
}
mobile.onclose = () => $("#burger")?.setAttribute("aria-expanded", "false");
mobile.onclick = (e) => {
  if (e.target === mobile) menu(false);
};
function sidebar() {
  const dark = document.documentElement.classList.contains("dark");
  let links = Object.entries(nav)
    .map(
      ([k, [name, icon]]) =>
        '<a href="#' +
        k +
        '" onclick="menu(false)" ' +
        (k === view ? 'class="current" aria-current="page"' : "") +
        ">" +
        I(icon) +
        "<span>" +
        short[k] +
        "</span></a>",
    )
    .join("");
  $("#mast").innerHTML =
    '<div class="wrap between">' +
    brand +
    '<nav aria-label="Main">' +
    links +
    '</nav><div class="tools"><button class="icon help" onclick="about()" aria-label="About this demo" title="About this demo">' +
    I("CircleHelp") +
    '</button><button class="icon theme" onclick="theme()" aria-label="' +
    (dark ? "Light" : "Dark") +
    ' mode" title="' +
    (dark ? "Light" : "Dark") +
    ' mode">' +
    I(dark ? "Sun" : "Moon") +
    '</button><button class="icon" id="burger" aria-expanded="false" aria-controls="drawer" aria-label="Open navigation" onclick="menu(true)">' +
    I("Menu") +
    "</button></div></div>";
  mobile.innerHTML =
    '<div><div class="between">' +
    brand +
    '<button class="icon" aria-label="Close navigation" onclick="menu(false)">' +
    I("X") +
    '</button></div><nav aria-label="Mobile">' +
    links +
    '</nav><button class="btn" onclick="about()">' +
    I("CircleHelp") +
    "About this demo</button></div>";
}
function theme() {
  document.documentElement.classList.toggle("dark");
  sidebar();
  $(".theme").focus({ preventScroll: true });
}
function toast(text) {
  $("#toast").textContent = text;
  clearTimeout(timer);
  timer = setTimeout(() => ($("#toast").textContent = ""), 3000);
}
const modal = $("#modal");
function show(name, html) {
  menu(false);
  modal.innerHTML =
    '<div class="between ph"><h2 id="mt">' +
    name +
    '</h2><button class="icon" aria-label="Close" onclick="modal.close()">' +
    I("X") +
    '</button></div><div class="pad">' +
    html +
    "</div>";
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
  if (!reduce.matches)
    gsap.fromTo(
      modal,
      { y: 9, opacity: 0.6 },
      { y: 0, opacity: 1, duration: 0.22, ease: "power3.out", overwrite: true },
    );
}
modal.onclick = (e) => {
  if (
    e.target === modal &&
    !(
      e.clientX >= modal.getBoundingClientRect().left &&
      e.clientX <= modal.getBoundingClientRect().right &&
      e.clientY >= modal.getBoundingClientRect().top &&
      e.clientY <= modal.getBoundingClientRect().bottom
    )
  )
    modal.close();
};
function about() {
  show(
    "About Yardstick",
    badge +
      '<p class="gap">Yardstick compares how often AI models and agent teams succeed, how much they cost and where they fail.</p><p>This browser demo uses 11 seeded experiments. All results and prices are synthetic. No model calls, accounts or payments are involved. Reloading clears any experiments you simulate.</p><p>Success rate counts passed attempts. Quality is the mean task score. Cost per success divides total API spend by successful attempts. Skipped runs are excluded. Model averages reflect different mixes of tasks.</p><p>Open Experiments for comparisons within a single test. You can download the current selection as CSV.</p>',
  );
}
const allOptions = {
  e: ["Experiment", () => exps.map((e) => [e.id, e.name])],
  m: ["Model", () => models.map((m) => [m, model(m)])],
  n: ["Agent team", () => [1, 2, 4, 8].map((n) => [n, agent(n)])],
  category: [
    "Task category",
    () =>
      unique(tasks.map((t) => t.category))
        .sort()
        .map((c) => [c, title(c)]),
  ],
  diff: [
    "Difficulty",
    () =>
      ["beginner", "intermediate", "advanced", "expert"].map((c) => [
        c,
        title(c),
      ]),
  ],
  f: [
    "Failure type",
    () =>
      unique(original.map((r) => r.f).filter(Boolean)).map((f) => [
        f,
        title(f),
      ]),
  ],
};
function filterDialog() {
  show(
    "Filter results",
    '<form onsubmit="applyFilters(event)"><div class="formgrid">' +
      Object.entries(allOptions)
        .map(([k, [label, opts]]) =>
          sel(label, "filter" + k, [["", "All"], ...opts()], filters[k]),
        )
        .join("") +
      '</div><div class="between">' +
      btn("Reset", "RotateCcw", "event.preventDefault();reset()") +
      '<button class="btn primary">Apply filters</button></div></form>',
  );
}
function reset() {
  modal.close();
  filters = {};
  page = 0;
  paint();
}
function applyFilters(ev) {
  ev.preventDefault();
  filters = filters.t ? { t: filters.t } : {};
  for (let k in allOptions) {
    let v = $("#filter" + k).value;
    if (v) filters[k] = v;
  }
  page = 0;
  modal.close();
  paint();
}
function subset() {
  return runs.filter(
    (x) =>
      Object.entries(filters).every(([k, v]) => x[k] == v) &&
      (view !== "failures" || x.f),
  );
}
function metrics(r) {
  let passed = r.filter((x) => !x.f).length,
    c = sum(r, "c");
  return {
    count: r.length,
    passed,
    rate: passed / r.length,
    c,
    cps: passed ? c / passed : null,
    l: median(r.map((x) => x.l)),
    q: sum(r, "q") / r.length,
    tokens: sum(r, "tokens"),
  };
}
function groups(r, k) {
  return unique(r.map((x) => x[k])).map((v) => ({
    key: v,
    ...metrics(r.filter((x) => x[k] == v)),
  }));
}
function trend(r) {
  return groups(r, "e").map((g) => ({
    ...g,
    label: date(exp(g.key).day),
    name: "Experiment " + g.key,
  }));
}
function smooth(a) {
  return a
    .map(([x, y], i) =>
      i
        ? "C" +
          (x + a[i - 1][0]) / 2 +
          " " +
          a[i - 1][1] +
          " " +
          (x + a[i - 1][0]) / 2 +
          " " +
          y +
          " " +
          x +
          " " +
          y
        : "M" + x + " " + y,
    )
    .join(" ");
}
let cursor = -1,
  pinned = -1;
const dials = (d) =>
  '<span class="readingLabel">' +
  (pinned < 0 ? "Overall success rate" : "Experiment success rate") +
  '</span><div class="reading">' +
  (d.rate * 100).toFixed(1) +
  '<span>%</span></div><div class="passed"><b>' +
  fmt(d.passed) +
  "</b> of " +
  fmt(d.count) +
  ' runs passed</div><div class="subs"><div>Cost / success<strong>' +
  usd(d.cps, 4) +
  "</strong></div><div>Median latency<strong>" +
  secs(d.l) +
  "</strong></div></div>";
function instrument(r) {
  const g = trend(r),
    d = metrics(r);
  let content =
    '<section class="meter" aria-label="Benchmark performance"><div id="readout">' +
    dials(d) +
    '</div><div class="scope"><div class="between legend"><div class="flex"><button class="key" onclick="toggleSeries(0)" aria-pressed="' +
    (hidden !== "rate") +
    '"><i></i>Success rate</button><button class="key" onclick="toggleSeries(1)" aria-pressed="' +
    (hidden !== "q") +
    '"><i></i>Avg. quality</button></div><span class="period">' +
    I("FlaskConical") +
    (pinned < 0 ? "Select an experiment" : "Selected experiment") +
    '</span></div><div class="chart"></div><div class="scaleNote"></div><div class="scaleFoot between"><button id="caption" onclick="openReading()"></button><div class="flex"><button id="compare" onclick="compareExample()">' +
    I("SlidersHorizontal") +
    'Compare teams</button><button id="release" onclick="releaseReading()"></button></div></div></div></section>';
  if (view === "experiments")
    content = content.replace(
      /<button class="key".*?<i><\/i>Avg. quality<\/button>/,
      '<span class="key"><i></i>Success rate</span><span class="key"><i></i>Avg. quality</span>',
    );
  return content;
}
let selectedTrial = null;
let armPair = null;
let carry = false;
function pairData(r) {
  const all = groups(
    r.map((x) => ({ ...x, setup: x.m + "|" + x.n })),
    "setup",
  )
    .map((g) => {
      const [m, n] = g.key.split("|");
      return { ...g, m, n: Number(n), title: model(m) + " · " + agent(n) };
    })
    .sort((a, b) => a.n - b.n || a.m.localeCompare(b.m));
  return all;
}
function switchArm(slot, index) {
  const other = 1 - slot;
  if (armPair[other] === index) armPair[other] = armPair[slot];
  armPair[slot] = index;
  const body = $(".comparison");
  body.outerHTML = compareTrial(selectedRows());
  $("#arm" + slot).focus({ preventScroll: true });
  if (!reduce.matches)
    gsap.from(".delta-field", {
      opacity: 0.65,
      y: 5,
      duration: 0.32,
      ease: "power3.out",
    });
}
function compareTrial(r) {
  const id = r[0].e,
    arms = pairData(r),
    trial = exp(id);
  let content = "";
  const header =
    '<div class="trialHead"><div><div class="trail">Experiment #' +
    id +
    " · " +
    date(trial.day) +
    "</div><h2>" +
    trial.name +
    '</h2></div><button class="link" onclick="inspect(\'e\',' +
    id +
    ')">View ' +
    fmt(r.length) +
    " runs " +
    I("Activity") +
    "</button></div>";
  if (arms.length < 2) {
    let a = arms[0];
    return (
      '<section class="panel pad comparison">' +
      header +
      '<p class="gap">' +
      a.title +
      " passed " +
      a.passed +
      " of " +
      a.count +
      " attempts. " +
      (id === 11
        ? "The budget ran out before the remaining attempts."
        : "This selection contains one configuration.") +
      "</p></section>"
    );
  }
  if (!armPair || !armPair.every((i) => arms[i]))
    armPair = [
      0,
      arms.reduce(
        (best, a, i) => (i > 0 && a.rate > arms[best].rate ? i : best),
        1,
      ),
    ];
  const [a, b] = armPair.map((i) => arms[i]);
  const opts = arms.map((g, i) => [i, g.title]);
  const attempts = (g) => r.filter((x) => x.n === g.n && x.m === g.m);
  const signature = (g) =>
    attempts(g)
      .map((x) => x.t)
      .sort((a, b) => a - b)
      .join(",");
  const matched = signature(a) === signature(b);
  const diff = b.passed - a.passed,
    extra = Math.abs(diff),
    ratio = a.cps > 0 && b.cps !== null ? b.cps / a.cps : null;
  const which =
    a.m === b.m ? (b.n === 1 ? "A single agent" : agent(b.n)) : model(b.m);
  const outcome =
    diff === 0
      ? "matched the baseline with " + b.passed + " passes"
      : "passed " +
        extra +
        (diff > 0 ? " more" : " fewer") +
        " of " +
        fmt(b.count) +
        " attempts";
  const expense =
    ratio === null
      ? ""
      : ratio > 1.005
        ? " at " + ratio.toFixed(ratio < 1.1 ? 2 : 1) + "× the cost per success"
        : ratio < 0.995
          ? " at " + pct(1 - ratio) + " lower cost per success"
          : " at a similar cost per success";
  const sentence = matched
    ? which + " " + outcome + expense + "."
    : "The task sets differ. Compare the rates as separate observations.";
  const metric = (label, one, two, fmt) =>
    '<div class="compareNum"><small>' +
    label +
    "</small><div><b>" +
    fmt(one) +
    "</b><span>" +
    fmt(two) +
    "</span></div></div>";
  const formatCount = (g) => fmt(g.passed) + " / " + fmt(g.count);
  content =
    '<div class="pairInputs">' +
    sel("Baseline", "arm0", opts, armPair[0], "switchArm(0,+this.value)") +
    sel("Compare with", "arm1", opts, armPair[1], "switchArm(1,+this.value)") +
    '</div><div class="delta-field"><p aria-live="polite">' +
    sentence +
    '</p><div class="compareGrid">' +
    metric("Passes", a, b, formatCount) +
    metric("Cost per success", a.cps, b.cps, (c) => usd(c, 4)) +
    metric("Median latency", a.l, b.l, secs) +
    "</div></div>";
  return (
    '<section class="panel pad comparison">' +
    header +
    '<div class="trialBody">' +
    content +
    "</div></section>"
  );
}
function visibleTrial(r) {
  return pinned >= 0 ? compareTrial(r) : "";
}
function compareExample() {
  const set = subset(),
    order = trend(set);
  const good = order.filter(
    (g) => pairData(set.filter((x) => x.e === g.key)).length >= 2,
  );
  const chosen = good.find((g) => g.key === 6) || good[0] || order[0];
  const idx = order.indexOf(chosen);
  pinReading(idx);
  $(".scrub").focus({ preventScroll: true });
  if (innerWidth < 820)
    document.querySelector(".scaleFoot").scrollIntoView({
      block: "start",
      behavior: reduce.matches ? "instant" : "smooth",
    });
}
function rulerBands(data, x, step, b, w, h) {
  const n = data.length,
    left = 27,
    end = w - 5,
    top = b + 12;
  let tape =
    '<g class="tapeTrack"><rect x="' +
    left +
    '" y="' +
    top +
    '" width="' +
    (end - left) +
    '" height="27" rx="4" fill="#ffd235"/>';
  const stride = Math.max(1, Math.ceil(18 / step));
  const count = Math.max(1, Math.round(step / 12) * 2);
  const tick = (p, l, alpha) =>
    '<path d="M' +
    p +
    " " +
    top +
    "v" +
    l +
    '" stroke="#142034" stroke-width="1.25" opacity="' +
    alpha +
    '"/>';
  data.forEach((d, i) => {
    const major =
      !i || i === n - 1 || (i % stride === 0 && n - 1 - i >= stride);
    if (i < n - 1)
      for (let j = 1; j < count; j++)
        tape += tick(x(i) + (j * step) / count, j === count / 2 ? 6 : 3, 0.65);
    if (n === 1)
      for (let p = left + 5; p < end; p += 7) tape += tick(p, 4, 0.7);
    tape += tick(x(i), major ? 10 : 6, 0.97);
    if (major)
      tape +=
        '<text class="tapeNumber" x="' +
        x(i) +
        '" y="' +
        (top + 23) +
        '" text-anchor="middle">' +
        d.key +
        "</text>";
  });
  return tape + "</g>";
}
function axisBars(data, x, y, step, base) {
  const width = Math.max(2, Math.min(40, step * 0.55));
  return data
    .map(
      (d, i) =>
        '<g class="barMark"><rect x="' +
        (x(i) - width / 2) +
        '" y="' +
        y(d.rate) +
        '" height="' +
        Math.max(1, base - y(d.rate)) +
        '" width="' +
        width +
        '" rx="3" fill="url(#goldBar)"/><path d="M' +
        (x(i) - width * 0.63) +
        " " +
        y(d.q) +
        "h" +
        width * 1.26 +
        '" stroke="#45dbc3" stroke-width="4" stroke-linecap="round"/></g>',
    )
    .join("");
}
function rulerLabels(max, fmt) {
  return max > 0
    ? '<div class="rulerLabels"><span>$0</span><span>' +
        fmt(max / 2) +
        "</span><span>" +
        fmt(max) +
        "</span></div>"
    : "";
}
function twinRule(a, b, al, bl, fmt) {
  const max = Math.max(a, b) || 1;
  const rule = (label, value) =>
    '<div class="trackLabel"><span>' +
    label +
    "</span><b>" +
    fmt(value) +
    '</b></div><div class="measureTrack"><i style="width:' +
    Math.min(100, (value / max) * 100) +
    '%"></i></div>';
  return (
    '<div class="rulePair">' +
    rulerLabels(Math.max(a, b), fmt) +
    rule(al, a) +
    rule(bl, b) +
    "</div>"
  );
}
function spendPanel(r) {
  const g = groups(r, "m").sort((a, b) => b.c - a.c);
  return (
    '<section class="panel pad spend"><div><h2>Where the budget went</h2><p>Local models have no simulated API charge. Electricity and hardware are excluded.</p></div><div class="spendMarks">' +
    (g[0].c
      ? '<div class="budgetMark axisLabels">' +
        rulerLabels(g[0].c, (v) => usd(v, 3)) +
        "</div>"
      : "") +
    g
      .map(
        (a) =>
          "<button class=\"budgetMark\" onclick=\"inspect('m','" +
          a.key +
          "')\"><span>" +
          model(a.key) +
          '</span><span class="measureTrack"><i style="width:' +
          (100 * a.c) / (g[0].c || 1) +
          '%"></i></span><strong>' +
          usd(a.c, 3) +
          "</strong></button>",
      )
      .join("") +
    "</div></section>"
  );
}
function toggleSeries(i) {
  if (view === "experiments") {
    go("dashboard");
    return;
  }
  let k = i ? "q" : "rate";
  hidden = hidden === k ? "" : k;
  document
    .querySelectorAll(".key")
    .forEach((b, j) =>
      b.setAttribute("aria-pressed", String(hidden !== (j ? "q" : "rate"))),
    );
  plot();
}
function openReading() {
  if (pinned >= 0) details(trend(subset())[pinned].key);
  else if (view === "experiments")
    $(".history").scrollIntoView({
      behavior: reduce.matches ? "instant" : "smooth",
    });
  else go("experiments");
}
function releaseReading() {
  if (pinned === -1) {
    go("traces");
    return;
  }
  pinReading(-1);
}
function selectedRows() {
  let r = subset();
  if (!["dashboard", "experiments"].includes(view) || pinned === -1) return r;
  let e = trend(r)[pinned].key;
  return r.filter((a) => a.e === e);
}
function pinReading(i) {
  pinned = i;
  selectedTrial = i < 0 ? null : trend(subset())[i].key;
  armPair = null;
  setIndex(i);
  if (i >= 0) {
    let r = selectedRows();
    if (
      unique(r.map((x) => x.m)).length === 1 &&
      unique(r.map((x) => x.n)).length > 1
    )
      groupBy = "n";
    else groupBy = "m";
  } else groupBy = "m";
  refreshTables();
  if (!reduce.matches)
    gsap.fromTo(
      "#readout .reading",
      { x: -6, opacity: 0.85 },
      { x: 0, opacity: 1, duration: 0.24, ease: "power3.out", overwrite: true },
    );
}
function refreshTables() {
  if (view === "experiments") {
    $("#selected").innerHTML = visibleTrial(selectedRows());
    document
      .querySelectorAll(".idtag")
      .forEach((t) =>
        t
          .closest("tr")
          .classList.toggle("picked", t.textContent === "#" + selectedTrial),
      );
    return;
  }
  if (view !== "dashboard") {
    paint();
    return;
  }
  let r = selectedRows();
  $("#results").innerHTML = tables(r);
  stackTables();
  $("#export").setAttribute(
    "title",
    "Export " + r.length + " simulated attempts",
  );
  if (!reduce.matches)
    gsap.fromTo(
      "#results .bar i",
      { scaleX: 0.1 },
      { scaleX: 1, ease: "power3.out", duration: 0.36, stagger: 0.03 },
    );
}
function showFailures() {
  if (view === "failures") {
    document.querySelector("table").scrollIntoView();
    return;
  }
  if (view === "dashboard" && pinned >= 0) filters.e = selectedRows()[0].e;
  go("failures");
}
let setIndex = () => {};
function plot() {
  const el = $(".chart");
  if (!el) return;
  const hadFocus = el.contains(document.activeElement);
  if (el.clientWidth < 80 || el.clientHeight < 64) {
    requestAnimationFrame(() => {
      if (el.isConnected && el.clientWidth >= 80 && el.clientHeight >= 64)
        plot();
    });
    return;
  }
  const data = trend(subset()),
    overall = metrics(subset()),
    w = el.clientWidth,
    h = el.clientHeight,
    n = data.length,
    top = 16,
    b = h - 43,
    inset = Math.min(28, Math.max(12, ((w - 50) / Math.max(1, n)) * 0.44)),
    left = 41 + inset,
    right = w - 5 - inset,
    step = (right - left) / Math.max(1, n - 1),
    x = (i) => (n === 1 ? (left + right) / 2 : left + i * step),
    min = Math.max(
      0,
      Math.min(
        view === "experiments" ? 0 : 0.5,
        Math.floor(
          (Math.min(...data.flatMap((d) => [d.rate, d.q])) - 0.03) * 10,
        ) / 10,
      ),
    ),
    max = 1,
    y = (v) => b - ((v - min) / (max - min)) * (b - top),
    c = ["#ffd339", "#45dbc3"];
  let s =
    '<svg width="100%" height="100%" aria-hidden="true"><defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="#ffcc29" stop-opacity=".26"/><stop offset="1" stop-color="#ffcc29" stop-opacity="0"/></linearGradient></defs>';
  s = s.replace(
    "</defs>",
    '<linearGradient id="goldBar" x2="0" y2="1"><stop stop-color="#ffde54"/><stop offset="1" stop-color="#ffbd14" stop-opacity=".65"/></linearGradient></defs>',
  );
  const lines = min === 0.5 ? 5 : 4;
  for (let i = 0; i <= lines; i++) {
    const v = min + ((max - min) * i) / lines;
    s +=
      '<path d="M' +
      41 +
      " " +
      y(v) +
      "H" +
      (w - 5) +
      '" stroke="#c3d1e5" stroke-opacity=".17" stroke-dasharray="3 5"/><text x="' +
      33 +
      '" y="' +
      (y(v) + 4) +
      '" text-anchor="end">' +
      Number((100 * v).toFixed(1)) +
      "%</text>";
  }
  s += rulerBands(data, x, step, b, w, h);
  if (view === "experiments") s += axisBars(data, x, y, step, b);
  else
    ["rate", "q"].forEach((k, j) => {
      if (hidden === k) return;
      let pts = data.map((d, i) => [x(i), y(d[k])]),
        path = smooth(pts);
      if (j === 0 && n > 1)
        s +=
          '<path d="' + path + "V" + b + "H" + left + 'Z" fill="url(#shade)"/>';
      s +=
        '<path d="' +
        path +
        '" stroke="' +
        c[j] +
        '" fill="none" stroke-width="' +
        (j ? 2.2 : 3.1) +
        '" stroke-linecap="round" ' +
        (j ? 'stroke-dasharray="6 5"' : "") +
        "/>" +
        pts
          .map(
            ([a, b]) =>
              '<circle cx="' +
              a +
              '" cy="' +
              b +
              '" r="' +
              (j ? 2.6 : 3.8) +
              '" fill="#101a2b" stroke="' +
              c[j] +
              '" stroke-width="2"/>',
          )
          .join("");
    });
  const stopped = data.findIndex((d) => d.key === 11);
  if (stopped >= 0 && (view === "experiments" || hidden !== "rate")) {
    s +=
      '<path transform="translate(' +
      x(stopped) +
      " " +
      y(data[stopped].rate) +
      ')" d="M0 -7 L7 0 L0 7 L-7 0Z" stroke="#101a2b" stroke-width="2" fill="#ffab86"/>';
  }
  el.innerHTML =
    s +
    '<g id="needle"><path d="M0 ' +
    top +
    "V" +
    (b + 6) +
    '" stroke="' +
    c[0] +
    '" stroke-dasharray="3 3"/><path d="M-6 ' +
    (b + 2) +
    'h12l-6 9Z" fill="' +
    c[0] +
    '"/><circle id="pin0" fill="' +
    c[0] +
    '" stroke="#111d30" stroke-width="2" r="6"/><circle id="pin1" fill="' +
    c[1] +
    '" stroke="#111d30" stroke-width="2" r="5"/></g></svg><div class="tip"></div><div class="scrub" tabindex="0" role="slider" aria-label="Select an experiment. Use left and right arrows, Enter for details, Escape to reset" aria-valuemin="0" aria-valuemax="' +
    n +
    '"></div>';
  let slider = $(".scrub"),
    tip = $(".tip"),
    needle = $("#needle");
  let index = -2,
    lastReading = -1;
  setIndex = (i) => {
    i = Math.min(n - 1, Math.max(-1, i));
    let changed = index !== i;
    cursor = index = i;
    let d = i < 0 ? overall : data[i],
      label =
        i < 0
          ? n +
            " experiment" +
            (n === 1 ? "" : "s") +
            (w >= 470
              ? " · " +
                data[0].label +
                (n > 1 ? " to " + data[n - 1].label : "")
              : "")
          : exp(d.key).name;
    slider.setAttribute("aria-valuenow", i + 1);
    slider.setAttribute(
      "aria-valuetext",
      label + ", success " + pct(d.rate) + ", quality " + pct(d.q),
    );
    if (lastReading !== pinned) {
      $("#readout").innerHTML = dials(pinned < 0 ? overall : data[pinned]);
      lastReading = pinned;
    }
    $("#caption").innerHTML =
      I(i < 0 ? "CalendarDays" : "ClipboardList") +
      "<span>" +
      (i >= 0
        ? pinned === -1
          ? "Select an experiment"
          : "Experiment details"
        : label) +
      "</span>" +
      (i < 0 || pinned !== -1 ? I("ChevronRight") : "");
    $("#release").innerHTML =
      pinned < 0 ? "View runs" : I("RotateCcw") + "Reset";
    needle.style.display = tip.style.display = i < 0 ? "none" : "block";
    $("#compare").hidden =
      pinned >= 0 || (n === 1 && pairData(subset()).length <= 1);
    $("#compare").innerHTML =
      I("SlidersHorizontal") + (n > 1 ? "Compare teams" : "Inspect");
    $(".period").innerHTML =
      pinned < 0
        ? '<span class="tapCue">Tap a number</span><span class="pointerCue">' +
          I("FlaskConical") +
          " Select an experiment on the scale</span>"
        : (w < 320 ? "Trial #" : "Experiment #") + data[pinned].key;
    const active = pinned >= 0 ? data[pinned] : null;
    const marker = '<span class="stopMarker" aria-hidden="true">◆</span> ';
    $(".scaleNote").innerHTML = active
      ? (active.key === 11 ? marker : "") +
        "#" +
        active.key +
        " · " +
        exp(active.key).name +
        " · " +
        active.count +
        " runs"
      : (stopped >= 0 ? marker + "#11 hit its budget after 37 runs. " : "") +
        (n > 1 ? "Task mixes vary." : "");
    if (i < 0) return;
    needle.setAttribute("transform", "translate(" + x(i) + " 0)");
    ["rate", "q"].forEach((k, j) => {
      let p = $("#pin" + j);
      p.setAttribute("cy", y(d[k]));
      p.style.display = (hidden === k && view === "dashboard") || (d.key===11 && !j) ? "none" : "block";
    });
    tip.innerHTML =
      "<strong>#" +
      d.key +
      " · " +
      (d.key === 11 ? "Budget limit" : d.label) +
      "</strong> · " +
      pct(d.rate) +
      " passed · " +
      pct(d.q) +
      " quality";
    tip.style.left =
      Math.max(0, Math.min(w - tip.offsetWidth, x(i) - tip.offsetWidth / 2)) +
      "px";
    tip.style.top = (Math.max(d.rate, d.q) > 0.84 ? b - 24 : -6) + "px";
    if (changed && !reduce.matches)
      gsap.fromTo(
        tip,
        { y: 4 },
        { y: 0, duration: 0.15, ease: "power3.out", overwrite: true },
      );
  };
  const pos = (e) =>
    Math.max(
      0,
      Math.min(
        n - 1,
        Math.round((e.clientX - el.getBoundingClientRect().left - left) / step),
      ),
    );
  slider.onpointermove = (e) => {
    if ((pinned === -1 || e.buttons) && cursor !== pos(e)) setIndex(pos(e));
  };
  slider.onpointerdown = (e) => {
    slider.setPointerCapture(e.pointerId);
    setIndex(pos(e));
  };
  slider.onpointerup = (e) => pinReading(pos(e));
  slider.onpointercancel = () => setIndex(pinned);
  slider.onpointerleave = () => setIndex(pinned);
  slider.onfocus = () => {
    if (pinned < 0 && slider.matches(":focus-visible")) setIndex(0);
  };
  slider.onblur = () => setIndex(pinned);
  slider.onkeydown = (e) => {
    let next = {
      ArrowLeft: cursor - 1,
      ArrowDown: cursor - 1,
      ArrowRight: pinned + 1,
      ArrowUp: pinned + 1,
      Home: 0,
      End: n - 1,
      Escape: -1,
    }[e.key];
    if (e.key === "Enter") {
      e.preventDefault();
      if (pinned < 0 && cursor >= 0) pinReading(cursor);
      else openReading();
    }
    if (next !== undefined) {
      e.preventDefault();
      pinReading(Math.max(-1, Math.min(n - 1, next)));
    }
  };
  setIndex(pinned);
  if (hadFocus) slider.focus({preventScroll:true});
}
function failureShare(failed, r) {
  if (view !== "failures")
    return pct(failed.length / r.length) + " of selected runs failed";
  const eligible = runs.filter((run) =>
    Object.entries(filters).every(
      ([key, value]) => key === "f" || run[key] == value,
    ),
  );
  return (
    fmt(failed.length) +
    " of " +
    fmt(eligible.length) +
    " attempts " +
    (filters.f ? "had this failure" : "failed") +
    " (" +
    pct(failed.length / eligible.length) +
    ")"
  );
}
function breakdown(r) {
  const failed = r.filter((a) => a.f),
    groupsByReason = groups(failed, "f").sort((a, b) => b.count - a.count);
  const items =
    groupsByReason.length <= 5
      ? groupsByReason
      : [
          ...groupsByReason.slice(0, 4),
          { key: "other", count: sum(groupsByReason.slice(4), "count") },
        ];
  let offset = 0;
  const arcs = items.map(({ count }, i) => {
    let a = (count / failed.length) * 100,
      start = offset;
    offset += a;
    return (
      '<circle cx="90" cy="90" r="72" stroke-width="24" stroke="' +
      colors[i] +
      '" stroke-dasharray="' +
      Math.max(0.04, a - (items.length === 1 ? 0 : 0.65)) +
      ' 100" pathLength="100" stroke-dashoffset="-' +
      start +
      '" transform="rotate(-90 90 90)" fill="none"/>'
    );
  });
  const ticks = Array.from(
    { length: 80 },
    (_, i) =>
      '<path d="M90 35v' +
      (i % 5 === 0 ? 6 : 3) +
      '" transform="rotate(' +
      4.5 * i +
      ' 90 90)" stroke="currentColor"/>',
  ).join("");
  return (
    '<section class="panel failure"><div class="between ph"><h2>Failure breakdown</h2><a class="link" href="#failures" onclick="event.preventDefault();showFailures()">View all</a></div>' +
    (failed.length
      ? '<div class="breakbody"><div class="ring"><svg viewBox="0 0 180 180" aria-hidden="true">' +
        arcs.join("") +
        ticks +
        '</svg><div class="center"><strong>' +
        fmt(failed.length) +
        '</strong><small>Failures</small></div></div><div class="reasons">' +
        items
          .map(
            ({ key, count }, i) =>
              '<button class="reason" onclick="' +
              (key === "other"
                ? "showFailures()"
                : "inspect('f','" + key + "')") +
              '">' +
              dot(colors[i]) +
              "<span>" +
              (failNames[key] || title(key)) +
              "</span><b>" +
              count +
              "</b></button>",
          )
          .join("") +
        '</div></div><div class="failfoot">' +
        I("ChartPie") +
        failureShare(failed, r) +
        "</div>"
      : '<p class="pad">All selected runs passed.</p>') +
    "</section>"
  );
}
function tables(r) {
  return (
    visibleTrial(r) +
    '<div class="split"><div class="leader">' +
    leaderboard(r, groupBy) +
    "</div>" +
    breakdown(r) +
    "</div>" +
    (pinned < 0 ? recent(r) : focused(r))
  );
}
function outcome(r) {
  const configs = groups(
    r.map((x) => ({ ...x, setup: model(x.m) + " · " + agent(x.n) })),
    "setup",
  ).sort((a, b) => b.rate - a.rate);
  const top = configs[0],
    other = configs.at(-1);
  const label = (g) =>
    g.key +
    " passed " +
    g.passed +
    " of " +
    g.count +
    " attempts (" +
    pct(g.rate) +
    ")";
  const cost = (g) =>
    g.cps == null ? "No successful attempts" : usd(g.cps, 4) + " per success";
  const details =
    configs.length > 1
      ? label(top) + ", compared with " + label(other) + "."
      : label(top) + ".";
  const advanced = r.filter((x) => x.diff === "advanced");
  const quality = advanced.length
    ? '<p class="gap"><b>Quality on advanced tasks</b></p>' +
      groups(
        advanced.map((x) => ({ ...x, setup: model(x.m) + " · " + agent(x.n) })),
        "setup",
      )
        .map((g) => row(g.key, pct(g.q) + " (" + g.count + " runs)"))
        .join("")
    : "";
  return (
    '<p class="gap">' +
    details +
    "</p>" +
    configs.map((g) => row(g.key, cost(g))).join("") +
    quality
  );
}
function focused(r) {
  return (
    '<section class="panel pad"><div class="between"><h2>Experiment notes</h2><button class="link" onclick="details(' +
    r[0].e +
    ')">See details</button></div>' +
    outcome(r) +
    "</section>"
  );
}
function recent(r) {
  let gs = groups(r, "e").reverse().slice(0, 3);
  return table(
    "Recent experiments",
    ["Experiment", "Date", "Runs", "Success rate", "Spend"],
    gs.map((g) =>
      tr(
        [
          exp(g.key).name,
          date(exp(g.key).day),
          fmt(g.count),
          progress(g.rate),
          usd(g.c, 3),
        ],
        "details(" + g.key + ")",
      ),
    ),
    '<a href="#experiments" class="link">All experiments</a>',
  );
}
function table(heading, headers, rows, extra = "", bottom = "") {
  return (
    '<section class="panel"><div class="between ph"><h2>' +
    heading +
    "</h2>" +
    extra +
    '</div><div class="scroll"><table><thead><tr>' +
    headers.map((h) => "<th>" + h + "</th>").join("") +
    "</tr></thead><tbody>" +
    rows.join("") +
    "</tbody></table></div>" +
    bottom +
    "</section>"
  );
}
function tr(cells, action = "") {
  return (
    "<tr " +
    (action ? 'onclick="' + action + '"' : "") +
    ">" +
    cells
      .map(
        (c, i) =>
          "<td>" +
          (i === 0 && action ? '<button class="item">' + c + "</button>" : c) +
          "</td>",
      )
      .join("") +
    "</tr>"
  );
}
const modelCell = (m) =>
    '<span class="model">' +
    tile(
      ["Boxes", "Layers", "Cpu", "Zap"][models.indexOf(m)],
      ["#0b897b", "#be8204", "#647ac7", "#d26941"][models.indexOf(m)],
    ) +
    model(m) +
    "</span>",
  progress = (v) =>
    '<span class="flex"><span class="bar"><i style="width:' +
    pct(v) +
    '"></i></span>' +
    pct(v) +
    "</span>";
function sortBy(k) {
  ascending = k === sortKey ? !ascending : ["cps", "l", "c"].includes(k);
  sortKey = k;
  refreshTables();
  document
    .querySelector('[data-sort="' + k + '"]')
    ?.focus({ preventScroll: true });
}
function leaderboard(r, k = "m", interactive = true) {
  let brief = view === "dashboard",
    cols = brief
      ? { count: "Runs", rate: "Success", cps: "Cost / pass", l: "Latency" }
      : {
          count: "Runs",
          rate: "Success",
          q: "Quality",
          cps: "Cost / pass",
          l: "Latency",
          c: "Total cost",
        },
    g = groups(r, k);
  if (!(sortKey in cols)) {
    sortKey = "rate";
    ascending = false;
  }
  g.sort((a, b) =>
    a[sortKey] == null
      ? 1
      : b[sortKey] == null
        ? -1
        : (a[sortKey] - b[sortKey]) * (ascending ? 1 : -1),
  );
  return table(
    k === "m" ? "Model performance" : "Agent performance",
    [
      k === "m" ? "Model" : "Team",
      ...Object.entries(cols).map(
        ([id, label]) =>
          '<button aria-label="Sort by ' +
          label +
          '" data-sort="' +
          id +
          '" class="' +
          (id === sortKey ? "sorted" : "") +
          '" onclick="sortBy(\'' +
          id +
          "')\">" +
          label +
          (id === sortKey
            ? '<span class="' +
              (ascending ? "asc" : "desc") +
              '">' +
              I("ChevronDown") +
              "</span>"
            : I("ArrowUpDown")) +
          "</button>",
      ),
    ],
    g.map((x) =>
      tr(
        [
          k === "m" ? modelCell(x.key) : agent(x.key),
          fmt(x.count),
          progress(x.rate),
          ...(brief ? [] : [pct(x.q)]),
          usd(x.cps, 4),
          secs(x.l),
          ...(brief ? [] : [usd(x.c, 3)]),
        ],
        interactive ? "inspect('" + k + "','" + x.key + "')" : "",
      ),
    ),
    interactive
      ? '<select aria-label="Group results by" class="compact" onchange="groupBy=this.value;refreshTables();document.querySelector(\'.compact\').focus()"><option value="m">By model</option><option value="n" ' +
          (k === "n" ? "selected" : "") +
          ">By agent team</option></select>"
      : "",
  );
}
let groupBy = "m";
function inspect(k, v) {
  modal.close();
  if (k !== "e" && ["dashboard", "experiments"].includes(view) && pinned >= 0)
    filters.e = selectedRows()[0].e;
  filters[k] = v;
  go("traces");
}
function go(v) {
  page = 0;
  query = "";
  if (location.hash === "#" + v) {
    view = v;
    paint();
    window.scrollTo(0, 0);
  } else location.hash = v;
}
function experiments(r) {
  return (
    instrument(r) +
    '<div id="selected">' +
    visibleTrial(selectedRows()) +
    '</div><div class="history">' +
    table(
      "Experiment history",
      ["Experiment", "Date", "Runs", "Success", "Spend", "Status"],
      groups(r, "e")
        .reverse()
        .map((g) =>
          tr(
            [
              '<span class="idtag">#' +
                g.key +
                "</span><b>" +
                exp(g.key).name +
                "</b>",
              date(exp(g.key).day),
              g.count,
              progress(g.rate),
              usd(g.c, 3),
              g.key === 11
                ? '<span class="pill gold">Budget reached</span>'
                : '<span class="pill green">Completed</span>',
            ],
            "details(" + g.key + ")",
          ),
        ),
    ) +
    "</div>"
  );
}
function selectExperiment(id) {
  selectedTrial = id;
  armPair = null;
  if (view === "dashboard") {
    pinReading(trend(subset()).findIndex((d) => d.key === id));
    window.scrollTo(0, 0);
  } else go("dashboard");
}
function details(id) {
  let e = exp(id),
    r = subset()
      .filter((x) => x.e === id)
      .map((x) => ({ ...x, config: model(x.m) + " · " + agent(x.n) }));
  show(
    e.name,
    (id <= 11 ? "<h3>Hypothesis</h3><p>" : "<p>") +
      e.note +
      '</p><hr><h3>Simulated results</h3><div class="gap">' +
      groups(r, "config")
        .map(
          (g) =>
            '<div class="statline"><h3>' +
            g.key +
            '</h3><p class="muted">' +
            g.count +
            " runs · " +
            pct(g.rate) +
            " success · " +
            usd(g.cps, 4) +
            " per success · " +
            secs(g.l) +
            " median</p></div>",
        )
        .join("") +
      '</div><hr><div class="between">' +
      btn("View runs", "Activity", "inspect('e'," + id + ")") +
      btn(
        "Open dashboard",
        "LayoutDashboard",
        "modal.close();selectExperiment(" + id + ")",
        "primary",
      ) +
      "</div>",
  );
}
function bench() {
  const picker = (field, label) =>
    '<select id="task-' +
    field +
    '" aria-label="' +
    label +
    '" onchange="refreshTasks()"><option value="">All ' +
    label +
    "</option>" +
    unique(tasks.map((t) => t[field]))
      .map((v) => '<option value="' + v + '">' + title(v) + "</option>")
      .join("") +
    "</select>";
  return (
    '<div class="tags taskFilters"><input type="search" id="search" placeholder="Search tasks" aria-label="Search tasks" oninput="query=this.value;refreshTasks()">' +
    picker("category", "categories") +
    picker("diff", "difficulties") +
    '</div><div id="tasklist">' +
    taskTable("", "") +
    "</div>"
  );
}
function refreshTasks() {
  $("#tasklist").innerHTML = taskTable(
    $("#task-category").value,
    $("#task-diff").value,
  );
  stackTables();
}
function taskTable(category, difficulty) {
  let t = tasks.filter(
    (t) =>
      (!category || category === t.category) &&
      (!difficulty || difficulty === t.diff) &&
      [t.key, t.name, title(t.category), t.diff, t.split, title(t.method)]
        .join(" ")
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  if (!t.length)
    return '<div class="panel empty" role="status">No matching tasks.</div>';
  return (
    '<span class="taskTotal" role="status">' +
    t.length +
    " of " +
    tasks.length +
    " tasks</span>" +
    unique(t.map((x) => x.category))
      .map((k) =>
        table(
          title(k),
          ["Task ID", "Task", "Difficulty", "Evaluation", "Split"],
          t
            .filter((x) => x.category === k)
            .map((x) =>
              tr(
                [
                  x.key,
                  "<b>" + x.name + "</b>",
                  title(x.diff),
                  title(x.method),
                  x.split === "dev" ? "Development" : "Holdout",
                ],
                "taskDetail(" + x.id + ")",
              ),
            ),
        ),
      )
      .join("")
  );
}
function taskDetail(id) {
  let t = task(id);
  show(
    t.key + " · " + t.name,
    "<p>" +
      title(t.category) +
      " · " +
      title(t.diff) +
      " · " +
      title(t.method) +
      '</p><pre id="prompt"></pre>' +
      btn(
        "Inspect attempts",
        "Activity",
        "modal.close();filters={t:" + id + "};go('traces')",
        "primary",
      ),
  );
  $("#prompt").textContent = t.description;
}
function tapePlot(list, isExperiment) {
  const max = Math.max(...list.map((x) => (isExperiment ? 1 : x.l)));
  return (
    '<section class="miniMeter"><div class="between"><h2>' +
    (isExperiment ? "Success by experiment" : "Run latency") +
    "</h2><small>" +
    (isExperiment
      ? "Select a test to compare teams"
      : "Select a bar to inspect a run") +
    '</small></div><div class="rails">' +
    list
      .map((x, i) => {
        let label = isExperiment
          ? exp(x.key).name + " · " + pct(x.rate)
          : "Run #" + x.id + " · " + secs(x.l) + (x.f ? " failed" : " passed");
        return (
          '<button aria-label="' +
          label +
          '" title="' +
          label +
          '" onclick="' +
          (isExperiment
            ? "details(" + x.key + ")"
            : "runDetail(" + x.id + ")") +
          '"><strong>' +
          (isExperiment ? pct(x.rate) : secs(x.l)) +
          '</strong><span class="column"><i style="--size:' +
          Math.max(2, (isExperiment ? x.rate : x.l / max) * 100) +
          "%;--fill:" +
          (isExperiment ? "var(--yellow)" : x.f ? "#ffa178" : "#44d8c0") +
          '"></i></span><span class="lab">' +
          (isExperiment ? "#" + x.key : "#" + x.id) +
          "</span></button>"
        );
      })
      .join("") +
    '</div><div class="miniFoot">' +
    (isExperiment
      ? "Experiment ID · Newest first"
      : "<span>" +
        dot("#44d8c0") +
        " Passed</span><span>" +
        dot("#ffa178") +
        " Failed</span>") +
    "</div>" +
    (list.length > 4
      ? '<small class="scrollcue">Scroll sideways to see all ' +
        list.length +
        (isExperiment ? " experiments" : " runs") +
        "</small>"
      : "") +
    "</section>"
  );
}
function initRails() {
  const strip = $(".rails"),
    controls = $(".scrollcue");
  if (!strip || !controls) return;
  const step = () => strip.firstElementChild.offsetWidth + 4;
  const count = () => Math.max(1, Math.floor((strip.clientWidth + 5) / step()));
  const visible = () => {
    controls.hidden = strip.scrollWidth <= strip.clientWidth + 1;
    const first = Math.round(strip.scrollLeft / step());
    controls.querySelector("span").textContent =
      first +
      1 +
      " to " +
      Math.min(strip.children.length, first + count()) +
      " of " +
      strip.children.length;
    controls.firstElementChild.disabled = first === 0;
    controls.lastElementChild.disabled =
      strip.scrollLeft + strip.clientWidth >= strip.scrollWidth - 2;
  };
  controls.innerHTML =
    '<button>Previous</button><span aria-live="polite"></span><button>Next</button>';
  const shift = (direction) =>
    strip.scrollBy({
      left: direction * step() * count(),
      behavior: reduce.matches ? "instant" : "smooth",
    });
  controls.firstElementChild.onclick = () => shift(-1);
  controls.lastElementChild.onclick = () => shift(1);
  strip.onscroll = visible;
  visible();
}
function traceTable(r) {
  let list = r.slice().reverse(),
    p = Math.ceil(list.length / 15);
  page = Math.min(page, p - 1);
  return (
    tapePlot(list.slice(15 * page, 15 * page + 15), false) +
    table(
      "Execution log <small>" + fmt(list.length) + " runs</small>",
      ["Run", "Task", "Model", "Team", "Status", "Latency", "Cost"],
      list
        .slice(15 * page, 15 * page + 15)
        .map((x) =>
          tr(
            [
              "#" + x.id,
              task(x.t).name,
              model(x.m),
              agent(x.n),
              x.f
                ? '<span class="pill red">Failed</span>'
                : '<span class="pill green">Passed</span>',
              secs(x.l),
              usd(x.c, 4),
            ],
            "runDetail(" + x.id + ")",
          ),
        ),
      "",
      '<div class="between foot"><small>Page ' +
        (page + 1) +
        " of " +
        p +
        '</small><div class="flex"><button class="btn" ' +
        (!page ? "disabled" : "") +
        ' onclick="page--;paint();window.scrollTo(0,0)">Previous</button><button class="btn" ' +
        (page + 1 >= p ? "disabled" : "") +
        ' onclick="page++;paint();window.scrollTo(0,0)">Next</button></div></div>',
    )
  );
}
function runDetail(id) {
  let r = runs.find((x) => x.id === id);
  show(
    "Run #" + id + " · " + task(r.t).name,
    "<p>" +
      exp(r.e).name +
      "</p>" +
      row("Model", model(r.m) + " · " + agent(r.n)) +
      row("Result", r.f ? title(r.f) : "Passed") +
      row("Quality", pct(r.q)) +
      row("Latency", secs(r.l)) +
      row("Tokens", fmt(r.tokens)) +
      row("Simulated cost", usd(r.c, 5)) +
      "<hr><h3>Agent steps</h3>" +
      r.tr
        .map(([name, status, l, tokens]) =>
          row(
            title(name) + " · " + status,
            secs(l) + " · " + fmt(tokens) + " tokens",
          ),
        )
        .join("") +
      '<div class="gap">' +
      btn("View task", "ListChecks", "taskDetail(" + r.t + ")") +
      "</div>",
  );
}
function topCause(r) {
  let g = groups(r, "f").sort((a, b) => b.count - a.count)[0];
  return (
    '<div class="big gap">' +
    title(g.key) +
    '</div><p class="gap">' +
    g.count +
    " of " +
    r.length +
    " failed runs (" +
    pct(g.count / r.length) +
    ') fell into this category.</p><div class="gap">' +
    row("Median latency", secs(g.l)) +
    row("Simulated spend", usd(g.c, 4)) +
    '</div><div class="gap">' +
    btn("Inspect failures", "Activity", "inspect('f','" + g.key + "')") +
    "</div>"
  );
}
function failures(r) {
  return (
    '<div class="cause">' +
    breakdown(r).replace(/<a class="link".*?<\/a>/, "") +
    '<section class="panel pad"><h2>Most common failure</h2>' +
    topCause(r) +
    "</section></div>" +
    table(
      "Failure types <small>" + r.length + " failures</small>",
      ["Reason", "Count", "Share of failures", "Median latency", "Spend"],
      groups(r, "f")
        .sort((a, b) => b.count - a.count)
        .map((g) =>
          tr(
            [
              title(g.key),
              g.count,
              progress(g.count / r.length),
              secs(g.l),
              usd(g.c, 4),
            ],
            "inspect('f','" + g.key + "')",
          ),
        ),
    )
  );
}
function simulate() {
  show(
    "New experiment",
    '<p>Compare two agent teams on the same tasks. This simulation samples existing demo runs with replacement, and stays in this tab.</p><form onsubmit="runSim(event)"><div class="formgrid gap">' +
      sel(
        "Model",
        "simModel",
        models.filter((m) => m !== "gemma-3-4b").map((m) => [m, model(m)]),
        "hosted-small",
        "teamOptions()",
      ) +
      sel(
        "Repetitions per task",
        "rep",
        [1, 2, 3, 5].map((i) => [i, i]),
        3,
      ) +
      '<div id="a"></div><div id="b"></div></div><p class="muted" id="estimate"></p><hr><button id="start" class="btn primary">' +
      I("Play") +
      "Run simulation</button></form>",
  );
  teamOptions();
  $("#rep").onchange = previewSim;
}
function teamOptions() {
  let opts = unique(
    original.filter((r) => r.m === $("#simModel").value).map((x) => x.n),
  )
    .sort((a, b) => a - b)
    .map((n) => [n, agent(n)]);
  $("#a").innerHTML = sel("Baseline", "base", opts, opts[0][0], "previewSim()");
  $("#b").innerHTML = sel(
    "Candidate",
    "candidate",
    opts,
    opts.at(-1)[0],
    "previewSim()",
  );
  previewSim();
}
function pools() {
  let m = $("#simModel").value,
    ns = [$("#base").value, $("#candidate").value];
  if (ns[0] === ns[1]) return [];
  return tasks
    .map((t) =>
      ns.map((n) =>
        original.filter((r) => r.m === m && r.n == n && r.t === t.id),
      ),
    )
    .filter((a) => a.every((g) => g.length));
}
function previewSim() {
  let p = pools();
  $("#start").disabled = !p.length;
  $("#estimate").textContent = p.length
    ? p.length +
      " shared tasks · " +
      p.length * 2 * Number($("#rep").value) +
      " simulated runs · No API charges"
    : "Choose two different teams.";
}
function runSim(ev) {
  ev.preventDefault();
  let p = pools();
  if (!p.length) return;
  let id = exps.length + 1;
  exps.push({
    id,
    name:
      model($("#simModel").value) +
      " · " +
      agent($("#base").value) +
      " vs " +
      agent($("#candidate").value) +
      " (#" +
      id +
      ")",
    day: new Date().toISOString().slice(0, 10),
    note:
      "Browser simulation using " +
      p.length +
      " shared tasks, sampled from the seeded runs.",
  });
  for (let a of p)
    for (let g of a)
      for (let i = 0; i < Number($("#rep").value); i++)
        runs.push({
          ...g[Math.floor(Math.random() * g.length)],
          e: id,
          id: runs.at(-1).id + 1,
        });
  filters = {};
  selectedTrial = id;
  armPair = null;
  modal.close();
  history.pushState(null, "", "#experiments");
  route();
  details(id);
}
function roi() {
  let opts = models.map((m) => [m, model(m)]);
  return (
    '<div class="double"><section class="panel pad"><h2>Monthly assumptions</h2><p class="muted gap">Based on all simulated runs for each model. Task mixes differ across models.</p><hr><div class="formgrid">' +
    sel("Baseline", "baseline", opts, "hosted-large", "recalc()") +
    sel("Candidate", "alternative", opts, "hosted-small", "recalc()") +
    '<label>Successful tasks<input type="number" value="10000" min="1" max="100000000" oninput="recalc()" id="volume"></label><label>Setup cost ($)<input type="number" value="100" min="0" step="any" oninput="recalc()" id="setup"></label></div><small>Cost per success includes failed attempts. Excludes hardware, energy and review time.</small></section><section class="panel pad projection"><h2>Projected savings</h2><div id="estimate"></div></section></div>' +
    leaderboard(runs, "m", false)
  );
}
function recalc() {
  const a = $("#baseline").value,
    b = $("#alternative").value,
    v = $("#volume").valueAsNumber,
    s = $("#setup").valueAsNumber,
    el = $("#estimate");
  if (
    a === b ||
    !Number.isInteger(v) ||
    v < 1 ||
    v > 1e8 ||
    !Number.isFinite(s) ||
    s < 0
  ) {
    el.innerHTML =
      '<p class="gap">Choose different models, 1 to 100 million whole tasks and a nonnegative setup cost.</p>';
    return;
  }
  let cost = (m) => metrics(runs.filter((x) => x.m === m)).cps * v,
    x = cost(a),
    y = cost(b),
    delta = x - y;
  el.innerHTML =
    '<div class="big gap" style="color:var(--' +
    (delta >= 0 ? "ok" : "danger") +
    ')">' +
    usd(delta) +
    " <small>per month</small></div>" +
    twinRule(x, y, model(a) + " · baseline", model(b) + " · candidate", usd) +
    row("First-year net savings", usd(12 * delta - s)) +
    row("First-year ROI", s ? pct((12 * delta - s) / s) : "No setup cost") +
    row(
      "Payback",
      delta > 0 ? (s / delta).toFixed(1) + " months" : "No savings",
    );
}
function download() {
  let data = [
    [
      "simulated_run_id",
      "experiment_id",
      "task",
      "model",
      "agents",
      "result",
      "quality",
      "cost_usd",
      "latency_ms",
      "tokens",
    ],
    ...selectedRows().map((r) => [
      r.id,
      r.e,
      task(r.t).key,
      r.m,
      r.n,
      r.f || "passed",
      r.q,
      r.c,
      r.l,
      r.tokens,
    ]),
  ]
    .map((v) => v.join(","))
    .join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([data], { type: "text/csv" }));
  a.download = "yardstick-simulated-" + view + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  toast("Exported " + selectedRows().length + " simulated runs");
}
function stackTables() {
  document.querySelectorAll("#main table").forEach((t) => {
    const headers = [...t.querySelectorAll("th")].map((c) => c.textContent);
    let cols = [...t.querySelectorAll("th [data-sort]")];
    if (cols.length) {
      let current = t.querySelector("th .sorted");
      current
        .closest("th")
        .setAttribute("aria-sort", ascending ? "ascending" : "descending");
      const sorting = document.createElement("div");
      sorting.className = "mobileSort";
      sorting.innerHTML =
        '<span>Sort by</span><select aria-label="Sort results" onchange="sortBy(this.value);document.querySelector(\'.mobileSort select\').focus({preventScroll:true})">' +
        cols
          .map(
            (c) =>
              '<option value="' +
              c.dataset.sort +
              '" ' +
              (c === current ? "selected" : "") +
              ">" +
              c.textContent +
              "</option>",
          )
          .join("") +
        "</select><button onclick=\"sortBy(sortKey);document.querySelector('.mobileSort button').focus({preventScroll:true})\">" +
        I("ArrowUpDown") +
        (ascending ? "Low first" : "High first") +
        "</button>";
      if (
        !t.parentElement.previousElementSibling?.classList.contains(
          "mobileSort",
        )
      )
        t.parentElement.before(sorting);
    }
    t.querySelectorAll("tbody tr").forEach((row) =>
      [...row.cells].forEach((cell, i) => {
        cell.dataset.label = headers[i];
      }),
    );
  });
}
function paint(keep = false) {
  cursor = pinned = -1;
  if (!keep || !["experiments", "dashboard"].includes(view)) {
    selectedTrial = null;
    armPair = null;
  } else if (selectedTrial != null) {
    cursor = pinned = trend(subset()).findIndex((x) => x.key === selectedTrial);
    if (pinned === -1) selectedTrial = null;
  }
  sidebar();
  let [name, , desc] = nav[view],
    r = subset(),
    active = Object.keys(filters),
    has = !["benchmarks", "roi"].includes(view);
  let actions = has
    ? btn(
        "Filters" + (active.length ? " (" + active.length + ")" : ""),
        "SlidersHorizontal",
        "filterDialog()",
      ) +
      (r.length
        ? btn("Export CSV", "Download", "download()").replace(
            "<button",
            '<button id="export" title="Export simulated attempts" aria-label="Export CSV"',
          )
        : "")
    : "";
  if (["dashboard", "experiments"].includes(view))
    actions += btn("New experiment", "Plus", "simulate()", "primary");
  let tags =
    has && active.length
      ? '<div class="tags">' +
        active
          .map(
            (k) =>
              '<button class="pill" onclick="delete filters.' +
              k +
              ';page=0;paint()">' +
              (k === "t"
                ? task(filters[k]).name
                : allOptions[k][1]().find((a) => a[0] == filters[k])[1]) +
              I("X") +
              "</button>",
          )
          .join("") +
        '<button class="link" onclick="reset()">Clear all</button></div>'
      : "";
  let content =
    has && !r.length
      ? '<div class="panel empty"><p>No matching ' +
        (view === "failures" ? "failures" : "runs") +
        ".</p>" +
        btn("Clear filters", "RotateCcw", "reset()") +
        "</div>"
      : {
          dashboard: () =>
            instrument(r) +
            '<div id="results">' +
            tables(selectedRows()) +
            "</div>",
          experiments: () => experiments(r),
          benchmarks: bench,
          traces: () => traceTable(r),
          failures: () => failures(r),
          costs: () => costCards(r) + spendPanel(r) + leaderboard(r, groupBy),
          roi,
        }[view]();
  $("#main").innerHTML =
    '<div class="wrap"><div class="between top"><div><div class="flex"><h1>' +
    name +
    '</h1><span class="badge">' +
    badge +
    "</span></div>" +
    (["dashboard", "experiments"].includes(view) ? "" : "<p>" + desc + "</p>") +
    '</div><div class="actions">' +
    actions +
    "</div></div>" +
    tags +
    content +
    "</div>";
  if (view === "roi") recalc();
  initRails();
  if (view === "benchmarks") $("#search").value = query;
  stackTables();
  plot();
  if (view === "experiments") refreshTables();
  $("#foot").innerHTML =
    '<div class="wrap between"><span>Yardstick Core Benchmark</span><button class="link" onclick="about()">How this demo works ' +
    I("CircleHelp") +
    "</button></div>";
}
function costCards(r) {
  const d = metrics(r);
  return (
    '<div class="costCards panel">' +
    [
      ["Total spend", usd(d.c)],
      ["Cost per attempt", usd(d.c / d.count, 4)],
      ["Total tokens", fmt(d.tokens)],
      ["Cost per success", usd(d.cps, 4)],
    ]
      .map(
        ([label, value]) =>
          "<div><span>" + label + "</span><strong>" + value + "</strong></div>",
      )
      .join("") +
    "</div>"
  );
}
let context;
function route() {
  if (location.hash === "#main") {
    document.querySelector("main").focus();
    return;
  }
  context?.revert();
  const previous = view;
  view = Object.hasOwn(nav, location.hash.slice(1))
    ? location.hash.slice(1)
    : "dashboard";
  page = 0;
  query = "";
  menu(false);
  carry =
    ["dashboard", "experiments"].includes(previous) &&
    ["dashboard", "experiments"].includes(view) &&
    previous !== view;
  paint(carry);
  document.title = nav[view][0] + " | Yardstick AI benchmarks";
  if (view !== "dashboard")
    document.querySelector('meta[name="description"]').content = nav[view][2];
  window.scrollTo(0, 0);
  $("#main").dataset.view = view;
  if (location.hash) $("#main").focus({ preventScroll: true });
  if (!reduce.matches)
    context = gsap.context(() => {
      if (location.hash)
        gsap.fromTo(
          carry
            ? "#main .wrap > :not(.top):not(.meter)"
            : "#main .wrap > :not(.top)",
          { x: 12, opacity: 0.55 },
          {
            x: 0,
            opacity: 1,
            duration: 0.38,
            stagger: 0.045,
            ease: "power3.out",
            clearProps: "all",
          },
        );
      if (carry && $(".chart")) {
        if (view === "experiments")
          gsap.fromTo(
            Array.from(document.querySelectorAll(".barMark")).filter(
              (_, i) => i !== pinned,
            ),
            { scaleY: 0.08, transformOrigin: "50% 100%" },
            { scaleY: 1, duration: 0.4, stagger: 0.016, ease: "power3.out" },
          );
        if (view === "dashboard")
          gsap.fromTo(
            ".chart svg > circle",
            { scale: 0, transformOrigin: "center" },
            { scale: 1, duration: 0.32, stagger: 0.012, ease: "power3.out" },
          );
      }
      if (!carry && location.hash && $(".chart"))
        gsap.fromTo(
          ".chart svg",
          { clipPath: "inset(0 100% 0 0)" },
          {
            clipPath: "inset(0 0% 0 0)",
            duration: 0.58,
            ease: "power3.out",
            clearProps: "clipPath",
          },
        );
    });
}
window.onhashchange = route;
window.onresize = () => {
  initRails();
  plot();
  if (innerWidth > 1090) menu(false);
};
document.fonts.ready.then(plot);
// Keep the rendered overview in place while the chart becomes interactive.
if (
  !location.hash &&
  $("#main")?.dataset.snapshot === "true" &&
  $(".scaleNote")
) {
  sidebar();
  plot();
} else {
  route();
}
delete $("#main").dataset.snapshot;
