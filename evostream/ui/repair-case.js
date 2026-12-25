"use strict";

// A separate read-only study. The monitor continues to own the live task and its draft.
const repairCase = (() => {
  const links = ["#xml-memory", "#xml-context", "#xml-results"];
  const hasLink = () => links.includes(location.hash);
  const fmt = n => Number(n).toLocaleString("en-US");
  const percent = n => (100*n).toFixed(2) + "%";
  const fee = n => "¥" + (n/1e8).toFixed(5);
  const code = value => '<code translate="no">' + esc(value) + '</code>';
  const text = value => '<span>' + esc(value) + '</span>';
  const stepNames = ["Cross-task memory", "Context decisions", "Tests and cost"];
  const actions = [
    "Rerun the reported memory test. It passes without edits.",
    "Read the streaming test to check what it measures.",
    "Search for how the parser handles custom dictionaries.",
    "Read the parser callbacks for opening and closing tags.",
    "Inspect how a child value is added to its parent.",
    "Read the callback logic again from a narrower range.",
    "Search the parser and tests for missing-key behavior.",
    "Check an existing dictionary test for expected behavior.",
    "Inspect the code that attaches repeated XML elements.",
    "Check how a first value is stored.",
    "Check membership before reading the value at that key.",
    "Test a dictionary that returns DEFAULT for a missing key.",
    "Run the original test file. All 55 tests pass.",
    "Submit the patch. Independent tests follow submission."
  ];
  let data, stage = 0, task = 22, call = 7, view;
  function setLink(index) {
    const url = new URL(location.href);
    url.hash = links[index] || "";
    if (url.href !== location.href) window.history.replaceState(null,"",url);
  }
  function leave() {
    if (hasLink()) setLink(-1);
    view = null;
  }
  function headline() {
    return '<header class="rc-head"><div class="rc-caption"><b>' + ico("check") + 'Local recalculation</b>' +
      code(data.recorded.repo + " · " + data.recorded.base.slice(0,8)) + '</div>' +
      '<button type="button" class="rc-retry" data-verify>' + ico("redo") + 'Verify again</button></header>' +
      '<h2>Why does the XML parser invent a value?</h2>' +
      '<p>A custom dictionary returns DEFAULT for missing keys. The parser treats it as existing data and inserts it into the list.</p>' +
      '<div class="rc-example">' + code("<a><b>1</b><b>2</b></a>") + ico("right") +
      '<div>' + text("Values of b before the fix") + code('["DEFAULT", "1", "2"]') + '</div>' + ico("right") +
      '<div>' + text("Values of b after the fix") + code('["1", "2"]') + '</div></div>';
  }
  function render() {
    view.innerHTML = '<div class="rc-study">' + headline() +
      '<nav class="rc-nav" aria-label="Repair evidence">' + stepNames.map((name,i) =>
        '<button type="button" data-stage="' + i + '" aria-pressed="' + (i===stage) + '"><b>' +
        (i+1) + '</b>' + text(name) + '</button>').join("") +
      '</nav><section id="rc-body" class="panel" aria-live="polite"></section>' +
      '<footer class="rc-foot"><p>Free local check of recorded evidence. No model or test rerun, and no change to your memory.</p>' +
      '<button type="button" data-stage="' + (stage+1)%3 + '">' +
      (stage===2 ? "Back to memory" : stage===0 ? "See context decisions" : "Compare results") + ico("right") +
      '</button></footer></div>';
    body();
  }
  function body() {
    const node = view.querySelector("#rc-body");
    if (stage===0) {
      node.innerHTML = '<div class="rc-grid"><div class="rc-history"><h3>How much history can the harness use?</h3>' +
        '<div class="rc-count"><label for="rc-count">Development tasks</label><output id="rc-number" for="rc-count"></output></div>' +
        '<input id="rc-count" type="range" min="0" max="22" step="1" value="' + task + '">' +
        '<div class="rc-marks">' + [0,5,6,11,22].map(n => '<button type="button" data-tasks="' + n + '">' +
          (n===0 ? "No history" : n===22 ? "All 22" : n) + '</button>').join("") +
        '</div><div id="rc-counts"></div></div><div id="rc-rank"></div></div>' +
        '<details class="rc-disclose"><summary>Why the order changes</summary><div id="rc-weights"></div></details>' +
        '<details class="rc-disclose"><summary>Does memory always help? Check two other projects.</summary>' +
        '<p>Only the first file is scored here. Change the history above to compare with the file the maintainer edited.</p><div id="rc-other"></div></details>';
      memory();
    } else if (stage===1) {
      node.innerHTML = '<div class="rc-chart-head"><h3>What reached the model on each request?</h3>' +
        '<div class="rc-key"><span>Before shortening</span><span>Sent</span></div></div>' +
        '<div class="rc-total">' + text("Total chat bytes") + '<b>' + fmt(data.sizes.raw) + ' → ' + fmt(data.sizes.sent) +
        '</b><strong>−' + percent(1-data.sizes.sent/data.sizes.raw) + '</strong>' + text("Select a bar to inspect the decision.") + '</div>' +
        '<div class="rc-chart" role="group" aria-label="Select a model call">' + data.requests.map(r=>
          '<button type="button" aria-label="Model call ' + r.call + '" data-call="' + r.call + '">' +
          '<span class="rc-track"><i style="height:' + percent(r.raw_bytes/data.peak) + '">' +
          '<em style="height:' + percent(r.sent_bytes/r.raw_bytes) + '"></em></i></span><b>' + r.call + '</b></button>').join("") +
        '</div><div id="rc-turn"></div><details class="rc-disclose"><summary>All 14 calls and the measurement method</summary>' +
        '<div class="rc-counts">' + metric("Original chat bytes",fmt(data.sizes.raw)) + metric("Sent chat bytes",fmt(data.sizes.sent)) +
        metric("Fewer bytes",percent(1-data.sizes.sent/data.sizes.raw)) + '</div>' +
        '<p>The same 14 requests were measured with and without history shortening and line references. This holds the actions fixed. The byte difference is not a token or fee reduction.</p>' +
        '<p>Existing tool limits still apply. Shortening old results removed 69,616 serialized bytes. References removed another 892. These totals count messages again each time they were sent.</p></details>';
      context();
    } else {
      node.innerHTML = results();
    }
  }
  function metric(key,value) {
    return '<div><strong>' + esc(value) + '</strong>' + text(key) + '</div>';
  }
  function memory() {
    const step = data.history[task], start = data.history[0];
    $("rc-count").value = task;
    $("rc-number").textContent = task + " / 22";
    view.querySelectorAll("[data-tasks]").forEach(b=>b.setAttribute("aria-pressed",Number(b.dataset.tasks)===task));
    $("rc-counts").innerHTML = '<div class="rc-counts">' + metric("Useful votes",step.votes) +
      metric("Unverified",step.unverified) + metric("No distinction",step.uninformative) +
      '</div><p>Only verified edits that distinguish candidates get a vote. The XML task cannot vote for itself.</p>';
    const kind = {definition:"Function definition",reference:"Code reference",lexical:"Text match"};
    $("rc-rank").innerHTML = '<h3>First excerpt shown to the model</h3><div class="rc-paths"><div>' +
      text("No history") + code(start.xml) + '</div>' + ico("right") + '<div>' +
      text(task===22 ? "Recorded with memory" : "Recalculated ranking") + code(step.xml) + '</div></div>' +
      '<div class="rc-note">' + text(kind[step.xml_features[0]]) + '</div>' +
      '<p>The agent edited lines 175 and 181. Memory changed the starting point, but the final suggestion was farther from the fix.</p>';
    const weight = f => step.weights[f]?.weight || 0;
    const locations = [[209,"definition"],[222,"reference"],[385,"lexical"]];
    const signals = [["test_peer","Matching test file"],["definition",kind.definition],["reference",kind.reference]];
    $("rc-weights").innerHTML = '<p>A signal gets a positive vote when candidates with it were closer to a verified edit, and a negative vote when they did worse. A lead of one vote has no effect.</p>' +
      '<table class="rc-table"><thead><tr><th scope="col">Signal</th><th scope="col">For</th><th scope="col">Against</th><th scope="col">Weight</th></tr></thead><tbody>' +
      signals.map(([key,label]) => {
        const vote = step.weights[key];
        return '<tr><th scope="row">' + label + '</th><td>' + (vote?.wins || 0) + '</td><td>' +
          (vote?.losses || 0) + '</td><td>' + weight(key).toFixed(2) + '</td></tr>';
      }).join("") + '</tbody></table>' +
      '<p>All 12 candidates share the matching test filename. Past outcomes change the weight of definitions and references. The first candidate wins a tie.</p>' +
      '<div class="rc-scores">' + locations.map(([line,signal]) =>
        '<div>' + code(":" + line) + text(kind[signal]) + '<b>' +
        Math.max(0,weight("test_peer")+weight(signal)).toFixed(2) + '</b></div>').join("") +
      '</div><p>Scores shown for the first candidate of each type. The recorded run used all 22 tasks. Moving the slider only recalculates the ranking.</p>';
    $("rc-other").innerHTML = [["Click","click","src/click/types.py"],["Django","django","django/core/servers/basehttp.py"]].map(([name,key,path])=>{
      const hit=step[key].split(":")[0]===path;
      return '<div class="rc-other"><b translate="no">' + name + '</b><div>' + text("First choice") + code(step[key]) +
        '</div><div>' + text("Maintainer edit") + code(path) + '</div><strong class="' + (hit?"rc-good":"rc-miss") + '">' +
        (hit?"File matched":"Miss") + '</strong></div>';
    }).join("");
  }
  function context() {
    const r=data.requests[call-1], folded=r.folded-(data.requests[call-2]?.folded || 0);
    view.querySelectorAll("[data-call]").forEach(b => b.setAttribute("aria-pressed",Number(b.dataset.call)===call));
    const q = n => "¥" + (n/1e8).toFixed(8);
    const decision = folded ? "Shorten older outputs" : r.candidate_tokens ? "Preserve the cached prefix" : "No eligible output yet";
    const why = folded ? "Estimated savings exceeded the cost of refilling the cache." :
      r.candidate_tokens ? "Rewriting earlier messages would cost more than the expected savings." :
      "There is no older output worth shortening yet.";
    $("rc-turn").innerHTML = '<div class="rc-grid"><div><div class="rc-turn-title"><b>' + call + ' / 14</b>' +
      '<h3>' + decision + '</h3></div><p>' + why + '</p>' +
      '<div class="rc-counts">' + metric("Newly shortened",fmt(folded)) + metric("Shortened so far",fmt(r.folded)) +
      metric("Protected outputs",fmt(r.pinned)) + '</div>' +
      '<div class="rc-action">' + ico("terminal") + '<div><b>Agent action after this request</b><p>' + actions[call-1] + '</p></div></div></div>' +
      '<div class="rc-facts">' + field("Chat bytes",fmt(r.raw_bytes) + " → " + fmt(r.sent_bytes)) +
      field("Expected saving",q(r.saving_units)) + field("Cache refill estimate",q(r.refill_units)) +
      field("Cached / input tokens",fmt(r.cached) + " / " + fmt(r.input)) +
      (r.references ? field("Repeated lines referenced","#" + r.target_tool + " → #" + r.source_tool) : "") +
      '<p>Estimates use earlier receipts. The token counts come from this request. Recent results and the latest error stay protected.</p></div></div>';
  }
  function field(key,value) {
    return '<div class="rc-field">' + text(key) + '<strong>' + esc(value) + '</strong></div>';
  }
  function results() {
    const runs = data.recorded.runs;
    const row = (name,read) => '<tr><th scope="row">' + name + '</th>' + runs.map(r => '<td>' + esc(read(r)) + '</td>').join("") + '</tr>';
    const change = (a,b) => "−" + percent(1-b.units/a.units);
    return '<div class="rc-result-head"><h3>Three historical runs on the same revision</h3>' +
      '<span>DeepSeek Flash · One run per setup</span></div>' +
      '<table class="rc-table"><thead><tr><th scope="col">XML repair</th><th scope="col">Original</th><th scope="col">Navigation only</th><th scope="col">With memory</th></tr></thead><tbody>' +
      row("Model calls",r=>r.calls) + row("Input tokens",r=>fmt(r.input)) +
      row("Uncached input",r=>fmt(r.input-r.cached)) + row("Output tokens",r=>fmt(r.output)) +
      row("Estimated fee",r=>fee(r.units)) +
      row("Independent acceptance",r=>r.accepted?"Passed":"No submission") +
      row("New / original tests passed",r=>r.accepted?r.acceptance+" / "+r.regression:"—") + '</tbody></table>' +
      '<div class="rc-conclusion"><strong>' + change(runs[0],runs[2]) + '</strong><div><b>Estimated fee compared with the original</b>' +
      '<p>Both submitted the same patch. Static navigation used all 26 calls without submitting. One run per setup cannot isolate the effect of memory.</p></div></div>' +
      '<details class="rc-disclose"><summary>What changed in the code?</summary>' +
      '<p>At lines 175 and 181, the agent checked for the key before reading it. This prevents a fallback value from entering the XML output.</p>' +
      '<div class="rc-patch"><code>− try:<br>+ if key in item:<br>&nbsp; &nbsp; &nbsp; value = item[key]<br>&nbsp; &nbsp; &nbsp; …<br>− except KeyError:<br>+ else:</code></div>' +
      '<p>Two checks failed on the original source. The patch passed all 57 updated tests and all 55 original tests in separate clean containers. The suites overlap.</p></details>' +
      '<details class="rc-disclose"><summary>Check against the other memory comparisons</summary>' +
      '<p>Across 11 tasks selected because memory changed the first suggestion, the original had the most accepted patches. Navigation with memory passed one more task than static navigation.</p>' +
      '<div class="rc-counts">' + runs.map((r,i)=>metric(["Original","Navigation only","With memory"][i],r.selected_pass+" / "+data.recorded.selected)).join("") +
      '</div><p>All three setups used context management. The original lacked navigation. The other two used the same navigation with memory off or on. The static run came last.</p>' +
      '<p>Historical worker version 0.3.0.dev9+local.1. This example was selected after evaluation and does not estimate performance on new tasks.</p></details>';
  }
  async function mount(node) {
    view = node;
    stage = hasLink() ? links.indexOf(location.hash) : 0;
    setLink(stage);
    node.innerHTML = '<p role="status">Recomputing from recorded measurements…</p>';
    node.onclick = e => {
      const b=e.target.closest("button");
      if (!b) return;
      const d=b.dataset;
      if (d.stage!=null) {
        stage=Number(d.stage); setLink(stage); render();
        node.querySelector('[data-stage="'+stage+'"]').focus({preventScroll:true});
        if (node.getBoundingClientRect().top < -70) node.querySelector(".rc-nav").scrollIntoView({block:"start"});
      } else if (d.tasks!=null) { task=Number(d.tasks); memory(); }
      else if (d.call!=null) { call=Number(d.call); context(); }
      else if ("verify" in d) { task=22; call=7; mount(node); }
    };
    node.oninput = e => {
      if (e.target.id==="rc-count") {task=Number(e.target.value); memory();}
    };
    try {
      const result = await request("/api/repair-case");
      if (!node.isConnected || view !== node) return;
      if(result.schema!==1 || result.history.length!==23 || result.requests.length!==14)throw Error();
      data = {...result,peak:Math.max(...result.requests.map(r=>r.raw_bytes))};
      render();
    } catch {
      if (node.isConnected && view===node) node.innerHTML =
        '<p role="alert">The recording could not be verified. No run was started.</p><button type="button" class="rc-retry" data-verify>Try again</button>';
    }
  }
  return {mount,leave,hasLink};
})();
