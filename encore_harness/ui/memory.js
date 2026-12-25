"use strict";

// This view never owns a worker. It reads persisted decisions, including older sessions.
const memoryView = (() => {
  const tabs = {projects:"Project memory", global:"Global memory", candidates:"Awaiting validation"};
  const links = {projects:"#memory", global:"#memory-global", candidates:"#memory-candidates"};
  const linkedTab = () => Object.keys(links).find(key=>location.hash === links[key]);
  const hasLink = () => Boolean(linkedTab());
  const label = value => "<span>" + esc(value) + "</span>";
  const code = value => "<code>" + esc(value) + "</code>";
  const amount = units => "¥" + (units / 1e8).toFixed(8);
  const timeLabel = epoch => {
    const date = new Date(epoch * 1000);
    return [date.getFullYear(), pair(date.getMonth()+1), pair(date.getDate())].join("-") +
      " " + pair(date.getHours()) + ":" + pair(date.getMinutes());
  };
  const titles = ["Fix free delivery", "Fix loyalty points", "Fix cancellation refunds"];
  const linked = s => s.source === "local" && s.runs.every(r => r.case);
  const name = s => s.repo ? verbatim(s.repo) : label(linked(s) ? "Three linked repairs" : "Local repository");
  const origin = s => ({xml:"XML exercise", demo:"Bundled example", connected:"Connected GitHub project",
    local:linked(s) ? "Guided series" : "Local history"})[s.source];
  const examples = '<aside class="mem-try"><strong>See memory across three tasks</strong>' +
    '<a href="?record=store&amp;step=54" target="_blank" rel="noopener">Watch recorded store repairs · Free</a>' +
    '<a href="?example=series" target="_blank" rel="noopener">Prepare three repairs · Paid after confirmation</a></aside>';
  let container, data, selected, tab, ticket = 0;

  function switchView(next) {
    tab = next;
    window.history.replaceState(null,"",location.pathname+location.search+links[tab]);
    render(selected);
  }
  function setupTabs() {
    const shared = data.global_memory;
    const available = shared?.schema === 1 && shared.available === true && Array.isArray(shared.rules);
    const counts = {projects:data.streams.length};
    if (available) {
      counts.global = shared.rules.filter(r=>r.origin !== "historical" && ["active","suspended"].includes(r.stage)).length;
      counts.candidates = shared.rules.filter(r=>r.origin !== "historical" && r.stage === "candidate").length;
    }
    for (const button of $("mem-tabs").querySelectorAll("button")) {
      const key = button.dataset.memoryTab;
      button.setAttribute("aria-pressed",String(key===tab));
      button.querySelector("b").textContent = counts[key] ?? "—";
    }
    $("mem-tabs").hidden = false;
    return available;
  }
  const ruleNames = {
    file_ranking:"Rank Python files by the clues in the request",
    test_peer:"Prioritize the module matching a test filename",
    module:"Prioritize a module named in the request",
    named:"Prioritize a file named in the request",
    definition:"Prioritize a matching definition",
    reference:"Prioritize code that refers to the requested symbol",
    lexical:"Prioritize matching words in source code",
    path:"Prioritize a matching file path"
  };
  const criteria = {
    need_sources:"This pattern needs support from more independent source repositories.",
    need_validation:"Waiting for evidence of better file selection in other repositories.",
    qualified:"The rule improved file selection across independent repositories.",
    regression:"A lost file hit or a still-failing test paused reuse of this rule.",
    incomplete:"The available records could not establish a complete comparison.",
    audit_only:"This frozen comparison does not authorize use in live tasks."
  };
  const outcomes = ["Hits gained","Hits lost","Ties"];
  function ruleCard(rule) {
    const historical = rule.origin === "historical" || rule.stage === "audit";
    const stage = {candidate:"Awaiting validation", active:"Approved for matching tasks", suspended:"Suspended"};
    const shade = {active:"live", suspended:"warn", candidate:""};
    const sources = rule.source_votes?.length ? rule.source_votes.map(s=>
      verbatim(s.repo + " (" + (s.net>0 ? "+" : "") + s.net + ")")).join("") :
      (rule.sources || []).map(verbatim).join("");
    const panel = {primary:"Original evaluation",replication:"Follow-up evaluation"}[rule.panel];
    const checks = rule.validation || [];
    const pause = rule.pause ? '<div class="mem-proof">' + label("Paused after use in") +
      verbatim(rule.pause.repo) + label(rule.pause.cause === "loss" ? "First file hit lost" :
      "The original test still failed.") + '</div>' : "";
    const facts = [[checks.length,"Validation repositories"],[rule.wins,outcomes[0]],
      [rule.losses,outcomes[1]],[rule.ties,outcomes[2]]];
    const total = [rule.wins,rule.losses,rule.ties].every(Number.isInteger) ?
      rule.wins + rule.losses + rule.ties : null;
    const proof = (rule.stage === "candidate" || rule.version) && Number.isFinite(rule.evidence) &&
      Number.isFinite(rule.required) ? '<div class="mem-proof">' + label("Evidence score / required") +
      code(rule.evidence + " / " + rule.required) + '</div>' : "";
    const comparison = historical && Number.isInteger(rule.baseline_hits) && Number.isInteger(rule.learned_hits) ?
      '<div class="mem-proof">' + label("First file hits without → with history") +
      code(rule.baseline_hits + " → " + rule.learned_hits) + '</div>' : "";
    const all = rule.all_changes ? '<div class="mem-proof">' +
      label("All changed choices · gains / losses / ties") + code(rule.all_changes.join(" / ")) + '</div>' : "";
    return '<article class="panel ev-panel mem-rule"><div class="mem-heading"><h2>' +
      esc(historical && panel || ruleNames[rule.rule] || "File selection rule") + '</h2>' +
      (historical ? '<span class="ev-stamp archive">Historical study only</span>' :
        '<span class="ev-stamp ' + shade[rule.stage] + '">' + esc(stage[rule.stage]) + '</span>') +
      (rule.version ? code(rule.version) : "") + '</div>' +
      (pause || (historical && panel ? "" : '<p>' + esc(criteria[rule.reason] || "Unconfirmed") + '</p>')) +
      '<div class="mem-origins">' + label(rule.source_votes?.length ? "Source projects (net votes)" : "Learned from") + (sources || "—") +
      (total != null ? label(total === 1 ? "1 paired file check" : total + " paired file checks") : "") +
      (!historical && rule.uses != null ? '<span class="mem-uses">' + label("Confirmed first-choice changes") +
        " <b>" + esc(rule.uses) + "</b></span>" : "") + '</div>' + comparison + proof + '<div class="mem-stats">' +
      facts.map(([n,title])=>"<div><b>" + esc(n ?? "—") + "</b>" + label(title) + "</div>").join("") +
      '</div>' + all + (checks.length ? '<details class="mem-receipt"><summary>Compare by repository</summary>' +
      '<table class="ev-metrics"><thead><tr><th scope="col">Repository</th>' +
      outcomes.map(title=>'<th scope="col">' + title + "</th>").join("") + "</tr></thead><tbody>" +
      checks.map(row=>'<tr><th scope="row" translate="no">' + esc(row.repo) + '</th>' +
        [row.wins,row.losses,row.ties].map(n=>"<td>" + esc(n ?? "—") + "</td>").join("") + '</tr>').join("") +
      '</tbody></table></details>' : "") + '</article>';
  }
  function archivedCandidates(study) {
    if (study?.origin !== "historical" || !Array.isArray(study.rules)) return "";
    const ready = study.rules.filter(r=>r.version);
    const single = study.rules.filter(r=>!r.version).map(r=>'<p>' +
      label(ruleNames[r.rule]) + " · " + (r.sources || []).map(verbatim).join(" ") +
      " · " + label("Insufficient source repositories") + '</p>').join("");
    return '<details class="mem-study mem-receipt mem-audit"><summary>' +
      label("Historical check of individual rules") + " · " + label(study.tasks+" tasks") + " · " +
      label(study.projects+" repositories") + '</summary><p>' +
      label("Only the first eligible comparison per repository counts. Full totals below include repeat repositories.") +
      " " + label(criteria.audit_only) + '</p><div class="mem-panels">' +
      ready.map(ruleCard).join("") + '</div>' + single + '</details>';
  }
  function collection(rules) {
    const pending = tab === "candidates";
    const rows = rules.filter(r=>r.origin !== "historical" &&
      (pending ? r.stage === "candidate" : ["active","suspended"].includes(r.stage)));
    const archive = pending ? [] : (data.global_memory.reports || []);
    const empty = '<section class="panel ev-empty"><h2>' +
        (pending ? "No rules waiting for validation" : "No shared rules yet") + '</h2><p>' +
        (pending ? "Verified coding tasks on connected GitHub repositories can contribute. Demos and read-only analysis are excluded." :
          "A candidate must first help locate code in repositories that did not teach it.") + '</p></section>';
    const guide = '<p class="mem-guide">' +
      label("Each comparison checks whether the first file matched a verified change with and without the rule.") + " " +
      label("File selection alone cannot establish better fixes or lower costs.") + '</p>';
    const gate = '<details class="mem-receipt mem-gate"><summary>How does a rule qualify?</summary>' +
      '<p>First, multiple projects must support the same pattern. The rule is then frozen and checked on other repositories.</p>' +
      '<p>Evidence grows with wins on independent projects. One project cannot qualify a rule.</p>' +
      '<p>Only the first scored comparison per repository counts. Ties carry no weight. Gains must survive removing any one repository and clear the evidence requirement.</p>' +
      '<p>Seven rules share a 5% false approval budget under a fair win-loss assumption. The score must reach 140. It is not a probability.</p>' +
      '<p>A lost file hit or a still-failing test after delivery suspends reuse.</p></details>';
    const study = archive.length ? '<section class="mem-study"><h2>' + ruleNames.file_ranking +
      '</h2><p>' + criteria.audit_only + '</p><div class="mem-panels">' +
      archive.map(ruleCard).join("") + '</div></section>' : "";
    const past = pending ? archivedCandidates(data.global_memory.study) : study;
    return (rows.length ? rows.map(ruleCard).join("") : empty) + gate + past + (rows.length || past ? guide : "");
  }
  function transfer(t) {
    const usage = {
      shadow:t.outcome ? "Compared separately. The candidate did not guide this run." :
        "The candidate stayed hidden. This run produced no score.",
      applied:t.delivery ? "The model received the suggestion from global memory." :
        "Global guidance was selected. Delivery is unconfirmed.",
      local:"Project guidance took priority.",
      unchanged:"Global memory left the first suggestion unchanged.",
      ineligible:"This run was outside the scope of global memory.",
      unavailable:"Global memory was unavailable."
    };
    const result = {win:"First file hit gained",loss:"First file hit lost",tie:"First file accuracy unchanged"};
    if (t.comparisons?.length) {
      return label(usage.shadow) + t.comparisons.map(c=>'<div>' + label(ruleNames[c.rule]) + " " +
        code(c.version) + " · " + label(result[c.outcome] || "Unconfirmed") + '</div>').join("");
    }
    const parts = [];
    if (ruleNames[t.rule]) parts.push(label(ruleNames[t.rule]));
    if (t.version) parts.push(code(t.version));
    parts.push(label(usage[t.status] || "Unconfirmed"));
    if (result[t.outcome]) parts.push(label(result[t.outcome]));
    return parts.join(" · ");
  }

  function headline(run) {
    if (run.decision === "duplicate") return "Repeated request detected";
    if (!run.committed) return "No history update";
    if (run.decision === "rollback") return "Rolled back";
    if (run.proposal === "propose") return "New policy candidate";
    if (run.after.approved > run.before.approved) return "New approval for reuse";
    if (run.after.experiences > run.before.experiences) return "New experience entry";
    if (run.trial === "confirmed") return "Policy confirmed for matching tasks";
    if (run.feedback === "recorded") return "Navigation vote saved";
    if (run.proposal === "defer") return "Policy proposal deferred";
    if (run.used) return "Previous lesson delivered";
    if (run.decision === "manual_review") return "Manual review needed";
    return run.after.history > run.before.history ? "Task recorded" : "Run recorded";
  }
  function inputs(r) {
    const lines = [];
    if (r.transfer?.delivery) lines.push(label("Global memory"));
    else if (r.eligible_votes != null) lines.push(label(r.eligible_votes + " prior votes available"));
    if (r.first_changed) {
      lines.push(label(r.same_file ? "Changed the starting excerpt" : "Changed the starting file"));
      lines.push(label("Line " + r.static_line + " → line " + r.first_line));
    } else if (r.first_changed === false) lines.push(label("Kept the original first choice"));
    if (r.used) lines.push(label("Previous lesson delivered"));
    if (r.policy_reason === "confirmed") lines.push(label("Policy confirmed for matching tasks"));
    if (!lines.length) lines.push(label("No confirmed use of prior guidance."));
    return lines.join(' <span aria-hidden="true">·</span> ');
  }
  function recorded(r) {
    if (r.decision === "duplicate") return "This run adds no second vote to learning history.";
    if (!r.committed) return "This run did not update shared history.";
    if (r.feedback === "recorded") return "The verified edit can guide future source searches.";
    if (r.signal === "no_stable_failure") return "The repository tests did not establish a stable failure before the edit. No navigation vote was added.";
    if (r.decision === "manual_review") return "Saved for review. The edit was outside the independent check.";
    if (r.feedback === "uninformative") return "The edit did not distinguish the candidate locations.";
    if (r.feedback === "unverified") return "The evidence did not qualify for a new navigation vote.";
    return "No new navigation vote";
  }
  function policy(r) {
    if (!r.committed) return label("No policy update");
    if (r.proposal === "defer" && r.credit != null && r.forecast != null && r.credit < r.forecast) {
      return label("Estimated savings fell below the cost of drafting a policy.") +
        '<div class="mem-quote">' + label("Potential savings") + code(amount(r.credit)) +
        label("Estimated proposal cost") + code(amount(r.forecast)) + "</div>";
    }
    if (r.candidate) {
      const edits = Object.entries(r.candidate.edits).map(([field,value])=>
        code(field + " = " + (Array.isArray(value) ? value.join(" → ") : value))).join(" · ");
      return label("A candidate was saved for comparison on later tasks.") +
        '<div class="mem-quote">' + code(r.candidate.version) + edits + '</div>';
    }
    if (r.proposal === "invalid") return label("The proposal failed validation.");
    if (r.proposal === "unavailable") return label("Proposal unavailable");
    if (r.proposal === "defer") return label("Policy proposal deferred");
    if (r.branch === "experience") return label("This follow-up examined reusable experience.");
    if (r.trial || r.compared) {
      const outcome = {confirmed:"Policy confirmed for matching tasks", probation:"Trial use on matching tasks",
        wait:"Waiting for more evidence", regression:"Regression detected", rollback:"Rolled back",
        more_expensive:"Higher cost", cache_sensitive:"Savings depended on cache hits"};
      return label("Separate comparison") + " · " + label(outcome[r.decision === "rollback" ? r.decision : r.trial] || "Inconclusive");
    }
    if (r.schedule === "no_test_target") return label("No suitable test target was found for a policy proposal.");
    if (r.schedule === "no_cues") return label("No matching task cues for a policy proposal.");
    if (r.schedule === "no_headroom") return label("No budget remained for follow-up work.");
    return label("No new policy candidate recorded.");
  }
  function runDetails(r, ordinal, runs) {
    const changes = [["history","Distinct tasks"],["episodes","Retained observations"],["navigation","Navigation votes"],
      ["experiences","Experience entries"],["approved","Approved for reuse"],["policies","Policy trials"]];
    const versions = r.next_policy ? code(r.policy + " → " + r.next_policy) : code(r.policy);
    const stage = (title, html) => "<div><h3>" + title + '</h3><div class="mem-description">' + html + "</div></div>";
    const title = r.case ? titles[r.case-1] : "Run " + ordinal;
    const evidence = [];
    if (r.accepted != null) evidence.push(label(r.accepted ? "Patch verified" : "Patch not verified"));
    if (r.after.episodes > r.before.episodes) evidence.push(label("One observation saved for later review."));
    const original = runs.findIndex(item=>item.task === r.task && item.committed);
    if (r.decision === "duplicate" && original >= 0 && original < ordinal-1) {
      evidence.push(label("Same request as run " + (original+1) + "."));
    }
    evidence.push(label(recorded(r)));
    for (const [key, title] of [["helped","Clues supported by this edit"],["missed","Clues contradicted by this edit"]]) {
      const names = r.clues?.[key] || [];
      if (names.length) evidence.push('<div class="mem-clues"><strong>' + label(title) + '</strong>' +
        names.map(k=>label(ruleNames[k])).join("") + '</div>');
    }
    const summary = r.before.history + " → " + r.after.history;
    return '<details class="mem-run"' + (ordinal === runs.length ? " open" : "") + '><summary><div class="mem-mark">' +
      esc(ordinal) + '</div><div class="mem-title"><strong>' + esc(title) + '</strong><small>' +
      label(timeLabel(r.time)) + " · " + label("Task ID") + " " + code(r.task) + '</small></div>' +
      '<div class="mem-outcome">' + label(headline(r)) + '<small>' + label("Tasks in history") + " " +
      esc(summary) + '</small></div>' + ico("down") + '</summary><div class="mem-body">' +
      '<div class="mem-stages">' + stage("Prior guidance",inputs(r)) +
      (r.transfer ? stage("Global memory",transfer(r.transfer)) : "") +
      stage("New evidence",evidence.join(" ")) + stage("Policy decision",policy(r)) + '</div>' +
      '<details class="mem-receipt"><summary>Before and after</summary><div class="mem-values">' +
      changes.map(([field, title])=>'<div>' + label(title) + code(r.before[field] + " → " + r.after[field]) + '</div>').join("") +
      '</div><div class="mem-versions">' + label(r.next_policy ? "Policy now → next matching task" : "Execution policy") +
      versions + '</div><div class="mem-versions">' + label("Run ID") + code(r.id) +
      label("Separate comparison") + label(r.compared ? "Yes" : "No") + '</div></details></div></details>';
  }
  function show(s) {
    selected = s.id;
    container.querySelectorAll("[data-memory]").forEach(button =>
      button.setAttribute("aria-pressed",String(button.dataset.memory === selected)));
    const c = s.counts;
    const stats = [[c.history,"Distinct tasks"],[c.learned,"New ranking votes"],
      [c.approved,"Approved for reuse"],[c.policies,"Policy trials"]];
    const aside = s.source === "xml" ? "The original XML exercise has separate history for each language." :
      linked(s) ? "These repairs share memory only within this series." :
      "Task records stay in this group.";
    const duplicates = s.runs.filter(r=>r.decision === "duplicate").length;
    $("mem-content").innerHTML = '<div class="mem-heading"><h2>' + name(s) + '</h2><span class="ev-stamp">' +
      esc(origin(s)) + '</span></div><p>' + esc(aside) + '</p><div class="mem-stats">' +
      stats.map(([n,title])=>"<div><b>" + esc(n ?? "—") + "</b>" + label(title) + "</div>").join("") +
      '</div><div class="mem-note">' + (s.preloaded ? label(s.preloaded + " preloaded ranking votes are excluded from new votes.") : "") +
      (duplicates ? label(duplicates + " repeated runs did not count as new tasks.") : "") +
      '</div><div class="mem-timeline"><h3>Run history</h3>' + label("Newest first") + '</div>' +
      s.runs.slice().reverse().map((r,i)=>runDetails(r,s.runs.length-i,s.runs)).join("");
  }
  function render(preferred) {
    const available = setupTabs();
    if (tab !== "projects") {
      container.innerHTML = available ? collection(data.global_memory.rules) :
        '<p class="mem-warning" role="status">Global memory is unavailable. No approval status can be verified.</p>';
      return;
    }
    const warning = data.skipped || data.truncated ?
      '<p class="mem-warning" role="status">Partial history. Incomplete, inconsistent or over-limit records may be missing.</p>' : "";
    if (!data.streams.length) {
      $("mem-data").innerHTML = warning + '<section class="panel ev-empty"><h2>No verified coding history yet</h2>' +
        '<p>Finish a coding task to see a record here. Analysis and replays do not add memory.</p></section>' + examples;
      return;
    }
    const wanted = data.streams.find(s=>s.id === preferred);
    const missing = preferred && !wanted ? '<p class="mem-warning">This group is unavailable. Showing the most recent group.</p>' : "";
    const groups = data.streams.map(s=>'<button type="button" data-memory="' + esc(s.id) + '">' +
      "<strong>" + name(s) + '</strong><small>' + label(origin(s)) + " · " + code(s.id.slice(0,6)) + "</small>" +
      label(s.runs.length === 1 ? "1 run" : s.runs.length + " runs") + "</button>").join("");
    $("mem-data").innerHTML = warning + missing + '<div class="mem-grid"><aside class="mem-groups">' +
      '<div class="mem-heading"><h2>Memory groups</h2>' + label(data.streams.length) + '</div><div class="mem-choices">' +
      groups + '</div></aside><section id="mem-content" class="panel" aria-live="polite"></section></div>' + examples;
    show(wanted || data.streams[0]);
  }
  async function refresh(preferred = selected) {
    const current = ++ticket;
    $("mem-live").hidden = !status.running;
    $("mem-refresh").disabled = true;
    $("mem-data").setAttribute("aria-busy","true");
    try {
      const result = await request("/api/memory");
      if (current !== ticket) return;
      if (result.schema !== 1 || !Array.isArray(result.streams)) throw Error();
      data = result;
      render(preferred);
    } catch {
      if (current === ticket) {
        data = null;
        $("mem-tabs").hidden = true;
        $("mem-data").innerHTML = '<p role="alert">Local history could not be loaded. Refresh to try again.</p>';
      }
    } finally {
      if (current === ticket) {
        $("mem-refresh").disabled = false;
        $("mem-data").removeAttribute("aria-busy");
      }
    }
  }
  function mount(page, preferred) {
    tab = linkedTab() || "projects";
    if (!hasLink()) window.history.replaceState(null,"",location.pathname+location.search+"#memory");
    page.innerHTML = '<div class="ev-title mem-top"><div><h1 id="evidence-title">Cross-task memory</h1>' +
      '<p>Project histories stay separate. Sharing a rule requires evidence from other repositories.</p></div>' +
      '<button class="ev-link" type="button" id="mem-refresh">' + ico("redo") + 'Refresh</button></div>' +
      '<div id="mem-tabs" role="group" aria-label="Memory scope" hidden>' +
      Object.entries(tabs).map(([key,title])=>'<button type="button" data-memory-tab="' + key +
        '" aria-controls="mem-data">' + label(title) + '<b></b></button>').join("") + '</div>' +
      '<p id="mem-live" role="status" hidden>A task is running. Saved results will refresh at completion.</p>' +
      '<div id="mem-data"><p role="status">Reading local history…</p></div>';
    container = $("mem-data");
    $("mem-tabs").onclick = e => {
      const b = e.target.closest("[data-memory-tab]");
      if (b && tab !== b.dataset.memoryTab) switchView(b.dataset.memoryTab);
    };
    container.onclick = e => {
      const b = e.target.closest("[data-memory]");
      if (b) show(data.streams.find(s=>s.id === b.dataset.memory));
    };
    $("mem-refresh").onclick = () => refresh();
    refresh(preferred || selected);
  }
  function leave() {
    ticket++;
    data = null;
    container = null;
    if (hasLink()) window.history.replaceState(null,"",location.pathname+location.search);
  }
  return {hasLink, mount, leave, refresh};
})();
