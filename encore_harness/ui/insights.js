"use strict";

// The monitor owns the run. Switching sections never changes its cursor, task or poller.
(() => {
  if (standalone) return;
  // A monitor left running across an upgrade may still serve the old asset list.
  const hasRepairCase = typeof repairCase !== "undefined";
  const hasMemory = typeof memoryView !== "undefined";
  const page = $("evidence-page");
  const tabs = ["monitor", "evolution", "evaluation"];
  if (hasMemory) tabs.push("memory");
  let active = "monitor", source = "", selection = "first", catalog, loading, failed = false;
  let range = "all", repo = "", batch = 0, selectedKey = "", local = null;
  const fmt = n => n == null ? "—" : Number(n).toLocaleString("en-US");
  const money = n => n == null ? "—" : "¥" + Number(n).toFixed(5);
  const pct = n => n == null ? "—" : (100 * n).toFixed(1) + "%";
  const delta = n => n == null ? "—" : (n > 0 ? "+" : "") + n.toFixed(1) + "%";
  const text = s => "<span>" + esc(s) + "</span>";
  const button = (key, label, selected) => '<button type="button" data-select="' + key +
    '" aria-pressed="' + selected + '">' + esc(label) + "</button>";
  const stamp = (label, cls = "") => '<span class="ev-stamp ' + cls + '">' + esc(label) + "</span>";
  const label = {first:"Shorter replies", followup:"Revised procedure", compact:"Output only"};
  const evidence = {
    first: [
      "The original worker reported progress on every turn. In 22 earlier tasks these notes took 37,329 characters.",
      "Drop the progress note. Read the source and tests together, then combine behavior and regression checks.",
      "The agent used more calls and submitted fewer patches. Both attempts at each task count."
    ],
    followup: [
      "The first trial recorded 140 runs. The next author saw activity and cost summaries, without test answers.",
      "Keep progress notes. Submit as soon as the requested behavior and the regression check both pass.",
      "Both versions passed the same four tasks. The revised procedure cost more across the full group."
    ],
    compact: [
      "Could a smaller reply alone explain the change? This control reuses the first baseline draw.",
      "Keep the original procedure and remove progress notes. The successful test log filter removed no text.",
      "This is a control, not a new policy. Two fewer patches passed and the total fee rose."
    ]
  };

  function currentJob() {
    if (mode === "live" && latest && !latest.archived) return {...latest, events};
    if (local && local.job === status.job) return local;
    return null;
  }
  function memoryGroup() {
    const result = currentJob()?.result;
    return (result?.reports?.at(-1) || result)?.memory_stream;
  }
  async function refreshLocal() {
    const key = status.job;
    if (!key || currentJob() || standalone) return;
    try {
      const saved = await request("/api/events?job=" + encodeURIComponent(key) + "&after=0");
      if (key !== status.job || saved.job !== key || saved.running) return;
      local = saved;
      if (active !== "monitor" && active !== "memory" && source === "local") draw();
    } catch { /* The last job may have expired. Never restart it. */ }
  }
  async function loadCatalog() {
    if (catalog || loading) return;
    failed = false;
    loading = request("/evaluation.json");
    try {
      const data = await loading;
      if (data.schema !== 1 || data.source !== "historical" ||
          !["first","followup","compact"].every(id => data.comparisons.some(c => c.id === id && c.rows.length === c.pairs))) {
        throw new Error("Invalid historical catalog");
      }
      catalog = data;
    } catch { failed = true; }
    finally {
      loading = null;
      if (active !== "monitor" && active !== "memory" && source === "history") draw();
    }
  }
  function resetTable() {
    batch = 0;
    repo = "";
    range = "all";
    selectedKey = "";
  }
  function openSection(tab, section) {
    if (tab !== "monitor" && active === "monitor" && playing) pause();
    active = tab;
    if (section) source = section;
    if (tab !== "evolution" && source === "case") source = "";
    if (hasRepairCase && source !== "case") repairCase.leave();
    if (hasMemory && tab !== "memory") memoryView.leave();
    if (!source) source = currentJob() || status.job ? "local" : "history";
    document.body.dataset.section = tab;
    for (const key of tabs) {
      $(key).classList.toggle("current", key === tab);
      if (key === tab) $(key).setAttribute("aria-current","page");
      else $(key).removeAttribute("aria-current");
    }
    $("workspace").hidden = tab !== "monitor";
    page.hidden = tab === "monitor";
    if (tab === "memory") {
      memoryView.mount(page, memoryGroup());
    } else if (!page.hidden) {
      draw();
      if (source === "history") loadCatalog();
      else if (source === "local") refreshLocal();
    }
    window.scrollTo({top:0});
  }
  function switchToWork() {
    openSection("monitor");
    $("monitor").focus({preventScroll:true});
  }
  $("live-recap").addEventListener("click",e=>{
    if(e.target.closest("#recap-more"))openSection("evolution","local");
    if(e.target.closest("#recap-memory"))openSection("memory");
  });
  for (const tab of tabs.slice(1)) {
    $(tab).hidden = tab === "memory" && status.fixed_repo !== false;
    $(tab).onclick = () => openSection(tab);
  }
  $("monitor").addEventListener("click", e => {
    if (active === "monitor") return;
    e.stopImmediatePropagation();
    switchToWork();
  }, true);
  for (const key of ["history", "newtask", "guide"]) {
    $(key).addEventListener("click", () => {
      if (active !== "monitor") openSection("monitor");
    }, true);
  }

  const sectionLink = (key, label) => '<button class="ev-link" type="button" data-jump="' + key +
    '">' + esc(label) + ico("right") + "</button>";
  const fact = (name, value, emphasis = "") => '<div class="ev-fact ' + emphasis + '">' +
    text(name) + "<b>" + esc(value) + "</b></div>";
  const pairValue = (a,b) => esc(a) + '<i aria-hidden="true"> → </i>' + esc(b);
  const line = (name, value) => '<div class="ev-line">' + text(name) + "<strong>" + value + "</strong></div>";
  function localView(job) {
    const result = job?.result, info = result?.insights, usage = info?.usage;
    const feed = job?.events || [];
    const analysis = job?.intent === "analyze";
    const heading = job?.running ? "Run in progress" : analysis ? "Read-only analysis" :
      job?.error ? "Run interrupted" : job ? "Latest local run" : "No local run yet";
    const title = job?.repository?.name || (job?.series ? "Three linked repairs" : job?.example ? "Single repair" : "");
    const head = '<div class="ev-caption">' + stamp(heading, job?.running ? "live" : "") +
      (title ? '<strong translate="no">' + esc(title) + "</strong>" : "") + "</div>";
    if (!info || analysis || job?.running) {
      const message = !job ? "Run a coding task to see its decisions and usage here." :
        analysis ? "Read-only answers do not change the learning history." :
        job.running ? "The monitor is still running. Verified totals appear after completion." :
        "No verified learning summary was saved for this run.";
      const latestEvent = feed.at(-1);
      return '<section class="panel ev-empty">' + head + '<h2>' + esc(message) + "</h2>" +
        (job?.running && latestEvent ? '<div class="ev-stats">' +
        fact("Recorded events", fmt(feed.length)) + fact("Latest event",latestEvent.title) +
        fact("Estimated fee",money(latestEvent.paid_cny)) + "</div>" : "") +
        '<div class="ev-links">' + sectionLink("monitor", "Back to monitor") +
        sectionLink("history", "Browse historical studies") + "</div></section>";
    }
    const check = result.accepted_by_independent_tests;
    const parts = job.series ? result.reports : [result];
    const total = key => parts?.length && parts.every(p => Number.isFinite(p[key])) ?
      money(parts.reduce((sum,p) => sum + p[key],0)) : "—";
    const verified = job.series ? result.verification || "Unconfirmed" :
      check === true ? "Passed" : check === false ? "Failed" : "Unconfirmed";
    if (active === "evaluation") {
      return '<section class="panel ev-panel">' + head + '<div class="ev-stats">' +
        fact("Estimated total",money(result.paid_cny)) + fact("Model calls",fmt(usage?.calls)) +
        fact("Input cache hit rate",usage?.input ? pct(usage.cached/usage.input) : "—") +
        '</div><div class="ev-cols"><div>' + line("Main run",total("main_cny")) +
        line("Follow-up work",total("followup_cny")) + line("Independent acceptance",text(verified)) +
        "</div><div>" + line("Cached input",fmt(usage?.cached)) + line("Uncached input",fmt(usage?.uncached)) +
        line("Output tokens",fmt(usage?.output)) + "</div></div>" +
        '<div class="ev-links"><p>One local run cannot establish savings against a baseline.</p>' +
        sectionLink("evolution","Inspect learning") + "</div></section>";
    }
    const count = k => pairValue(fmt(info.before[k]),fmt(info.after[k]));
    const nav = job.series ? (parts?.some(p => p.navigation_feedback === "recorded") ?
      "Navigation vote saved" : "No new navigation vote") :
      {recorded:"Navigation vote saved",duplicate:"Already recorded",uninformative:"No ranking signal",
      unverified:"No verified vote"}[result.navigation_feedback] || "No new navigation vote";
    const decision = last(feed,e => e.actor === "harness" && e.phase === "learn" && e.kind !== "authoring");
    const samePolicy = info.policy && info.next_policy && info.policy === info.next_policy;
    const next = info.next_policy ? (samePolicy ? "Same policy" : "Different policy for matching tasks") : "No next policy recorded";
    const signals = info.signals;
    const details = signals ? '<details class="ev-detail ev-signals"><summary>Execution signals for learning</summary>' +
      '<div class="ev-cols"><div>' + line("Progress note characters",fmt(signals.progress_chars)) +
      line("Command characters",fmt(signals.command_chars)) + "</div><div>" +
      line("Commands containing pytest",fmt(signals.pytest_commands)) +
      line("Repeated passing checks",fmt(signals.repeated_passes)) + "</div></div>" +
      "<p>Counts cover the main worker. Identical consecutive pytest passes ignore timing differences. They do not establish savings.</p></details>" : "";
    const proposal = decision?.output?.facts?.filter(([key]) =>
      ["Proposed edits","Estimated opportunity","Estimated proposal cost"].includes(key)) || [];
    return '<section class="panel ev-panel">' + head +
      '<h2>' + esc(decision?.title || nav) + "</h2>" + (decision?.detail ? "<p>" + esc(decision.detail) + "</p>" : "") +
      proposal.map(([key,value]) => line(key,"<code>" + esc(value) + "</code>")).join("") +
      '<div class="ev-stats">' +
      fact("Requests with compression",fmt(info.folds)) + fact("Kept for cache reuse",fmt(info.cache_kept)) +
      fact("Repeated reads",fmt(info.duplicate_reads)) + '</div><div class="ev-cols"><div><h3>Before and after</h3>' +
      line("Tasks in history",count("history")) + line("Navigation votes",count("navigation")) +
      line("Experience entries",count("experiences")) + line("Approved for reuse",count("approved")) +
      line("Policy trials",count("policies")) + '</div><div><h3>What changed</h3>' +
      line("File ranking",text(nav)) + (job.series ? line("Completed tasks",fmt(parts?.length)) :
        line("First edit at call",fmt(info.first_edit_call)) + line("Last edit at call",fmt(info.last_edit_call))) +
      line("Separate comparison",text(info.compared ? "Yes" : "No")) +
      line(job.series ? "After the last task" : "Future behavior",text(next)) +
      line(job.series ? "Last task policy" : "Execution policy",info.policy ? "<code>" + esc(info.policy) + "</code>" : "—") +
      '</div></div>' + details + '<div class="ev-links"><p>' + esc(info.committed ?
        "Saving history does not automatically approve a new policy." : "This run did not update shared history.") +
      "</p>" + (hasMemory && !status.fixed_repo ? sectionLink("memory","View shared memory") : "") +
      sectionLink("evaluation","Inspect usage") + "</div></section>";
  }

  function studyView() {
    if (!catalog) return '<section class="panel ev-empty">' + (failed ?
      '<p>Historical data could not be loaded.</p><button data-retry class="ev-link">Try again</button>' :
      "<p>Loading recorded results…</p>") + "</section>";
    const c = catalog.comparisons.find(item => item.id === selection);
    const summary = '<div class="ev-summary">' +
      [ [catalog.tasks, "Distinct tasks"], [catalog.repositories, "Repositories"], [catalog.runs, "Worker runs"],
        [catalog.requests,"Model requests"], [money(catalog.cny),"Estimated total"] ]
      .map(([n,l])=>'<div><b>' + (typeof n === "number" ? fmt(n) : esc(n)) + "</b>" + text(l) + "</div>").join("") +
      "</div>";
    const options = '<div class="ev-picks" role="group" aria-label="Historical comparison">' +
      ["first","followup","compact"].map(key => button(key,label[key],key === selection)).join("") + "</div>";
    const a = c.before, b = c.after;
    const verdict = c.decision === "rejected" ? stamp("Not adopted","warn") :
      stamp(c.decision === "eligible" ? "Needs confirmation" : "Inconclusive");
    const header = '<div class="ev-caption">' + verdict + "<h2>" + esc(label[selection]) + "</h2>" +
      '<div class="ev-scope">' + fmt(c.tasks) + " " + text("tasks") + " · " + fmt(c.draws) + " " +
      text(c.draws === 1 ? "draw" : "draws") + " · " + fmt(c.repositories) + " " + text("repositories") + "</div></div>";
    const compare = '<div class="ev-stats">' + fact("Accepted patches",a.ok + "/" + c.pairs + " → " + b.ok + "/" + c.pairs) +
      fact("Fee per accepted patch", money(a.per_ok) + " → " + money(b.per_ok)) +
      fact("Change in unit cost",delta(c.change_pct),c.change_pct > 0 ? "increase" : "") + "</div>";
    const context = '<div class="ev-topline">' + stamp("Recorded experiment","archive") +
      "<p>Historical results do not update your current policy.</p></div>";
    if (active === "evolution") {
      const change = selection === "compact" ? "Control condition" : "Proposed change";
      const flow = ["Observation",change,"Independent check"].map((title,i)=>
        '<div class="ev-stage"><span aria-hidden="true">' + (i+1) + '</span><div><h3>' + title +
        "</h3><p>" + esc(evidence[selection][i]) + "</p></div></div>").join("");
      return context + options + '<section class="panel ev-panel">' + header + '<div class="ev-flow">' + flow +
        "</div>" + compare + '<div class="ev-links"><p>The original policy stayed in use.</p>' +
        sectionLink("evaluation","See paired results") + "</div></section>";
    }
    const metric = (name,oldVal,newVal) => "<tr><th scope=\"row\">" + esc(name) +
      "</th><td>" + esc(oldVal) + "</td><td>" + esc(newVal) + "</td></tr>";
    return context + summary + options + '<section class="panel ev-panel">' + header + compare +
      '<details class="ev-detail"><summary>Costs, tokens and acceptance rules</summary>' +
      '<table class="ev-metrics"><thead><tr><th>Worker metrics</th><th>Original</th><th>Candidate</th></tr></thead><tbody>' +
      metric("Model calls",fmt(a.calls),fmt(b.calls)) + metric("Input tokens",fmt(a.input),fmt(b.input)) +
      metric("Input cache hit rate",pct(a.hit_rate),pct(b.hit_rate)) + metric("Output tokens",fmt(a.output),fmt(b.output)) +
      metric("Policy generation",money(a.setup_cny),money(b.setup_cny)) + metric("Total model fees",money(a.cny),money(b.cny)) +
      '</tbody></table><p>Only submitted production patches matching both updated and original test results count. Each passing patch was checked twice.</p>' +
      '<p>Fees include failed attempts and policy generation. Token counts cover workers only. The control reuses the first baseline draw.</p>' +
      '<p>These are historical Python changes with a known test filename. Repeated draws do not add new tasks.</p></details>' +
      '<div class="ev-links"><p>Model fees are estimates in CNY. Local compute and labor are excluded.</p>' +
      sectionLink("evolution","See the proposal") + '</div></section>' + tableShell(c);
  }
  function tableShell(c) {
    const repos = [...new Set(c.rows.map(r=>r.repo))].sort();
    return '<section class="panel ev-panel ev-pairs"><div class="ev-caption"><h2>Paired runs</h2>' +
      '<select id="ev-repo" aria-label="Filter repository"><option value="">All repositories</option>' +
      repos.map(r=>'<option translate="no" ' + (repo === r ? "selected " : "") + 'value="' + esc(r) + '">' + esc(r) + "</option>").join("") +
      '</select></div><div class="ev-filters" role="group" aria-label="Outcome filter">' +
      [["all","All pairs"],["wins","Gained"],["losses","Lost"],
        ["both","Both passed"],["failed","Both failed"]].map(([key,name]) =>
        '<button type="button" data-filter-pairs="' + key + '" aria-pressed="' + (key === range) + '">' +
        text(name) + "<b></b></button>").join("") + '</div><div id="ev-rows"></div>' +
        '<p>Rows show worker fees only. Policy generation is counted once in the comparison.</p></section>';
  }
  function renderRows() {
    const dest = $("ev-rows");
    if (!dest || !catalog) return;
    const c = catalog.comparisons.find(item => item.id === selection);
    const group = r => r.before.ok ? r.after.ok ? "both" : "losses" : r.after.ok ? "wins" : "failed";
    const pool = c.rows.filter(r => !repo || r.repo === repo);
    const pick = key => key === "all" ? pool : pool.filter(r => group(r) === key);
    page.querySelectorAll("[data-filter-pairs]").forEach(el => {
      el.querySelector("b").textContent = pick(el.dataset.filterPairs).length;
    });
    const rows = pick(range);
    const outcome = v => '<span class="' + (v.ok ? "ev-pass" : "ev-miss") + '">' +
      text(v.ok ? "Passed" : "Failed") + " · " + money(v.cny) + "</span>";
    const size = 8;
    const list = rows.slice(batch*size,(batch+1)*size).map(r=>{
      const key = r.key + "-" + r.draw;
      const open = selectedKey === key;
      const side = data => '<div>' + fact("Model calls",fmt(data.calls)) + fact("Input tokens",fmt(data.input)) +
        fact("Cached input",fmt(data.cached)) + fact("Output tokens",fmt(data.output)) + "</div>";
      return '<article class="ev-record"><button type="button" data-pair="' + esc(key) + '" class="ev-row" aria-expanded="' + open + '">' +
        '<span class="ev-name"><small><span translate="no">' + esc(r.repo) + "</span> · " + text("Draw") + " " + r.draw + "</small>" +
        '<b translate="no">' + esc(r.title) + "</b></span>" + outcome(r.before) + outcome(r.after) + ico("down") + "</button>" +
        (open ? '<div class="ev-more"><div><h3>Original</h3>' + side(r.before) + "</div><div><h3>Candidate</h3>" +
          side(r.after) + "</div></div>" : "") + "</article>";
    }).join("");
    dest.innerHTML = rows.length ? '<div class="ev-row ev-head">' + text("Repository and change") + text("Original") +
      text("Candidate") + '</div>' + list + '<div class="ev-pagination"><small>' + (batch*size+1) + "–" + Math.min(rows.length,(batch+1)*size) +
      " / " + rows.length + '</small><button type="button" data-shift="-1" aria-label="Previous page" ' +
      (batch ? "" : "disabled") + ">" + ico("left") + '</button><button type="button" data-shift="1" aria-label="Next page" ' +
      ((batch+1)*size >= rows.length ? "disabled" : "") + ">" + ico("right") + "</button></div>" :
      '<p class="ev-no-matches">No pairs match these filters.</p>';
  }
  function draw() {
    if (active === "monitor" || active === "memory") return;
    const job = currentJob();
    const title = active === "evaluation" ? "Evaluation" : "Evolution";
    page.innerHTML = '<div class="ev-title"><h1 id="evidence-title">' + title + '</h1><div class="ev-switch" role="group" aria-label="Evidence source">' +
      button("local",job?.running ? "Running now" : "Latest run",source === "local") +
      button("history","Historical experiments",source === "history") +
      (hasRepairCase && active === "evolution" ? button("case","Memory & context",source === "case") : "") +
      '</div></div><div id="ev-content">' +
      (source === "case" ? "" : source === "local" ? localView(job) : studyView()) + "</div>";
    if (source === "case") repairCase.mount($("ev-content"));
    renderRows();
  }
  page.onchange = e => {
    if (e.target.id === "ev-repo") {
      repo = e.target.value; batch = 0; selectedKey = ""; renderRows();
    }
  };
  page.onclick = e => {
    const b = e.target.closest("button");
    if (!b) return;
    const d = b.dataset;
    if (d.jump) {
      if (d.jump === "monitor") switchToWork();
      else if (d.jump === "memory") openSection("memory");
      else if (d.jump === "history") openSection(active,"history");
      else openSection(d.jump,source);
    } else if (d.select) {
      if (["local","history","case"].includes(d.select)) openSection(active,d.select);
      else { selection = d.select; resetTable(); draw(); }
      page.querySelector('[data-select="' + d.select + '"]')?.focus({preventScroll:true});
    } else if (d.filterPairs) {
      range = d.filterPairs; batch = 0; selectedKey = "";
      page.querySelectorAll("[data-filter-pairs]").forEach(el=>el.setAttribute("aria-pressed",String(el === b)));
      renderRows();
    } else if (d.pair) {
      selectedKey = selectedKey === d.pair ? "" : d.pair;
      renderRows();
      [...page.querySelectorAll("[data-pair]")].find(el=>el.dataset.pair===d.pair)?.focus({preventScroll:true});
    } else if (d.shift) {
      batch += Number(d.shift); selectedKey = ""; renderRows();
      $("ev-rows").scrollIntoView({block:"start"});
    } else if ("retry" in d) {
      failed = false; draw(); loadCatalog();
    }
  };
  window.addEventListener("encore-harness:job", () => {
    if (latest && !latest.archived && latest.job) {
      if (local?.job !== latest.job && active === "monitor") source = "local";
      local = {...latest, events};
    }
    if (active === "memory") {
      if (latest && !latest.running && !latest.archived) memoryView.refresh(memoryGroup());
    } else if (active !== "monitor" && source === "local") {
      const dest = $("ev-content");
      if (latest?.running && dest) dest.innerHTML = localView(currentJob());
      else draw();
    }
  });
  if (hasMemory) {
    const ready = () => {
      $("memory").hidden = !!status.fixed_repo;
      if (!status.fixed_repo && memoryView.hasLink()) openSection("memory");
    };
    if (status.fixed_repo != null) ready();
    else window.addEventListener("encore-harness:ready", ready, {once:true});
    window.addEventListener("hashchange", () => {
      if (status.fixed_repo === false && memoryView.hasLink()) openSection("memory");
      else if (active === "memory") switchToWork();
    });
  }
  if (!hasRepairCase) return;
  $("open-memory").hidden = !!availableSample("xml");
  $("open-memory").onclick = () => openSection("evolution","case");
  if (repairCase.hasLink()) openSection("evolution","case");
  window.addEventListener("hashchange", () => {
    if (repairCase.hasLink()) openSection("evolution","case");
    else if (source === "case") switchToWork();
  });
})();
