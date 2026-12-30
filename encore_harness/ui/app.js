"use strict";

const $ = id => document.getElementById(id);
const icons = {
  folder:'M3 7V5a1 1 0 0 1 1-1h6l2 3h8a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7zm0 3h18',
  sliders:'M4 7h5m4 0h7M4 17h10m4 0h2M9 4v6h4V4zM14 14v6h4v-6z',
  pencil:'m4 16 12-12 4 4-12 12H4zM13 7l4 4',
  flask:'M9 3h6m-5 0v7L4 20q-.5 1 1 1h14q1.5 0 1-1l-6-10V3M7 15h10',
  send:'M3 4l18 8-18 8 3-8zM6 12h15',
  shield:'M12 2 3 6v5q0 7 9 11 9-4 9-11V6zM8 12l3 3 5-6',
  branch:'M5 5v9q0 5 5 5h8m-4-4 4 4-4 4M5 13q0-6 6-6h7m-4-4 4 4-4 4',
  pulse:'M2 12h5l3-8 4 16 3-8h5',
  history:'M3 12a9 9 0 1 0 3-6.7L3 8m0-5v5h5m4-1v5l3.5 2',
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 4 2.8c-1 .4-1 1-1 2.2m0 3h.01',
  plus:'M12 5v14M5 12h14', x:'m6 6 12 12M6 18 18 6',
  terminal:'M4 4h16q2 0 2 2v12q0 2-2 2H4q-2 0-2-2V6q0-2 2-2m3 5 3 3-3 3m6 0h4',
  stack:'m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5',
  file:'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4',
  play:'M6 4v16l13-8z', pause:'M6 5h4v14H6zM14 5h4v14h-4z',
  prev:'M5 5v14m14-1-10-6 10-6z', next:'M19 5v14M5 18l10-6L5 6z',
  left:'m15 6-6 6 6 6', right:'m9 6 6 6-6 6', down:'m6 9 6 6 6-6',
  arrow:'M4 12h16m-6-6 6 6-6 6', give:'M21 12H3m7-7-7 7 7 7',
  eye:'M2 12Q12-3 22 12 12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  learn:'m2 9 10-5 10 5-10 5zM6 11v5q6 5 12 0v-5m4-2v7',
  compare:'M4 7h15l-4-4M20 17H5l4 4M19 7l-4 4M5 17l4-4',
  check:'m4 12 5 5L20 6', redo:'M3 11a9 9 0 1 1 2 7M3 4v7h7',
  clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0m-10-6v6l4 2',
  flag:'M5 22V4c5-5 9 4 15-1v11c-6 5-10-4-15 1',
  book:'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',
  code:'m7 7-5 5 5 5m10-10 5 5-5 5m-3-13-4 16',
  list:'M8 6h13M8 12h13M8 18h13M3 6h.1M3 12h.1M3 18h.1',
};
const ico = name => '<svg aria-hidden="true" class="icon" viewBox="0 0 24 24"><path d="' + icons[name] + '"/></svg>';
document.querySelectorAll("[data-icon]").forEach(el => el.outerHTML = ico(el.dataset.icon));
const esc = text => String(text ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const pair = v => String(v).padStart(2,"0");
const seconds = ms => ((ms || 0)/1000).toFixed(2) + "s";
const time = ms => pair(Math.floor(ms/60000)) + ":" + pair(Math.floor(ms/1000)%60);
const last = (list, test) => list.slice().reverse().find(test);
const replayNames = [
  "Observe an ordinary fix","Create a candidate lesson","Wait for more evidence",
  "Draft a rule for using the lesson","Test the hint separately","Approve the hint",
  "Use the hint on a new task","Withdraw a harmful hint","Continue without the hint"
];
// These checks belong to one run. They never count as a change to future policy.
const skillStages = {
  skill_candidate:"Captured", skill_ready:"Registered", skill_skipped:"Skipped",
  skill_passed:"Symptom cleared", skill_failed:"Still failing", skill_unavailable:"Inconclusive",
  skill_delivered:"Feedback sent", skill_guard:"API warning", skill_guard_sent:"Warning sent"
};
const isTaskCheck = e => e?.actor==="harness" && e.worker!=="shadow" && Object.hasOwn(skillStages,e.kind);
const isCheckDelivery = e => isTaskCheck(e) && ["skill_delivered","skill_guard_sent"].includes(e.kind);
const checkWarning = e => ["skill_failed","skill_unavailable","skill_guard"].includes(e?.kind);
const major = e => isTaskCheck(e) || e.impact === "intervene" || e.impact === "learn" || e.impact === "withdraw" ||
  ["comparison","authoring","reuse","suspended","recall_skipped","no_eligible_action","review","wait","observe"].includes(e.kind);
const control = (id,icon,label,cls="icon-btn") => '<button type="button" class="'+cls+'" title="'+label+'" aria-label="'+label+'" id="'+id+'">'+ico(icon)+'</button>';
const embedded = $("replay-data");
const standalone = Boolean(embedded) || location.protocol === "file:";
let samples, status = {}, mode = "replay", run = 6, events = [], pointer = -1, inspected = null, filter = "all";
let playing = false, timer, speed = 1, latest = null, pollId, generation = 0, connectionLost = false;
let posting = false;
const data = () => samples.jobs[run];
const scriptedReplay = () => mode === "replay";
const playingReplay = () => scriptedReplay() || mode === "recording";
const cursor = () => inspected ?? pointer;
const message = (node, text) => { $(node).hidden = !text; $(node).textContent = text || ""; };
const isShadow = e => e?.worker === "shadow";
const verbatim = text => '<span translate="no">'+esc(text)+'</span>';
const panel = (label, body, cls="") => {
  const raw=cls==="memory" || ["Recorded test","Git repository","Base commit"].includes(label);
  return '<div class="note '+cls+'"><strong>'+esc(label)+'</strong><p'+(raw?' translate="no"':'')+'>'+esc(body)+'</p></div>';
};
const hasLearning = e => !!e && !isTaskCheck(e) && ["learn","withdraw"].includes(e.impact);
function dialog(title,body) {
  pause();
  $("modalhead").textContent = title;
  $("dialogbody").innerHTML = body;
  if (!$("modal").open) $("modal").showModal();
  $("modal").scrollTop = 0;
}
function closeDialog() { $("modal").close(); }
$("close").onclick = closeDialog;
$("modal").addEventListener("click", e => {
  if (!posting && e.target === $("modal")) {
    const b = $("modal").getBoundingClientRect();
    if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom) closeDialog();
  }
});
function showGuide() {
  const guide = [
    ["branch","blue","Run map","The solid module is the selected event. Pale modules were visited. Gray modules have no events yet. Select a visited module to inspect its latest output up to this point. The dashed line shows how stored decisions can affect later tasks."],
    ["terminal","blue","Agent Loop","The model picks the next action. Mini runs a tool, returns the result to the model and repeats until submission or a stop. Select a counter to inspect its latest step."],
    ["stack","green","Adaptive Harness","Encore Harness observes the loop, manages context and sends guidance. The counters separate local rechecks, confirmed feedback and changes to future behavior."],
    ["eye","green","Watching","The harness is following the run. Finding a possible hint does not mean it reached the agent."],
    ["give","green","Helping this task","A hint was sent, a different file was suggested or an older result was shortened. This changes what the agent sees."],
    ["flask","green","In-task check","The harness can capture a short program the agent wrote to reproduce a failure. If it fails consistently on the original code, the harness can run it again after an edit. A passing check covers only that symptom. It cannot approve a patch or a future policy."],
    ["book","green","Guidance","Task check shows what ran. Guidance shows when the model received the result. It can also show suggestions from earlier tasks or navigation hints. Open the node to see the source and delivery status."],
    ["compare","green","Checking an idea","A separate attempt may test a change. Its patch stays separate from the one you receive."],
    ["learn","green","Learning for later","Proposals need evidence from other tasks. Only confirmed changes can guide future work. An unreliable hint can be withdrawn."]
  ];
  dialog("How to read a run", guide.map(([icon,color,title,body]) =>
    '<div class="guideitem '+color+'">'+ico(icon)+'<div><b>'+title+'</b><p class="dialogtext">'+body+'</p></div></div>').join("") +
    panel("Step output","Pick an activity to pause and inspect that step. Select a shortcut under the output to jump to a command result or decision. Red lines were removed and green lines were added.") +
    panel("About replays","Replay this run uses the events from your completed task. Store repairs contains recorded DeepSeek calls. Runs 01–09 use scripted model replies and simulated fees. Replaying any of them is free.") +
    '<div class="dialogfoot"><button class="text-btn" id="showall">Browse replays '+ico("arrow")+'</button><button class="dark-btn" id="gotit">Got it</button></div>');
  $("gotit").onclick=closeDialog;
  $("showall").onclick=browse;
}
async function browse() {
  if(!samples){
    try { samples=await request("/replay.json"); }
    catch { message("error","Recordings are unavailable. Live execution is separate.");return; }
  }
  const check=(standalone?samples.check:status.task_example)?
    '<button class="store-record" id="open-check">'+ico("flask")+'<span><strong>In-task check</strong><small>Recorded DeepSeek run · One task · No replay fees</small></span>'+ico("right")+'</button>':"";
  dialog("Replay library",check+'<button class="store-record" id="open-store">'+ico("history")+'<span><strong>Store repairs</strong><small>Recorded DeepSeek run · Three tasks · No replay fees</small></span>'+ico("right")+'</button>'+
    '<p class="dialogtext">Scripted model · Follow one memory across nine Python fixes.</p>'+
    '<div class="list">'+samples.jobs.map((job,i) =>
    '<button class="case '+(scriptedReplay()&&i===run?"selected":"")+'" data-case="'+i+'"><small>'+pair(i+1)+'</small><span><strong>'+replayNames[i]+'</strong><br><span class="sub">'+esc(job.module)+'.py</span></span>'+ico("right")+'</button>').join("")+
    '</div><div class="dialogfoot"><span class="dialogtext">Scripted model · No API fees</span><button class="dark-btn" id="begin">'+ico("play")+'Play run 01</button></div>');
  document.querySelectorAll("[data-case]").forEach(b => b.onclick=()=>{closeDialog();selectRun(Number(b.dataset.case));});
  $("begin").onclick=()=>{closeDialog();selectRun(0,0);play();};
  $("open-store").onclick=()=>{closeDialog();openStore();};
  if($("open-check"))$("open-check").onclick=()=>{closeDialog();openCheck();};
}
async function openCheck(){
  if(posting || selecting || !(standalone?samples?.check:status.task_example))return;
  const generationAtStart=generation;
  let record;
  try{
    record=standalone?samples.check:await request("/check-example.json");
    if(!record?.archived || record.running || !record.repository?.commit ||
       !Array.isArray(record.events) || !record.events.some(isTaskCheck))throw new Error();
  }catch{
    if(generationAtStart===generation)message("error","The in-task recording is unavailable. No task was submitted.");
    return;
  }
  if(posting || selecting || generationAtStart!==generation)return;
  if(!standalone)window.history.replaceState(null,"",location.pathname+"?record=check");
  showArchive(record);
}
async function openStore(){
  if(posting)return;
  if(!samples){
    try{samples=await request("/replay.json");}
    catch{message("error","The public recording is unavailable.");return;}
  }
  if(!samples.store || posting)return;
  showArchive(samples.store);
}
function showArchive(record){
  pause();generation++;clearTimeout(pollId);mode="live";latest=record;
  selectedView=null;
  $("workspace").classList.remove("running");
  connectionLost=false;filter="all";inspected=null;events=latest.events;pointer=events.length-1;
  toggleLaunch(false);message("error","");message("offline","");
  if(!standalone && status.job){
    $("offline").hidden=false;
    $("offline").innerHTML='Viewing a public recording. <button class="text-btn" id="returnlive">View local run '+ico("arrow")+'</button>';
    $("returnlive").onclick=()=>watch(status.job);
  }
  updateHeading();render();$("events").scrollTop=0;window.scrollTo({top:0});
}
const seriesRun=()=>!scriptedReplay() && latest?.series===true;
const analysisRun=()=>!scriptedReplay() && latest?.intent==="analyze";
const checkRecording=()=>!scriptedReplay() && latest?.archived && !!latest.repository && !seriesRun();
function partLabel(e) {
  return seriesRun() && e?.part ? "Task "+e.part+" · ":"";
}
function taskTitle() {
  const event=events[cursor()];
  if(checkRecording())return "Fix RRCache.popitem() on an empty cache";
  if(scriptedReplay())return "Fix an import error in "+data().module+".py";
  if(seriesRun() && event?.part)return partLabel(event)+(event.task_title || latest.task);
  if(latest?.example && !seriesRun())return "Fix a broken function call in renderer.py";
  return latest?.task || "Starting your task";
}
// The original request stays verbatim in Task details. Never pay for a summary.
function shortTitle(request){
  const first=request.trim().split(/\r?\n/,1)[0];
  const line=first.replace(/^#+\s+/,"").trim() || first;
  if(line.length<=48)return line;
  const symbol=line.match(/\b[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+\(\)/)?.[0];
  if(symbol && symbol.length<=48)return symbol;
  const clause=line.split(/(?:[.!?](?=\s)|[。！？]|[:：]\s)/,1)[0];
  if(clause.length>=8 && clause.length<=48)return clause;
  const fragment=Array.from(line).slice(0,42).join("");
  const end=fragment.lastIndexOf(" ");
  return (end>24?fragment.slice(0,end):fragment)+"…";
}
function updateTitle(){
  const title=taskTitle();
  const preset=Boolean(scriptedReplay() || latest?.archived || latest?.example || !latest?.task);
  $("taskname").translate=preset;
  $("taskname").textContent=preset?title:shortTitle(title);
}
function viewTask() {
  const current=events[cursor()];
  const cost=!playingReplay() && inspected===null?latest.result?.paid_cny ?? current?.paid_cny:current?.paid_cny;
  const duration=!playingReplay() && inspected===null?latest.elapsed_ms:current?.elapsed_ms;
  const task=scriptedReplay()?data().task:seriesRun()?
    events.find(e=>e.part===current?.part && e.task_text)?.task_text || latest.task : latest?.task;
  dialog(partLabel(current)+"Task details",'<p class="dialogtext original-task" translate="no">'+esc(task)+'</p>'+
    (scriptedReplay()?panel("Recorded test", samples.source)+panel("What to watch for",replayNames[run]+". The function was imported under a different name. The fix must also preserve the behavior for an empty input.")+
    (run===7?panel("Deliberate failure","The scripted model makes a wrong edit when given the hint. This tests whether the harness stops using it."): "") :
    (latest.repository?panel("Git repository",[latest.repository.name,latest.repository.branch].filter(Boolean).join(" · "))+
      panel("Base commit",latest.repository.commit)+panel("Workspace",analysisRun()?
        "Read-only inspection of selected excerpts. No edits, tests or learning updates.":
        "A separate copy of the committed files. No changes are pushed or applied."):
      panel("Repository",seriesRun()?"One example repository with shared history":latest.example?"Fresh example workspace · renderer.py":status.repo))+
    (duration!=null?panel("Time",time(duration)):"")+
    (cost!=null?panel("Estimated cost","¥"+Number(cost).toFixed(4)):"")+
    (current?.tokens!=null?panel("Tokens",Number(current.tokens).toLocaleString("en-US")):"")+
    panel("Spending limit","CNY "+latest.cap+(analysisRun()?" for one analysis.":seriesRun()?" for the entire series.":" for the primary run and any follow-up work."))));
}
function updateHeading() {
  const sample = scriptedReplay(), recording=mode==="recording";
  const source=sample?"Scripted model":seriesRun()?esc(latest.parts)+" tasks · Shared history":
    latest?.example?"Fresh example":latest?.repository?verbatim(latest.repository.name):
    latest?.upload?"Isolated file snapshot":status.repo?verbatim(status.repo):"Connecting to the monitor";
  const badge=sample?"Replay":recording?"Run replay":latest?.archived?"Recorded example":
    analysisRun()?"Read-only analysis":"";
  $("mode").innerHTML=(badge?'<span class="pill">'+ico("history")+badge+'</span>':ico("folder"))+source;
  updateTitle();
  $("runbuttons").innerHTML = sample ? '<div class="replaynav">'+control("before","left","Previous replay","")+
    '<span class="division"></span><button id="replaymenu" aria-label="Choose a replay">'+ico("list")+'Run '+pair(run+1)+' of '+pair(samples.jobs.length)+ico("down")+'</button><span class="division"></span>'+
    control("after","right","Next replay","")+'</div>':'<button id="liveview" class="text-btn">Task details'+ico("right")+'</button>';
  if (sample) {
    $("before").disabled = run===0; $("after").disabled = run===samples.jobs.length-1;
    $("before").onclick = ()=>selectRun(run-1); $("after").onclick = ()=>selectRun(run+1);
    $("replaymenu").onclick=browse;
  } else $("liveview").onclick=viewTask;
  $("runbuttons").classList.toggle("launch-actions",recording || (!standalone && !status.running));
  if(recording){
    $("runbuttons").insertAdjacentHTML("beforeend",'<button class="dark-btn" id="back-to-result">'+ico("arrow")+'Back to result</button>');
    $("back-to-result").onclick=returnToResult;
  } else if(!standalone && !status.running && !sample && !latest?.archived && latest?.repository && previousDraft===latest.job){
    $("runbuttons").insertAdjacentHTML("beforeend",'<button class="outline-btn" id="edit-input">'+ico("pencil")+'Edit task</button>');
    $("edit-input").onclick=()=>{previousDraft=null;compose();};
  } else if(!standalone && !status.running && (sample || latest?.example)){
    $("runbuttons").insertAdjacentHTML("beforeend",'<button class="dark-btn" id="example-open">'+ico("pulse")+(latest?.example&&!sample?"Run again":"Live example")+'</button>');
    $("example-open").onclick=()=>prepareExample(seriesRun());
  }
  $("foottext").textContent = sample ? "Recorded in Docker with scripted model replies. Playback is slowed for reading. No API fees." :
    checkRecording() ? "Recorded example. Usage and cost are from the original run. Playback makes no model calls." :
    recording ? "Recorded events from this run. Playback is slowed for reading. Replaying makes no model calls." :
    analysisRun() ? "The model saw selected excerpts only. Check the cited lines before relying on the answer." :
    "Local session. Costs are estimated from receipts. Review the patch before applying it.";
  $("newtask").innerHTML = status.running ? ico("pulse")+"Live run" : ico("plus")+"New task";
  $("viewtask").hidden=!sample;
  $("foottext").hidden=!sample && !recording && !latest?.archived;
}
function chooseFocus(i) {
  if (i===0 || i===6) return events.findIndex(e=>e.kind==="edited" && !isShadow(e));
  if (i===4) return events.findIndex(e=>e.kind==="comparison");
  return events.length-2;
}
function selectRun(i,at) {
  if (!samples?.jobs[i]) return;
  toggleLaunch(false);
  pause();generation++;clearTimeout(pollId);mode="replay";run=i;inspected=null;
  events=data().events;pointer=Math.max(0,at??chooseFocus(i));filter="all";
  message("error","");
  $("result").hidden=true;
  $("offline").hidden=!status.job;
  if(status.job) {
    $("offline").innerHTML='Your local run is separate from this replay. <button id="returnlive" class="text-btn">View local run '+ico("arrow")+'</button>';
    $("returnlive").onclick=()=>watch(status.job);
  }
  updateHeading();makePlayer();render();$("events").scrollTop=0;
}
// Keep the completed record intact. Playback changes only the local cursor.
function replayRun() {
  if(mode!=="live" || latest?.running || !events.length || connectionLost)return;
  pause();clearTimeout(pollId);generation++;
  mode="recording";pointer=0;inspected=null;filter="all";speed=1;
  $("result").hidden=true;
  message("error","");
  updateHeading();makePlayer();play();$("events").scrollTop=0;
  $("play").focus({preventScroll:true});
}
function returnToResult() {
  if(mode!=="recording")return;
  pause();mode="live";pointer=events.length-1;inspected=null;filter="all";
  selectedView=null;
  message("error",latest.error);
  updateHeading();render();$("events").scrollTop=0;
  $("replay-run")?.focus({preventScroll:true});
}
function makePlayer() {
  selectedView=null;
  $("transport").hidden=false;
  $("run-action").replaceChildren();
  $("usage").replaceChildren();
  $("verification-extra").replaceChildren();
  $("result").replaceChildren();
  $("transport").innerHTML = '<div class="inline">'+control("start","redo","Restart replay")+control("previous","prev","Previous step")+
    control("play","play","Play replay","round-btn")+control("next","next","Next step")+'</div>'+
    '<div class="time" id="counter"></div><div class="scrubber'+(events.length>60?' dense':'')+'">'+events.map(e =>
      '<span class="tick '+e.actor+(major(e)?' major':'')+'"></span>').join("")+
    '<input type="range" min="1" max="'+events.length+'" step="1" aria-label="Replay position" id="position"></div>'+
    '<select class="speed" id="speed" aria-label="Playback speed"><option value=".5">0.5×</option><option value="1">1×</option><option value="2">2×</option><option value="4">4×</option></select>'+
    '<button id="jump" class="jump">Next decision '+ico("arrow")+'</button>';
  $("start").onclick=()=>seek(0);
  $("previous").onclick=()=>seek(cursor()-1); $("next").onclick=()=>seek(cursor()+1);
  $("position").oninput=e=>seek(Number(e.target.value)-1);
  $("speed").value=speed===.5?".5":String(speed);
  $("speed").onchange=e=>{speed=Number(e.target.value);if(playing)queue();};
  $("play").onclick=()=>playing?pause():play();
  $("jump").onclick=()=>{
    const n=events.findIndex((e,i)=>i>cursor() && major(e));
    if(n!==-1) seek(n);
    else if(scriptedReplay() && run<samples.jobs.length-1) selectRun(run+1);
    else seek(events.length-1);
  };
}
function showPlayer() {
  const step=cursor();
  $("counter").innerHTML='<span class="steplabel">Step </span>'+pair(step+1)+' / '+pair(events.length);
  $("position").value=step+1;
  $("position").setAttribute("aria-valuetext","Step "+(step+1)+", "+events[step].title);
  $("previous").disabled=step<=0; $("next").disabled=step>=events.length-1;
  document.querySelectorAll(".tick").forEach((b,i)=>{b.classList.toggle("done",i<=step); b.classList.toggle("on",i===step);});
  const hasMajor=events.some((e,i)=>i>step && major(e));
  const hasNext=scriptedReplay() && run<samples.jobs.length-1;
  $("jump").innerHTML=(hasMajor?"Next decision":hasNext?"Next replay":"End of run")+" "+ico("arrow");
  $("jump").disabled=!hasMajor && !hasNext && step===events.length-1;
  playIcon();
}
function playIcon() {
  if (!$("play")) return;
  const text=playing?"Pause replay":cursor()===events.length-1?"Play again":"Play replay";
  $("play").innerHTML=ico(playing?"pause":"play"); $("play").title=text; $("play").setAttribute("aria-label",text);
  $("workspace").classList.toggle("running",playing);
}
function seek(i) {
  pause(); pointer=Math.min(Math.max(0,i),events.length-1);inspected=null;render();$("events").scrollTop=0;
}
function pause() { playing=false;clearTimeout(timer);playIcon(); }
function queue() {
  clearTimeout(timer);
  if(!playing || !playingReplay())return;
  if(pointer>=events.length-1){ pause();return; }
  const e=events[pointer];
  const duration=major(e)||["edited","tests_failed","tests_passed"].includes(e.kind)?3600:1400;
  timer=setTimeout(()=>{pointer++;render();queue();},duration/speed);
}
function play() {
  pointer=cursor()===events.length-1?0:cursor();
  inspected=null;playing=true;render();queue();
}
function lastHarness(list) {
  const current=last(list,e=>e.actor==="harness" && e.kind!=="finished" && !isShadow(e));
  if(current?.kind==="monitoring") {
    return last(list,e=>e.kind==="policy" && ["compare","intervene"].includes(e.impact)) || current;
  }
  if(["observe","wait","deferred","reuse","no_eligible_action"].includes(current?.kind)) {
    return last(list,e=>hasLearning(e) && !isShadow(e)) || current;
  }
  return current;
}
// Count primary events for the selected task only. A check, its delivery and
// an approved policy change are distinct. A proposal alone changes no policy.
function drawRoleSteps(visible){
  const part=visible.at(-1)?.part;
  const main=visible.map((e,i)=>({e,i})).filter(({e})=>!isShadow(e) && e.part===part);
  function row(id,items){
    const bar=$(id);
    bar.hidden=analysisRun();
    if(bar.hidden){bar.replaceChildren();return;}
    bar.innerHTML=items.map(([key,label,accept])=>{
      const matches=main.filter(({e})=>accept(e)), step=matches.at(-1)?.i;
      const state=step===undefined?' disabled':' data-jump="'+step+'" title="Step '+(step+1)+' · '+esc(visible[step].title)+'"';
      return '<button type="button" data-count="'+key+'"'+state+(step===cursor()?' aria-current="step"':'')+'>'+
        '<span>'+label+'</span><b>'+matches.length+'</b></button>';
    }).join("");
  }
  row("loop-summary",[
    ["model","Model steps",e=>e.actor==="agent" && e.kind==="model"],
    ["tools","Tool calls",e=>e.actor==="agent" && ["read","edit","test","command"].includes(e.kind)],
    ["submit","Submissions",e=>e.kind==="submitted"]
  ]);
  row("harness-summary",[
    ["checks","Rechecks",e=>isTaskCheck(e) && ["skill_passed","skill_failed","skill_unavailable"].includes(e.kind) && e.title!=="Latest edit not checked"],
    ["sent","Feedback sent",e=>isCheckDelivery(e) || e.kind==="recall"],
    ["updates","Policy changes",e=>hasWeightDelta(e) || ["promote","confirmed","rollback","suspended"].includes(e.kind)]
  ]);
}
document.querySelector(".overview").addEventListener("click",event=>{
  const jump=event.target.closest("[data-jump]");
  if(!jump)return;
  filter="all";
  inspectStep(Number(jump.dataset.jump));
  revealActivity();
  $("insight").scrollIntoView({block:"nearest"});
});
for(const actor of ["agent","harness"]){
  const card=$(actor+"card");
  card.querySelector(".role").onclick=()=>{
    const role=originalLabel($(actor+"-role").firstChild);
    const engine=analysisRun()?"":card.querySelector("small").textContent;
    dialog(role,'<p class="dialogtext">'+esc(originalLabel($(actor+"detail").firstChild))+'</p>'+
      panel(engine || role,originalLabel($(actor+"status").firstChild)));
  };
}
function drawLanes(list) {
  $("agent-role").textContent=analysisRun()?"Repository analysis":"Agent Loop";
  $("agent-engine").hidden=analysisRun();
  $("harness-role").textContent=analysisRun()?"Source selection":"Adaptive Harness";
  const now = list.at(-1), a = last(list,e=>e.actor==="agent" && !isShadow(e));
  const shadow=isShadow(now), primaryDone=["submitted","unfinished"].includes(a?.kind);
  const h=lastHarness(list), assisted=h?.impact==="intervene", noWork=!now;
  const finished=now?.phase==="finish" || (!playingReplay() && inspected===null && latest && !latest.running);
  let agentState=primaryDone?(a.kind==="submitted"?"Submitted":"Stopped"):finished?"Stopped":a?"Working":"Waiting";
  let agentTitle=a?.title || "Waiting to start", agentBody=a?.detail || "The model chooses an action. Mini runs it in an isolated copy and returns the result.";
  if(a?.file && ["edit","edited","test","read"].includes(a.kind)) {
    agentTitle=({edit:"Editing ",edited:"Edited ",test:"Testing with ",read:"Reading "})[a.kind]+a.file;
    if(a.kind==="edit" && scriptedReplay()) agentBody="Updating the function call to use the name from the import.";
    if(a.kind==="edit" && scriptedReplay() && run===7)agentBody="Trying a change to the function call in the working copy.";
  }
  let hTitle=h?.title || "Waiting for activity", hBody=h?.detail || "Watching for reusable checks, feedback opportunities and evidence for future tasks.";
  let hState="Watching";
  if(shadow) {
    hState="Comparing"; hTitle="Testing a separate attempt";
    hBody="Comparison only · "+now.title+". The main patch stays untouched.";
  } else if(h) {
    if(isTaskCheck(h)) hState=skillStages[h.kind];
    else if(h.impact==="withdraw") hState="Withdrawn";
    else if(["promote","confirmed"].includes(h.kind)) hState="Approved";
    else if(h.kind==="authoring") hState="Drafting";
    else if(h.impact==="learn") hState=h.kind==="navigation"?"Recorded":"Proposed";
    else if(h.impact==="compare") hState="Comparing";
    else if(assisted) hState=h.kind==="recall"?"Help sent":"Stepped in";
    else if(h.kind==="recall_pending") hState="Considering";
    else if(h.phase==="verify") hState="Checking";
    else if(h.phase==="learn") hState=h.kind==="reuse"?"Reused":list.some(isTaskCheck)?"No policy update":"No update";
    else if(h.phase==="finish") hState="Stopped";
    if(h.kind==="recall"){
      hTitle=h.title.replace(" delivered"," sent");
      if(scriptedReplay()){hTitle="Shared a saved hint";hBody="The agent received a reminder to check whether the function has another name.";}
    }
    if(h.kind==="monitoring" && h.title==="Watching the run") {
      hTitle="Observing only";hBody="The agent is working on its own. No extra guidance has been sent.";
    }
    if(h.kind==="rollback" && scriptedReplay())hBody="The fix failed with the hint and passed without it. Later runs will skip this hint.";
    if(h.kind==="promote" && scriptedReplay())hBody="The hint passed two comparisons and is now available on similar tasks.";
  }
  if(!playingReplay() && (latest?.example || latest?.upload) && !seriesRun() && inspected===null && !latest.running) {
    const verified=latest.result?.accepted_by_independent_tests;
    const decision=last(list,e=>e.phase==="learn" && !isShadow(e));
    if(verified!=null) {
      agentState=verified?"Passed":"Needs review";
      agentTitle=verified?"Patch verified":"Patch not verified";
      agentBody=latest.result.verification;
    } else if(latest.upload && latest.result?.verification){
      agentState="Review";agentTitle="Patch ready for review";agentBody=latest.result.verification;
    }
    hState=latest.error?"Stopped":decision?.impact==="learn"?"Recorded":"Complete";
    hTitle=decision?.title || (latest.error?"Run stopped":"Run complete");
    hBody=decision?.detail || "No new learning decision was recorded.";
  }
  if(seriesRun() && now?.kind==="finished"){
    agentTitle=now.title;agentBody=now.detail;agentState="Checked";
    const r=now.ranking;
    if(r){
      const changed=r.delivered && r.selected!==r.base;
      hState=changed?"Applied":"Recorded";
      hTitle=changed?"The model saw "+r.selected+" first":rankingChanged(r)?"File ranking updated":"File order unchanged";
      hBody=changed?"Without prior repairs, the first excerpt would have come from "+r.base+". The first model request confirms the switch.":
        rankingChanged(r)?"Verified fixes changed the ranking weights. The next task can use them.":
        "No change to file ranking on this task. The execution policy was "+r.version+".";
    }
  }
  if(analysisRun()){
    const done=now?.kind==="finished", failed=now?.kind==="interrupted" || (finished && latest.error);
    agentState=done?"Complete":failed?"Stopped":a?"Reading":"Waiting";
    if(done || failed || !a){
      agentTitle=done?"Answer ready":failed?"Analysis stopped":"Preparing the question";
      agentBody=done?"Review the answer and its sources below.":failed?"No answer was returned.":"The model will receive selected excerpts from this commit.";
    }
    hState="Read only";hTitle=done?"No post-run review":failed?"Analysis stopped":"Selecting source excerpts";
    hBody="Analyze only answers a question. It skips the coding loop, tests and learning.";
  }
  if(!playingReplay() && !latest.running && inspected===null && latest.repository && !analysisRun() && !seriesRun()){
    const patch=latest.result?.patch;
    if(a?.kind==="submitted" && patch){
      const files=patch.match(/^diff --git /gm)?.length;
      if(files)agentTitle=files===1?"Changed one file":"Changed "+files+" files";
    }
    if(hState==="No policy update")hTitle=list.some(isCheckDelivery)?"Feedback for this task only":"No change to future tasks";
  }
  const activeH=now?.actor==="harness" || shadow;
  $("agenttitle").textContent=agentTitle; $("agentdetail").textContent=agentBody; $("agentstatus").textContent=agentState;
  $("harnesstitle").textContent=hTitle; $("harnessdetail").textContent=hBody; $("harnessstatus").textContent=noWork?"Waiting":hState;
  $("agentcard").classList.toggle("active",!finished && !activeH && !noWork);
  $("harnesscard").classList.toggle("active",!finished && activeH);
  $("harnesscard").classList.toggle("warn",h?.impact==="withdraw" || checkWarning(h));
  $("announce").textContent=now ? (now.actor==="agent"?"Agent. ":"Harness. ")+now.title : "Waiting for events";
}
// Both logs grow at the top. Keep the same text in view while reading older
// entries, and follow new entries again when the reader returns to the top.
function preserveReadingPosition(log) {
  const distance=log.scrollTop>0 ? log.scrollHeight-log.scrollTop : 0;
  return ()=>{log.scrollTop=distance ? log.scrollHeight-distance : 0;};
}
function revealActivity() {
  const feed=$("events"), row=feed.querySelector(".focus");
  if(row)feed.scrollTop+=row.getBoundingClientRect().top-feed.getBoundingClientRect().top-8;
}
function eventRole(e){
  if(isShadow(e))return "Comparison";
  if(e.actor==="agent"){
    if(e.kind==="model")return "Model";
    if(["submitted","unfinished"].includes(e.kind))return "Agent Loop";
    return analysisRun()?"Source":"Tools";
  }
  if(isCheckDelivery(e) || ["recall","recall_pending","recall_skipped","guidance"].includes(e.kind))return "Guidance";
  if(isTaskCheck(e))return "Task check";
  if(["context","dedup"].includes(e.kind))return "Context";
  if(hasLearning(e))return "Learning";
  if(e.phase==="verify")return "Verification";
  if(e.phase==="learn")return "Decision";
  return "Harness";
}
function renderFeed(list) {
  document.querySelectorAll("[data-filter]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.filter===filter)));
  const visible=list.map((e,i)=>({e,i})).filter(({e})=>filter==="all"||e.actor===filter).reverse();
  $("activitycount").textContent=visible.length;
  const active=cursor();
  const restore=preserveReadingPosition($("events"));
  $("events").innerHTML=visible.map(({e,i})=>{
    const agent=e.actor==="agent";
    const color=checkWarning(e) || ["tests_failed","command_failed","rollback","suspended"].includes(e.kind)?"bad":
      ["tests_passed","confirmed","promote","skill_passed"].includes(e.kind)?"good":"";
    const flag=isTaskCheck(e)?"This task":e.kind==="recall"?"Prior task":e.impact==="intervene"?"Help":"";
    return '<button class="event '+(agent?"blue":"green")+(i===active?" focus":"")+(major(e)?" major":"")+'" data-step="'+i+'" aria-pressed="'+(active===i)+'">'+
      '<span class="clock"><b>'+pair(i+1)+'</b>'+seconds(e.elapsed_ms)+'</span><span class="rail"><span class="dot"></span></span><span class="name">'+esc(partLabel(e))+eventRole(e)+'</span>'+
      '<span class="label '+color+'">'+esc(analysisRun() && e.kind==="read" && e.file?"Read "+e.file:e.title)+(flag?'<span class="flag">'+flag+'</span>':'')+'</span>'+ico("right")+'</button>';
  }).join("")||'<p class="empty">No '+(filter==="all"?"":filter+" ")+'events yet. New activity will appear here.</p>';
  restore();
}
// Project only the events visible at the inspected step. A comparison has its
// own workspace, even when it reads, edits or submits a file with the same name.
const modules = {
  model:"model", read:"read", read_done:"read", edit:"edit", edited:"edit",
  test:"test", tests_passed:"test", tests_failed:"test", command:"shell",
  command_done:"shell", command_failed:"shell", submitted:"submit", unfinished:"submit",
  policy:"policy", recall:"guide", recall_pending:"guide", recall_skipped:"guide",
  guidance:"guide", context:"context", dedup:"context", checking:"verify", review:"verify",
  comparison:"compare", finished:"result"
};
function moduleFor(e,index) {
  if(isShadow(e))return "compare";
  if(isCheckDelivery(e))return "guide";
  if(isTaskCheck(e))return "skill";
  if(e.phase==="finish")return "result";
  if(hasLearning(e))return "learn";
  if(e.phase==="learn")return "decide";
  if(e.kind==="monitoring")return index===0 || e.part!==events[index-1]?.part?"input":"watch";
  if(e.kind==="navigation")return "guide";
  return modules[e.kind] || (e.phase==="verify"?"verify":e.actor==="agent"?"shell":"policy");
}
const mapNodes=Array.from($("map-grid").querySelectorAll("[data-node]"));
const highlights=new WeakMap();
const moduleNames=Object.fromEntries(mapNodes.map(b=>[b.dataset.node,b.textContent]));
const mapLabels={
  guide:{recall_pending:"Hint found",recall_skipped:"Hint skipped",recall:"Hint sent",navigation:"File ranking",guidance:"Advice added"},
  decide:{authoring:"Drafting"},
  learn:{candidate:"Proposed",propose:"Proposed",navigation:"Clue saved",promote:"Approved",confirmed:"Approved",rollback:"Withdrawn",suspended:"Suspended"},
  submit:{unfinished:"No submission",submitted:"Submitted"},
  result:{interrupted:"Stopped"}
};
const mapGroups={watch:"policy",read:"tools",edit:"tools",test:"tools",shell:"tools",skill:"context",compare:"verify",learn:"decide"};
const analysisLabels={read:"Select source excerpts",model:"Ask DeepSeek",result:"Answer & sources"};
function drawMap(list) {
  const current=list.at(-1), positions=new Map();
  const replay=playingReplay(), frozen=inspected!==null, lost=!replay && connectionLost;
  const map=$("runmap"), active=current && moduleFor(current,list.length-1);
  map.classList.toggle("read-only",analysisRun());
  let previous, group;
  list.forEach((e,i)=>{
    if(e.part!==current.part)return;
    const id=moduleFor(e,i), next=mapGroups[id] || id;
    if(next!==group){previous=group;group=next;}
    positions.set(id,i);
  });
  const state=lost?"Disconnected":frozen?"Inspecting":replay?"Replay":latest?.running?"Live":latest?.error?"Stopped":"Recorded";
  map.dataset.mode=state;
  map.dataset.nodeId=active || "";
  map.dataset.scope=active==="compare"?"comparison":"main";
  $("map-status").textContent=state+(current?" · Step "+pair(list.length):"");
  const learned=list[positions.get("learn")];
  map.classList.toggle("has-change",!!learned && (learned.kind==="navigation"?
    hasWeightDelta(learned):["confirmed","promote","suspended","rollback"].includes(learned.kind)));
  for(const b of mapNodes){
    const id=b.dataset.node, index=positions.get(id), e=list[index];
    if(id==="compare")b.hidden=!!latest?.repository && !scriptedReplay() && !e;
    if(frozen || replay || lost || !e)highlights.get(b)?.cancel();
    const name=analysisRun() && analysisLabels[id] || moduleNames[id];
    const label=id==="learn" && hasWeightDelta(e)?"Updated":mapLabels[id]?.[e?.kind] || name;
    if(mapLabels[id] || analysisLabels[id])b.querySelector("span").textContent=label;
    b.disabled=!e;
    b.classList.toggle("visited",!!e);
    b.classList.toggle("caution",checkWarning(e) || e?.impact==="withdraw" || ["interrupted","tests_failed","command_failed","unfinished"].includes(e?.kind));
    if(id===active)b.setAttribute("aria-current","step");
    else b.removeAttribute("aria-current");
    if(e)b.dataset.index=index;
    else delete b.dataset.index;
    const hint=e?"Step "+pair(index+1)+" · "+e.title:"No event yet";
    b.title=hint;
    b.setAttribute("aria-label",name+" · "+hint);
  }
  // The model can submit directly. Hint delivery is logged only after its receipt.
  let route=previous+"-"+group;
  if(route==="tools-model" && !analysisRun())route="model-tools";
  if(route==="model-submit")route="tools-submit";
  if(route==="guide-model" && list[positions.get("guide")]?.impact!=="intervene")route=null;
  const feedback=active==="guide" && isCheckDelivery(current);
  if(active==="guide" && (current.kind==="recall" || feedback))route="guide-model";
  for(const line of $("map-grid").querySelectorAll("[data-link]")){
    line.classList.toggle("lit",line.dataset.link===route || (feedback && line.dataset.link==="context-guide"));
  }
  const actor=current?eventRole(current):"";
  const caption=$("map-caption");
  caption.className="map-caption "+(current?.actor==="agent" && active!=="compare"?"blue":"green");
  const detail=current?.file && ["edit","edited","read","read_done"].includes(current.kind)?" · "+current.file:"";
  const origin=feedback?"This task · ":"";
  caption.innerHTML=current?'<b>'+actor+'</b><span>'+esc(origin+current.title+detail)+'</span>':"Waiting for the first event…";
}
// Several tools can complete between paints. Briefly outline each module in
// that delivery without delaying the feed or advancing a presentation clock.
function highlightDelivery(batch,offset){
  if(inspected!==null || !Element.prototype.animate || matchMedia("(prefers-reduced-motion: reduce)").matches)return;
  const touched=new Set();
  batch.forEach((e,i)=>{if(e.part===events.at(-1)?.part)touched.add(moduleFor(e,offset+i));});
  for(const b of mapNodes){
    if(!touched.has(b.dataset.node))continue;
    highlights.get(b)?.cancel();
    highlights.set(b,b.animate([{outline:"2px solid var(--accent)",outlineOffset:"1px"},
      {outline:"2px solid transparent",outlineOffset:"4px"}],{duration:1150,easing:"ease-out"}));
  }
}
$("map-grid").onclick=event=>{
  const b=event.target.closest("button[data-index]");
  if(!b)return;
  filter="all";
  inspectStep(Number(b.dataset.index));
  revealActivity();
};

// Only opt-in local runs and the public examples show detailed excerpts.
function patchView(patch) {
  if(patch.split(/^\+\+\+ /m).length>2 || patch.includes("[Excerpt shortened]"))return '<pre class="terminal">'+esc(patch)+'</pre>';
  const lines=patch.trimEnd().split("\n");
  const file=lines.find(line=>line.startsWith("+++ "))?.slice(4).replace(/^b\//,"");
  let oldLine, newLine;
  const rows=[];
  for(const line of lines) {
    const hunk=/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
    if(hunk){ oldLine=Number(hunk[1]);newLine=Number(hunk[2]);continue; }
    if(newLine===undefined || ![" ","+","-"].includes(line[0]))continue;
    const mark=line[0], no=mark==="-"?oldLine:newLine;
    rows.push({mark,no,text:line.slice(1)});
    if(mark!=="+")oldLine++;
    if(mark!=="-")newLine++;
  }
  const added=rows.filter(row=>row.mark==="+"), removed=rows.filter(row=>row.mark==="-");
  if(!file || !rows.length)return '<pre class="terminal">'+esc(patch)+'</pre>';
  // Highlight the changed expression as well as the full added and deleted lines.
  function source(row) {
    if(row.mark===" " || added.length!==1 || removed.length!==1)return esc(row.text);
    const other=(row.mark==="+"?removed[0]:added[0]).text, text=row.text;
    let start=0, end=text.length;
    while(start<text.length && text[start]===other[start])start++;
    while(start && /\w/.test(text[start-1]))start--;
    while(end>start && text[end-1]===other[other.length-text.length+end-1])end--;
    while(end<text.length && /\w/.test(text[end]))end++;
    return esc(text.slice(0,start))+'<mark>'+esc(text.slice(start,end))+'</mark>'+esc(text.slice(end));
  }
  return '<div class="patch"><div class="filebar">'+ico("file")+'<b>'+esc(file)+'</b><span class="spacer"></span>'+
    '<span class="added">+'+added.length+'<span class="count-word"> added</span></span>'+
    '<span class="deleted">−'+removed.length+'<span class="count-word"> removed</span></span></div>'+
    rows.map(row=>'<div class="code-line '+(row.mark==="+"?"add":row.mark==="-"?"remove":"")+'">'+
      '<span class="line-no">'+row.no+'</span><span class="sign">'+row.mark+'</span><code>'+source(row)+'</code></div>').join("")+'</div>';
}
function terminalView(out,check=false) {
  const done=Number.isInteger(out.exit);
  const body=out.console?'<code class="terminal-result">'+esc(out.console.trim())+'</code>':"";
  const status=done?'<span class="exit '+(out.exit===0?"ok":"error")+'">Exit '+out.exit+'</span>':check?"":'<span class="exit">In progress</span>';
  const label=check?"Check program":body?"Terminal · excerpt":"Terminal";
  return '<div class="terminal"><div class="terminal-head">'+ico("terminal")+label+status+'</div>'+
    '<code class="command">'+(check?"":'<span aria-hidden="true">$ </span>')+esc(out.command)+'</code>'+body+'</div>';
}
function factsView(rows) {
  if(!rows?.length)return "";
  return '<dl class="facts">'+rows.map(([label,value])=>{
    const state=value==="Failed"?"bad":["Passed","Confirmed"].includes(value)?"good":"";
    return '<div><dt>'+esc(label)+'</dt><dd class="'+state+'">'+esc(value)+'</dd></div>';
  }).join("")+'</dl>';
}
function evidence(e,out) {
  let body="";
  if(out.patch)body+=patchView(out.patch);
  else if(out.command)body+=terminalView(out,isTaskCheck(e));
  else if(out.console)body+='<pre class="terminal">'+esc(out.console)+'</pre>';
  if(isCheckDelivery(e)){
    const source=e.kind==="skill_guard_sent"?"API compatibility warning":"Task check";
    body+=panel("Guidance · "+source+" · This task",out.hint?.trim() || "Delivery confirmed. Message text was not included in this run's output.","memory");
  }else if(out.hint)body+=panel(isTaskCheck(e)?"Check feedback":e.kind==="recall_pending"?"Possible hint · delivery pending":e.kind==="guidance"?"Guidance prepared":"Message sent to the agent",out.hint.trim(),"memory");
  if(out.memory)body+=panel(e.kind==="candidate"?"Proposed memory":e.kind==="rollback"?"Withdrawn memory":e.kind==="recall_pending"?"Possible hint · delivery pending":"Memory",out.memory,"memory");
  if(out.steps?.length)body+='<ol class="procedure">'+out.steps.map(step=>'<li>'+esc(step)+'</li>').join("")+'</ol>';
  if(out.tool)body+='<details class="tool"><summary>Proposed tool · Python</summary><pre class="terminal">'+esc(out.tool)+'</pre></details>';
  if(out.rule)body+='<pre class="terminal rule">'+esc(out.rule.trim())+'</pre>';
  const facts=out.facts?.map(pair=>{
    if(!scriptedReplay() && latest?.example && pair[0]==="Verification" && pair[1]==="No stable failure"){
      return ["File ranking","The original failure did not qualify for a ranking update."];
    }
    if(seriesRun() && pair[0]==="Test peer weight")return ["Test filename match",pair[1]];
    if(seriesRun() && pair[0]==="Harness decision")return ["Main policy decision",pair[1]];
    return pair;
  });
  const note=seriesRun() && e.kind==="navigation" && out.facts?.some(([k])=>k==="Test peer weight")?
    panel("How the file is chosen","A match means the test and source share a name, such as test_rewards.py and rewards.py. A higher weight moves matching files up the list."):"";
  return body+factsView(facts)+note;
}
function shortcuts(step) {
  let tested=false;
  const stops=[];
  events.forEach((e,i)=>{
    let name;
    if(e.kind==="comparison")name="Compare";
    else if(isShadow(e))return;
    else if(e.kind==="recall")name="Hint";
    else if(e.kind==="edited")name="Edit";
    else if(e.kind==="tests_failed" || e.kind==="tests_passed"){
      name=tested?"Retest":"Test";
      tested=true;
    } else if(e.phase==="learn")name="Decision";
    if(name)stops.push('<button type="button" data-output="'+i+'" aria-label="'+name+', step '+(i+1)+'"'+
      (i===step?' aria-current="step"':'')+'>'+name+'</button>');
  });
  return '<nav class="shortcuts" aria-label="Jump to output">'+stops.join("")+'</nav>';
}
function describe(e,out) {
  if(!scriptedReplay())return e.detail;
  if(e.kind==="model")return "Waiting for the model to choose an action. No new command has run yet.";
  if(e.kind==="test")return "The agent started this command. The test result comes next.";
  if(e.kind==="edit")return "The agent requested this edit. The next step shows what changed.";
  if(e.kind==="edited" && out.patch) {
    const call=/^\+\s+return (\w+)(\(x\))?/m.exec(out.patch);
    if(call && out.patch.includes(" as "+call[1]+"\n"))return "The function was imported as "+call[1]+". The edited line now calls it by that name.";
    if(call && call[1]==="x" && !call[2])return "The new line returns the input directly. It no longer calls the function that adds one.";
  }
  if(e.kind==="tests_failed" && out.console?.includes("NameError"))return "Python could not find the function under the name used in the code.";
  if(e.kind==="recall")return "The harness included this message in the model request.";
  if(e.kind==="rollback")return "The main edit failed with the hint. The comparison passed without it. Future runs will skip the hint. The main patch is unchanged.";
  if(e.kind==="no_eligible_action")return "Run 08 withdrew the hint. This task proceeded without it.";
  if(e.kind==="candidate" && out.rule)return "The proposed rule offers a hint only if there is time to use it and the expected savings exceed its cost. It still needs testing.";
  if(e.kind==="finished" && out.patch)return "This is the main patch for review. It has not been applied to the original checkout.";
  return e.detail;
}
const rankingChanged=r=>Object.keys({...r.before,...r.after}).some(k=>(r.before[k]||0)!==(r.after[k]||0));
const weightFacts=e=>(e?.output?.facts || []).filter(([name,value])=>name.endsWith(" weight") && value.includes("→"));
const hasWeightDelta=e=>e?.kind==="navigation" && e.impact==="learn" &&
  (weightFacts(e).length>0 || e.title==="Updated file ranking");
function rankingProof(e){
  const r=e.ranking;
  if(!r)return "";
  const edits=Object.keys({...r.before,...r.after}).filter(k=>r.before[k]!==r.after[k]);
  return '<div class="proof-head">File selection · Task '+e.part+'</div>'+factsView([
    ["Prior tasks",r.prior],["Without history",r.base],
    ["First excerpt",r.selected],["First request",r.delivered?"Excerpt confirmed":"Not confirmed"],
    ["Weight changes",edits.length?edits.map(k=>k.replaceAll("_"," ")+" "+(r.before[k]||0)+" → "+(r.after[k]||0)).join("\n"):"None"],
    ["Execution policy",r.version],["New proposal",r.proposal==="defer"?"Deferred":r.proposal || "None recorded"]
  ]);
}
function drawHistory(visible){
  const bar=$("policy-history");
  bar.hidden=!seriesRun();
  $("workspace").classList.toggle("series-run",seriesRun());
  if(!seriesRun())return;
  const part=visible.at(-1)?.part;
  const steps=Array.from({length:latest.parts},(_,i)=>{
    const rows=visible.filter(e=>e.part===i+1 && !isShadow(e));
    const change=rows.find(e=>e.kind==="navigation" && e.impact==="intervene");
    const saved=rows.find(e=>e.kind==="navigation" && e.impact==="learn");
    const end=rows.find(e=>e.kind==="finished");
    const milestone=change || saved || end || rows[0];
    const title=rows[0]?.task_title || ["Fix free delivery","Fix loyalty points","Fix cancellation refunds"][i];
    const facts=Object.fromEntries(change?.output?.facts || []);
    const weight=weightFacts(saved)[0];
    const summary=change && facts["Without history"]?facts["Without history"]+" → "+facts["Selected excerpt"].split(":")[0]:
      weight?weight.join(" ").replace("Test peer weight","Test filename match"):saved?"Clue saved · weights unchanged":end?"No ranking update":rows.length?"In progress":"Not started";
    const index=milestone?visible.indexOf(milestone):-1;
    return '<button type="button" '+(index<0?'disabled':'data-at="'+index+'"')+(part===i+1?' aria-current="step"':'')+'>'+
      '<span class="task-index">'+(i+1)+'</span><span><b>'+esc(title)+'</b><small>'+esc(summary)+'</small></span>'+
      (index>=0?'<span class="proof-step">#'+pair(index+1)+'</span>':"")+'</button>';
  });
  bar.innerHTML='<div class="policy-label">'+ico("branch")+'File ranking</div>'+steps.join("");
}
$("policy-history").onclick=event=>{
  const b=event.target.closest("button[data-at]");if(!b)return;
  const idx=Number(b.dataset.at);
  filter="all";
  if(playingReplay()){selectedView="map";seek(idx);}
  else inspectStep(idx);
  revealActivity();
};

function showOutput() {
  const step=cursor(), e=events[step];
  if(!playingReplay() && (latest?.example || latest?.show_output || latest?.upload) && inspected===null)return liveOutput();
  if(!e){
    $("insight").innerHTML='<div class="panelhead"><h2>Step output</h2></div><p class="empty">Waiting for the first event…</p>';
    return;
  }
  const agent=e.actor==="agent", shadow=isShadow(e);
  const out=scriptedReplay()?data().outputs?.[step+1] || {}:e.output || {};
  const color=agent?"blue":"green", actor=agent?"Agent":"Harness";
  const badge='<span class="tag '+color+'">'+ico(agent?"terminal":"stack")+esc(partLabel(e))+actor+(shadow?" · Comparison":"")+'</span>';
  const head='<div class="panelhead"><h2>Step output <span class="step-number">'+pair(step+1)+'</span></h2>'+badge+'</div>';
  const body=evidence(e,out)+rankingProof(e);
  const scope=shadow?'<div class="comparison">'+ico("compare")+'Separate attempt · main patch unchanged</div>':"";
  const facts=body || factsView([...(e.file?[["File",e.file]]:[]),["Time",seconds(e.elapsed_ms)]]);
  const recorded=mode==="recording"?'<span class="report">Recorded at '+seconds(e.elapsed_ms)+
    (e.tokens==null?"":" · "+Number(e.tokens).toLocaleString("en-US")+" tokens")+
    (e.paid_cny==null?"":" · ¥"+Number(e.paid_cny).toFixed(4))+'</span>':"";
  const backToSummary=!playingReplay() && !latest?.running && !!latest?.repository && !analysisRun();
  const footer=(scriptedReplay()?shortcuts(step):recorded)+(inspected!==null?
    '<button class="text-btn" id="follow">'+ico("pulse")+(playingReplay()?"Return to step "+pair(pointer+1):backToSummary?"Back to summary":"Follow latest step")+'</button>':
    playingReplay()?"":analysisRun()?'<span class="report">Read only · No learning update</span>':'<button class="text-btn" id="learnpath">'+ico("help")+'How decisions work</button>');
  $("insight").dataset.step=step+1;
  $("insight").dataset.kind=e.kind;
  $("insight").innerHTML=head+'<div class="insight-body">'+scope+'<h3>'+esc(e.title)+'</h3>'+
    '<p>'+esc(describe(e,out))+'</p>'+facts+'</div><div class="insight-bottom">'+footer+'</div>';
  if($("follow"))$("follow").onclick=()=>{
    inspected=null;filter="all";
    if(backToSummary)selectedView="overview";
    render();$("events").scrollTop=0;
    if(backToSummary)$("views").scrollIntoView({block:"nearest"});
  };
  if($("learnpath"))$("learnpath").onclick=showGuide;
}
$("insight").addEventListener("click",event=>{
  const target=event.target.closest("[data-output]");
  if(target && playingReplay()){
    filter="all";seek(Number(target.dataset.output));
    $("insight").querySelector('[aria-current="step"]')?.focus({preventScroll:true});
  }
  if(event.target.closest("summary"))pause();
});
function drawAnswer(){
  const result=latest?.result;
  const visible=analysisRun() && events[cursor()]?.kind==="finished" && result?.answer;
  $("analysis-answer").hidden=!visible;
  $("answer-body").textContent=visible?result.answer:"";
  const sources=$("answer-sources");
  sources.replaceChildren();
  if(!visible)return;
  const repo=latest.repository;
  $("open-code").hidden=playingReplay() || !canReopen(latest,status);
  sources.append("Sources at "+repo.commit.slice(0,10));
  for(const {path,start,end} of result.sources){
    const item=document.createElement(repo.url?"a":"code");
    item.textContent=path+":"+start+"–"+end;
    if(repo.url){
      item.href=repo.url+"/blob/"+repo.commit+"/"+path.split("/").map(encodeURIComponent).join("/")+"#L"+start+"-L"+end;
      item.target="_blank";item.rel="noopener noreferrer";
    }
    sources.append(item);
  }
}
// Only expose evidence up to the selected step, including on rewind. The map's
// Learn node represents persistent learning and stays independent of this panel.
function drawTaskCheck(visible){
  const panel=$("task-check"), node=$("within-task").querySelector("[data-node=skill]");
  const rows=visible.map((e,i)=>({e,i})).filter(({e})=>isTaskCheck(e));
  const available=checkRecording() || (status.task_checks && latest?.repository && !latest.archived);
  panel.hidden=node.hidden=scriptedReplay() || analysisRun() || !(available || rows.length);
  $("within-task").classList.toggle("has-check",!node.hidden);
  if(panel.hidden){$("task-check-steps").replaceChildren();return;}
  const latestCheck=rows.at(-1)?.e;
  const recent=latestCheck?.kind==="skill_delivered"?
    last(rows,({e})=>["skill_passed","skill_failed","skill_unavailable"].includes(e.kind))?.e || latestCheck:latestCheck;
  const done=visible.at(-1)?.phase==="finish" || (!latest.running && cursor()===events.length-1);
  const state=$("task-check-state");
  state.textContent=recent?skillStages[recent.kind]:done?"No check created":"Watching";
  state.classList.toggle("caution",checkWarning(recent));
  const detail=recent?.detail || (done?
    "The harness did not register a reusable check during this run.":
    "If the agent reproduces a failure, the harness can turn its code into a temporary check and rerun it after edits.");
  $("task-check-detail").textContent=detail;
  const bar=$("task-check-steps");
  bar.hidden=!rows.length;
  bar.innerHTML=rows.map(({e,i})=>
    '<button type="button" data-skill-step="'+i+'" data-skill-kind="'+e.kind+'"'+
    (i===cursor()?' aria-current="step"':'')+(checkWarning(e)?' class="caution"':'')+
    ' title="'+esc(e.title)+'" aria-label="Step '+(i+1)+' · '+esc(e.title)+'"><span>'+pair(i+1)+'</span>'+
    '<strong>'+skillStages[e.kind]+'</strong></button>').join("");
  $("task-check-detail").hidden=!!rows.length;
}
$("check-info").onclick=()=>dialog("In-task check",
  '<p class="dialogtext">'+esc(originalLabel($("task-check-detail").firstChild))+'</p>'+
  panel("This task only","Local reruns use no model calls. Feedback can add tokens."));
$("task-check-steps").onclick=event=>{
  const step=event.target.closest("[data-skill-step]");
  if(!step)return;
  const index=Number(step.dataset.skillStep);
  filter="harness";
  if(playingReplay()){selectedView="map";seek(index);}else inspectStep(index);
  revealActivity();
  $("insight").scrollIntoView({block:"nearest"});
};
// Reuse the recorded decisions. A requested call, a reply and approval are distinct.
function drawReview(){
  const area=$("review"), result=latest?.result;
  const checks=events.map((e,i)=>({e,i})).filter(({e})=>e.actor==="harness" &&
    ["verify","learn"].includes(e.phase) && (!isShadow(e) || e.kind==="comparison"));
  area.hidden=playingReplay() || !latest?.repository || analysisRun() || (!checks.length && !result);
  if(area.hidden){area.replaceChildren();return;}
  const open=area.querySelector("details")?.open;
  const verdict=last(checks,({e})=>e.phase==="learn" && e.kind!=="authoring")?.e;
  const outcome=latest.running?checks.at(-1)?.e:verdict || checks.at(-1)?.e;
  const signal={
    no_stable_failure:events.some(isTaskCheck)?
      "File ranking could not be verified independently. This does not affect the in-task check.":
      "No consistent failure was available to verify which files mattered.",
    reproduced_and_fixed:"The file-ranking check reproduced the failure and verified the fix.",
    still_failing:"The original failure persisted in the file-ranking check.",
    unstable:"File-ranking checks disagreed.",
    unavailable:"The file-ranking check was unavailable.",
    duplicate:"This task already contributed file-ranking evidence."
  }[result?.navigation_signal];
  const replies=checks.filter(({e})=>e.kind==="model_reply").length;
  const metrics=[];
  if(replies)metrics.push(replies===1?"1 recorded follow-up model reply":replies+" recorded follow-up model replies");
  else if(result?.followup_cny===0)metrics.push("No paid follow-up");
  if(result?.followup_cny>0)metrics.push("Follow-up cost ¥"+Number(result.followup_cny).toFixed(6));
  if(result?.history!=null && result?.next_history!=null)metrics.push("Tasks in history "+result.history+" → "+result.next_history);
  const description=outcome?outcome.detail:"No post-run decision was recorded.";
  const audit=checks.find(({e})=>e.kind==="trace_review")?.e;
  const rows=checks.map(({e,i})=>'<button type="button" data-review-step="'+i+'"><span>'+pair(i+1)+'</span>'+
    '<span><b>'+esc(e.title)+'</b><small>'+esc(e.detail)+'</small></span>'+ico("right")+'</button>').join("");
  area.innerHTML='<div class="review-head"><h2 id="review-title">'+ico("stack")+'Harness checks &amp; decisions</h2>'+
    '<span class="report">'+esc(metrics.join(" · "))+'</span></div>'+
    (audit && audit!==outcome?'<p><b>Local trace review</b> · '+esc(audit.detail)+'</p>':"")+
    '<p>'+(outcome?'<b>'+esc(outcome.title)+'</b> · ':"")+'<span>'+esc(description)+'</span>'+(signal?' <span>'+esc(signal)+'</span>':"")+'</p>'+
    (rows?'<details'+(open?" open":"")+'><summary>Inspect '+checks.length+' recorded '+(checks.length===1?"step":"steps")+'</summary>'+rows+'</details>':"");
}
$("review").onclick=event=>{
  const button=event.target.closest("[data-review-step]");
  if(!button)return;
  filter="harness";inspectStep(Number(button.dataset.reviewStep));revealActivity();
  $("insight").scrollIntoView({block:"nearest"});
};
// A view only changes which projection is visible. All projections share the
// same cursor. A fresh run follows the map and opens the result on completion.
let selectedView=null;
// Links point to primary events from this run. Never infer a delivery from a
// suggestion, or a saved rule from a successful task-local check.
function drawMilestones() {
  const bar=$("run-milestones");
  bar.hidden=true;
  if(scriptedReplay() || seriesRun() || analysisRun() || !latest?.repository)return;
  const end=playingReplay()?cursor():pointer;
  const marks=new Map();
  function mark(group,label,i,first=false){
    if(!first || !marks.has(group))marks.set(group,{label,i});
  }
  for(let i=0;i<=end;i++){
    const e=events[i];
    if(!e || isShadow(e))continue;
    if(e.kind==="navigation" && e.phase==="learn")mark("navigation","File selection recorded",i);
    else if(e.phase==="learn" && e.kind!=="authoring")mark("decision","Learning decision",i);
    else if(e.kind==="navigation" && e.phase==="prepare")mark("rank","Starting location",i);
    else if(e.kind==="skill_ready")mark("probe","Check registered",i);
    else if(e.kind==="tests_failed")mark("red","Test failure",i,true);
    else if(e.kind==="edited")mark("edit","First edit",i,true);
    else if(e.kind==="tests_passed")mark("green","Tests passed",i);
    else if(e.kind==="context")mark("context","Context shortened",i,true);
    else if(e.kind==="dedup")mark("dedup","Repeated text removed",i,true);
    else if(e.kind==="skill_passed" || e.kind==="skill_failed")mark("test",e.kind==="skill_passed"?"Recheck passed":"Recheck failed",i);
    else if(isCheckDelivery(e))mark("delivery","Feedback sent",i);
    else if(e.kind==="recall")mark("recall","Experience delivered",i);
    else if(e.kind==="guidance")mark("hint","Guidance prepared",i);
  }
  if(!marks.size){bar.replaceChildren();return;}
  bar.hidden=false;
  const items=[...marks.values()].sort((a,b)=>a.i-b.i);
  const key=items.map(({i})=>i).join(",")+"@"+generation;
  if(bar.dataset.key!==key || !bar.childElementCount){
    bar.dataset.key=key;
    bar.innerHTML='<strong>Key moments</strong>'+items.map(({label,i})=>{
      const e=events[i];
      const color=e.actor==="agent"?"blue":checkWarning(e)?"warning":"green";
      return '<button type="button" class="'+color+'" data-moment="'+i+'" title="'+esc(e.title)+'">'+
        '<b>'+pair(i+1)+'</b><span>'+esc(label)+'</span></button>';
    }).join("");
  }
  for(const button of bar.querySelectorAll("button")){
    if(Number(button.dataset.moment)===cursor())button.setAttribute("aria-current","step");
    else button.removeAttribute("aria-current");
  }
}
$("run-milestones").onclick=event=>{
  const button=event.target.closest("[data-moment]");
  if(!button)return;
  filter="all";selectedView="map";
  const index=Number(button.dataset.moment);
  if(playingReplay())seek(index);
  else inspectStep(index);
  $("insight").scrollIntoView({block:"nearest"});
};
function drawView(){
  const review=$("views").querySelector('[data-view="review"]');
  review.hidden=playingReplay() || ($("review").hidden && !$("verification-extra").hasChildNodes());
  if(review.hidden && selectedView==="review")selectedView=null;
  const view=selectedView || (playingReplay() || latest?.running || inspected!==null?"map":"overview");
  for(const b of $("views").querySelectorAll("button"))b.setAttribute("aria-pressed",String(b.dataset.view===view));
  $("step-total").textContent=pointer+1;
  $("summary-pane").hidden=view!=="overview";
  $("verification-pane").hidden=view!=="review";
  $("inspection").hidden=view!=="map" && view!=="steps";
  $("runmap").hidden=view!=="map";
  $("activity").hidden=view!=="steps";
  document.querySelector(".overview").hidden=analysisRun() && !$("analysis-answer").hidden;
}
$("views").onclick=event=>{
  const button=event.target.closest("[data-view]");
  if(!button)return;
  selectedView=button.dataset.view;
  if(!playingReplay() && ["overview","review"].includes(selectedView) && inspected!==null){
    inspected=null;filter="all";render();
  }else drawView();
  if(selectedView==="steps")revealActivity();
};
function render() {
  const visible=events.slice(0,cursor()+1);
  if(seriesRun())updateTitle();
  drawLanes(seriesRun()?visible.filter(e=>e.part===visible.at(-1)?.part):visible);
  drawRoleSteps(visible);
  drawTaskCheck(visible);
  drawMilestones();
  drawMap(visible);
  drawHistory(visible);
  drawAnswer();
  drawReview();
  renderFeed(events.slice(0,pointer+1));
  showOutput();
  if(playingReplay())showPlayer();else showLive();
  drawRecap();
  drawView();
}
$("filters").onclick=e=>{
  const b=e.target.closest("button"); if(!b)return;
  filter=b.dataset.filter;$("events").scrollTop=0;render();
};
function inspectStep(index){
  if(selectedView!=="steps")selectedView="map";
  pause();inspected=index;render();
  if(matchMedia("(max-width:800px)").matches)$("insight").scrollIntoView({block:"start"});
}
$("events").onclick=e=>{
  const b=e.target.closest("[data-step]");if(!b)return;
  inspectStep(Number(b.dataset.step));
  $("events").querySelector(".focus")?.focus({preventScroll:true});
};
$("history").onclick=browse;
$("guide").onclick=showGuide;
$("guide").setAttribute("aria-label","Guide");
$("viewtask").onclick=viewTask;
$("monitor").onclick=()=>{
  if(mode==="recording"){returnToResult();window.scrollTo({top:0});return;}
  if(!standalone && (playingReplay() || mode==="compose" || mode==="prepare")) { if(status.job)watch(status.job);else compose();return; }
  if(mode!=="prepare"){selectedView=null;inspected=null;render();$("events").scrollTop=0;}
  window.scrollTo({top:0});
};
document.addEventListener("keydown",e=>{
  if($("workspace").hidden||!playingReplay()||!events.length||$("modal").open||e.altKey||e.metaKey||e.ctrlKey||
    /SELECT|TEXTAREA|INPUT/.test(e.target.tagName))return;
  if(e.code==="Space" && !e.target.closest("button,summary")){e.preventDefault();playing?pause():play();}
  if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();seek(cursor()+(e.key==="ArrowLeft"?-1:1));}
});

async function request(path,options={}) {
  const response=await fetch(path,{cache:"no-store",...options});
  if(!response.headers.get("content-type")?.includes("application/json"))throw new Error("Unexpected server response.");
  const row=await response.json();
  if(!response.ok){const error=new Error(row.error || "The request failed.");error.status=response.status;throw error;}
  return row;
}
function toggleLaunch(visible,editing=false) {
  $("launch").hidden=!visible;
  $("compose").hidden=!editing;
  $("newtask").hidden=editing;
  $("workspace").classList.toggle("preparing",visible || editing);
}
let linkedExample=false;
function prepareExample(linked=false) {
  if(posting || standalone)return;
  if(status.running && status.job){watch(status.job);return;}
  pause();clearTimeout(pollId);generation++;mode="prepare";latest=null;inspected=null;
  $("workspace").classList.remove("running");
  message("error","");message("offline","");toggleLaunch(true);
  linkedExample=linked===true && !!status.series;
  $("example-choices").hidden=!status.series;
  $("one-case").setAttribute("aria-pressed",String(!linkedExample));
  $("store-case").setAttribute("aria-pressed",String(linkedExample));
  $("launch-title").textContent=linkedExample?"Can one repair guide the next?":"Fix a broken function call";
  $("launch").querySelector(".lead").textContent=linkedExample?
    "Watch three independent fixes in one store project. Each starts from the same code. Only the harness history carries over.":
    "Watch the agent investigate a bug and edit a fresh copy of the code. The harness checks its work as it runs.";
  $("launch-filename").textContent=linkedExample?"Store repairs":"renderer.py";
  $("source-label").textContent=linkedExample?"Shared history":"Original file";
  $("original").textContent=linkedExample?status.series.titles.map((name,i)=>pair(i+1)+"    "+name).join("\n\n"):status.example.source.trimEnd();
  $("request-heading").textContent=linkedExample?"What to watch":"The request";
  $("requesttext").textContent=linkedExample?
    "Compare the default first file with the excerpt sent to the model. Verified edits can change file ranking. A change is possible, never guaranteed.":status.example.task;
  $("launch-harness").textContent=linkedExample?
    "Starts empty, checks each patch and carries verified signals to the next task. Each repair is capped at ¥0.06.":
    "Starts with empty history. Reports any intervention or learning decision. Checks the submitted patch against the original tests.";
  $("sample-limit").textContent="¥"+(linkedExample?status.series.cap:status.example.cap).toFixed(2);
  $("sample-consent").checked=false;
  $("sample-consent").disabled=!status.has_key;
  $("sample-run").disabled=true;
  $("sample-run").innerHTML=ico("play")+(linkedExample?"Run three repairs":"Run live example");
  $("last-run").hidden=!status.job;
  $("last-run").onclick=()=>watch(status.job);
  $("newtask").innerHTML=ico("plus")+"New task";
  message("sample-error",status.has_key?"":"Start the server with DEEPSEEK_API_KEY set in your terminal. Keep the key out of this page.");
  window.scrollTo({top:0});
}
$("one-case").onclick=()=>prepareExample(false);
$("store-case").onclick=()=>prepareExample(true);
$("free-store").onclick=openStore;
$("free-check").onclick=openCheck;
$("sample-consent").onchange=()=>{
  $("sample-run").disabled=posting || !$("sample-consent").checked || !status.has_key;
};
$("start-example").onsubmit=async event=>{
  event.preventDefault();
  if(posting || mode!=="prepare" || !$("sample-consent").checked || !status.has_key)return;
  posting=true;$("sample-run").disabled=true;$("sample-consent").disabled=true;
  $("sample-run").textContent="Starting workspace…";message("sample-error","");
  try {
    const accepted=await request("/api/run",{
      method:"POST",headers:{"Content-Type":"application/json","X-Encore-UI":"1"},
      body:JSON.stringify({example:linkedExample?"series":"renderer",cap:linkedExample?status.series.cap:status.example.cap,live:true})
    });
    status.job=accepted.job;status.running=true;
    window.history.replaceState(null,"",location.pathname);
    watch(accepted.job,true);
  } catch(err) {
    if(err.status){
      message("sample-error",err.message);$("sample-consent").disabled=false;
      $("sample-run").disabled=false;$("sample-run").innerHTML=ico("play")+(linkedExample?"Run three repairs":"Run live example");
    } else {
      message("sample-error","The confirmation was lost. Refresh to check the run. Nothing will be submitted again.");
      $("sample-run").textContent="Check connection";
    }
  } finally { posting=false; }
};
// Preserve completed outputs while a new model call is in flight. No playback clock.
function liveOutput() {
  const now=events.at(-1), panel=$("insight");
  const running=latest.running && !connectionLost;
  let stream=$("output-stream");
  if(!stream || stream.dataset.generation!==String(generation)){
    panel.innerHTML='<div class="panelhead"><h2></h2><span class="report">Newest first</span></div>'+
      '<div class="output-stream" id="output-stream"></div>';
    stream=$("output-stream");
    stream.dataset.generation=generation;
  }
  // Keep existing DOM nodes, including expanded details, while polling.
  const restore=preserveReadingPosition(stream);
  const count=Number(stream.dataset.count || 0);
  stream.querySelector(".current-work")?.remove();
  if(events.length>count)stream.querySelector("[data-temporary]")?.remove();
  const waiting=now?.kind==="model" && running;
  const rows=[];
  for(let i=events.length-1;i>=count;i--){
    const e=events[i], out=e.output || {};
    if(e.kind==="model")continue;
    const isResult=out.command || out.patch || out.hint || out.facts?.length ||
      e.phase==="learn" || e.impact==="intervene" || e.phase==="finish";
    const temporary=!isTaskCheck(e) && (!isResult || (out.command && out.exit==null));
    if(temporary && i!==pointer)continue;
    const actor=e.actor==="agent"?"Agent":"Harness", color=e.actor==="agent"?"blue":"green";
    const state=checkWarning(e) || ["tests_failed","command_failed","rollback","interrupted"].includes(e.kind)?"unverified":
      ["tests_passed","skill_passed"].includes(e.kind)?"checked":"";
    const excerpt=evidence(e,out)+rankingProof(e);
    const label='<div class="stream-head"><span class="tag '+color+'">'+esc(partLabel(e))+actor+(isShadow(e)?" · Comparison":"")+'</span>'+
      '<strong class="'+state+'">'+esc(e.title)+'</strong><small>'+seconds(e.elapsed_ms)+'</small></div>';
    const commandAfterEdit=e.kind==="command_done" && events[i-1]?.kind==="edited" && events[i-1].part===e.part;
    const content=commandAfterEdit?'<details class="tool"><summary>View edit command and output</summary>'+excerpt+'</details>':excerpt;
    rows.push('<article class="output-entry" data-event="'+esc(e.kind)+'"'+(temporary?' data-temporary':'')+'>'+(commandAfterEdit?"":label)+
      (isTaskCheck(e) || !out.command || out.exit!=null&&!commandAfterEdit?'<div class="report">'+esc(e.detail)+'</div>':"")+content+'</article>');
  }
  let busy="";
  if(waiting || !now && running){
    const caption=waiting?"Waiting for DeepSeek · request "+events.filter(e=>e.kind==="model").length:"Creating the workspace…";
    busy='<div class="current-work"><span class="liveled"></span>'+esc(partLabel(now))+caption+'</div>';
  }
  const title=connectionLost?"Last output":running?"Live output":"Run output";
  panel.dataset.step=pointer+1;panel.dataset.kind=now?.kind || "starting";
  panel.querySelector(".panelhead h2").textContent=title;
  stream.insertAdjacentHTML("afterbegin",busy+rows.join(""));
  stream.dataset.count=events.length;
  restore();
}
function seriesSummary(result){
  const proofs=events.filter(e=>e.ranking).map(e=>e.ranking);
  const switched=proofs.filter(r=>r.delivered && r.base!==r.selected);
  const stable=proofs.length===latest.parts && new Set(proofs.map(r=>r.version)).size===1;
  const detail=switched.length?switched.length+" first-file change"+(switched.length===1?"":"s")+" confirmed in model requests. ":"No changed first file confirmed. ";
  return '<h2>'+esc(result.verification)+'</h2><p>'+esc(detail+(stable?"Execution settings stayed at "+proofs[0].version+". ":""))+
    "The default order is calculated on the same code. A second agent was not run to measure savings.</p>";
}
// The selection used past comparisons. Only the trial and next choice are new.
function navigationUtility(u) {
  const decisions={withhold:"Memory withheld", use:"Memory selected", suspend:"Memory suspended"};
  if(!u || !Object.hasOwn(decisions,u.decision))return "";
  const scope={file:"First file", line:"Line in the same file", none:"First excerpt"};
  const reasons={
    layout_changed:"The previous implementation moved or was replaced",
    forwarded:"Followed a local import to the moved implementation",
    collecting:"More paired checks needed", regression:"A previous fix failed only with memory",
    cost:"No reliable cost advantage", cache:"Savings depend on cache hits",
    verified_savings:"Lower cost in verified comparisons", unverified:"Unverified experience",
    no_check:"No independent check", duplicate:"Task already seen",
    unchanged:"Same starting excerpt", unavailable:"Evidence unavailable", other_trial:"Another intervention takes priority"
  };
  const trials={paired:"Paired check completed", inconclusive:"Paired check inconclusive",
    skipped:"Paired check skipped", none:"No paired check"};
  const line=parts=>parts.filter(Boolean).map(esc).join(" · ");
  const reason=u.reason==="cost" && u.break_even ? "Waiting for more matching tasks to recover learning costs" : reasons[u.reason];
  const summary=line([scope[u.change],decisions[u.decision],reason]);
  const prior=[], fees=[];
  if([u.pairs,u.both_passed,u.regressions].every(n=>Number.isSafeInteger(n) && n>=0)){
    prior.push("Prior comparisons "+u.pairs,"Both passed "+u.both_passed,"Failed only with memory "+u.regressions);
  }
  const money=units=>"¥"+(Math.abs(units)/1e8).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:8});
  if(u.both_passed>0 && Number.isSafeInteger(u.saving_units)){
    const cost=u.saving_units<0?"Memory cost more by ":"Memory cost less by ";
    fees.push("Earlier tasks where both passed",
      u.saving_units===0 ? "No difference in cost" : cost+money(u.saving_units));
  }
  if(Number.isSafeInteger(u.learning_units) && u.learning_units>=0)fees.push("Prior learning cost "+money(u.learning_units));
  if(Number.isSafeInteger(u.break_even) && u.break_even>0)fees.push("Estimated reuses to recover learning costs "+u.break_even);
  const update=[trials[u.trial]];
  if(Object.hasOwn(decisions,u.next_decision))update.push("Next matching task",decisions[u.next_decision]);
  return '<div class="receipt-line"><details class="tool" id="navigation-utility"><summary>'+summary+'</summary>'+
    [prior,fees,update].map(line).filter(Boolean).map(text=>'<p>'+text+'</p>').join("")+'</details></div>';
}
// Use only the completed job being displayed. Replays and archived comparisons
// have their own views and cannot supply missing measurements for a live run.
function drawRecap() {
  const area=$("live-recap");
  const result=latest?.result, info=result?.insights;
  area.hidden=true;
  area.replaceChildren();
  if(mode!=="live" || latest?.running || latest?.archived || !latest?.repository || analysisRun())return;
  if(!info && !latest.error && !result)return;
  const head='<div class="review-head"><h2 id="recap-title">'+ico("pulse")+'This run in brief</h2>';
  if(!info){
    area.innerHTML=head+'</div><p>No verified learning summary was saved for this run.</p>';
    area.hidden=false;
    return;
  }
  const {memory:m,context:c,usage}=info;
  const cell=(label,value,note)=>'<div><span>'+esc(label)+'</span><b>'+esc(value)+'</b>'+note+'</div>';
  const note=content=>'<p>'+esc(content)+'</p>';
  const num=n=>n.toLocaleString("en-US");
  const heading=m?.first_changed==null?"First excerpt unconfirmed":
    m.first_changed?(m.same_file?"Changed the starting excerpt":"Changed the starting file"):
    m.eligible_votes || m.global_rule?"Kept the original first choice":"No prior votes";
  let reason=m?.global_rule?note(m.first_changed==null?"Global guidance was selected. Delivery is unconfirmed.":
    "The model received the suggestion from global memory."):m?.eligible_votes?note(m.eligible_votes+" prior votes available"):
    m?.first_changed===false?note("The initial search used this task alone."):"";
  if(m?.first_changed){
    const row=events.find(e=>e.phase==="prepare" && e.kind==="navigation" && !isShadow(e));
    const facts=new Map(row?.output?.facts || []);
    const source=facts.get("Without history"), target=facts.get("Selected excerpt");
    if(latest.show_output && source && target){
      const from=m.same_file?source:source+":"+m.static_line;
      reason+='<code translate="no">'+esc(from)+' → '+esc(target)+'</code>';
    }
  }
  const reduction=c?100*(c.raw_bytes-c.sent_bytes)/c.raw_bytes:0;
  const size=!c?"No message measurements":c.raw_bytes===c.sent_bytes?"Message size unchanged":
    reduction>0?"Messages shortened by "+reduction.toFixed(1)+"%":"Messages grew by "+(-reduction).toFixed(1)+"%";
  const projection=c?note(c.calls+" main requests, "+c.folds+" shortened, "+c.cache_kept+" kept for cache reuse.")+
    '<code translate="no">'+num(c.raw_bytes)+' → '+num(c.sent_bytes)+' B</code>':"";
  const checks=events.filter(isTaskCheck);
  const checked=last(checks,e=>["skill_passed","skill_failed","skill_unavailable"].includes(e.kind));
  const delivery=last(checks,e=>e.kind==="skill_delivered");
  const after=checked && last(events,e=>!isShadow(e) && e.kind==="edited");
  const outdated=checked?.title==="Latest edit not checked" || (after && events.indexOf(after)>events.indexOf(checked));
  const checkTitle=!checked && checks.some(e=>e.kind==="skill_guard_sent")?"Compatibility warning sent":
    outdated?"Latest edit not checked":checked?.kind==="skill_passed"?"Recheck passed":
    checked?.kind==="skill_failed"?"Recheck failed":checked?"Check inconclusive":
    checks.some(e=>e.kind==="skill_ready")?"Check registered":"No check created";
  const delivered=checked && !outdated && delivery?.kind==="skill_delivered" &&
    events.indexOf(delivery)>events.indexOf(checked);
  const feedback=outdated?"The last change still needs checking.":delivered?"The agent received the result of the harness recheck.":
    checked && !outdated?"No receipt confirmed delivery of the latest recheck.":
    checks.at(-1)?.detail || "";
  const checkCard=checks.length?cell("In-task check",checkTitle,note(feedback)):"";
  const details=[];
  if(usage?.input){
    details.push("Input cache hit rate "+(100*usage.cached/usage.input).toFixed(1)+"%");
    details.push(num(usage.uncached)+" uncached input tokens");
  }
  if(c?.reference_calls)details.push(c.reference_calls+" requests referenced repeated lines");
  if(info.duplicate_reads)details.push(info.duplicate_reads+" repeated reads");
  const detailBar=details.length?'<div class="receipt-line">'+details.map(x=>'<span>'+esc(x)+'</span>').join("")+
    (c && reduction!==0?'<span>Message size measures bytes, not fees.</span>':"")+'</div>':"";
  const decision=last(events,e=>e.actor==="harness" && e.phase==="learn" && e.kind!=="authoring" && !isShadow(e));
  const registered=info.committed && result.navigation_feedback==="recorded";
  const changedPolicy=info.committed && info.policy && info.next_policy && info.policy!==info.next_policy;
  const learned=changedPolicy?"Policy changed for matching tasks":registered?"Navigation vote saved":result.decision==="duplicate"?"No duplicate vote":
    info.committed?decision?.title || "Run recorded":"No history update";
  const explanation=changedPolicy?decision?.detail || "Execution policy updated.":
    result.decision==="duplicate"?"This task was already recorded. No new policy was adopted.":
    result.accepted_by_independent_tests===false?"The patch failed verification. Nothing was learned.":
    info.committed && result.navigation_signal==="no_stable_failure"?"The repository tests did not establish a stable failure before the edit. No navigation vote was added.":
    info.committed && !registered && result.navigation_feedback==="unverified"?"The evidence did not qualify for a new navigation vote.":
    info.committed && !registered && result.navigation_feedback==="uninformative"?"The edit did not distinguish the candidate locations.":
    registered?"The verified edit can guide future source searches.":
    decision?.detail || "No new learning decision was recorded.";
  const memoryLink=result.memory_stream && typeof memoryView!=="undefined" ?
    '<button type="button" class="text-btn" id="recap-memory">'+ico("stack")+'View shared memory</button>':"";
  area.innerHTML=head+'<div class="review-head">'+memoryLink+
    '<button type="button" id="recap-more" class="text-btn">Inspect learning'+ico("right")+'</button></div></div>'+
    '<div class="recap-grid">'+cell("Cross-task memory",heading,reason)+
    cell("Context decisions",size,projection)+checkCard+cell("Learning outcome",learned,note(explanation))+'</div>'+
    navigationUtility(info.navigation_utility)+detailBar;
  area.hidden=false;
}
function showLive() {
  const lastEvent=events.at(-1);
  const cost=latest?.result?.paid_cny ?? lastEvent?.paid_cny;
  const label=connectionLost?"Reconnecting":latest?.running?"Live execution":latest?.error?"Stopped":"Run ended";
  const replayButton=!latest?.running && !connectionLost && events.length?
    '<button id="replay-run" class="dark-btn" type="button" title="Replay recorded events without making model calls">'+ico("play")+'Replay this run</button>':"";
  if(!$("transport").hidden){$("transport").hidden=true;$("transport").replaceChildren();}
  $("run-action").innerHTML=replayButton || '<div class="liveaction">'+(latest?.running&&!connectionLost?'<span class="liveled"></span>':ico("clock"))+label+'</div>';
  if($("replay-run"))$("replay-run").onclick=replayRun;
  $("usage").classList.toggle("live",!!latest.running);
  $("usage").innerHTML='<span title="Time">'+ico("clock")+time(latest?.elapsed_ms||0)+'</span>'+
    (cost==null?"":'<span title="Estimated cost">¥'+Number(cost).toFixed(4)+
    (latest.running && latest.cap!=null?' / ¥'+Number(latest.cap).toFixed(2):"")+'</span>');
  $("workspace").classList.toggle("running",!!latest?.running&&!connectionLost);
  const extra=$("verification-extra");
  extra.replaceChildren();
  if(!analysisRun() && !latest.running){
    const changes=events.filter(e=>!isShadow(e) && (e.impact==="intervene" || hasLearning(e)));
    if(changes.length){
      extra.innerHTML='<button type="button" class="text-btn" id="focuschanges">'+ico("stack")+'Latest harness action'+ico("right")+'</button>';
      $("focuschanges").onclick=()=>{
        filter="harness";inspectStep(events.indexOf(changes.at(-1)));revealActivity();
      };
    }
  }
  const result=latest?.result;
  $("result").hidden=!result || analysisRun();
  if(result && !analysisRun()) {
    const title=checkRecording()?(result.status==="Submitted"?"Recorded submission":"Recorded outcome"):
      result.output?(result.status==="Submitted"?"Patch available for review":"Unsubmitted draft"):"No patch exported";
    const accepted=result.accepted_by_independent_tests;
    const testLabel=accepted===true?"Original tests passed":accepted===false?"Verification did not pass":title;
    const runSummary=seriesRun()?seriesSummary(result):result.verification && latest.repository?.sample==="xmltodict"?
      '<h2 class="'+(accepted===true?"checked":"unverified")+'">'+esc(accepted===true?"Patch verified":accepted===false?"Verification did not pass":title)+'</h2>'+
      '<p>'+esc(result.verification)+'</p>':latest.example || latest.upload?
      '<h2 class="'+(accepted===true?"checked":"unverified")+'">'+esc(testLabel)+'</h2>'+
      '<p>'+esc(result.verification || "No independently verified submission.")+' '+
      esc(last(events,e=>e.phase==="learn")?.detail || "No new learning decision was recorded.")+'</p>':
      '<h2>'+title+'</h2><p>'+(checkRecording()?"Playback shows the original run. No new task was submitted or billed.":
        result.status==="Submitted" && accepted==null?"The agent submitted a patch in the isolated copy. Independent acceptance is still unconfirmed.":
        "No changes were applied to your checkout. Review and test any proposed change independently.")+'</p>';
    const files=(result.reports||[]).map((r,i)=>'<p>Task '+(i+1)+' · '+esc(r.verification || r.status)+'</p>'+
      (r.output?'<p>Patch <code>'+esc(r.output)+'</code></p>':"")+
      (r.audit?'<p>Decision log <code>'+esc(r.audit)+'</code></p>':"")).join("")+
      (result.output?'<p>Patch <code>'+esc(result.output)+'</code></p>':'')+
      (result.audit?'<p>Decision log <code>'+esc(result.audit)+'</code></p>':'');
    const patchStep=events.findLastIndex(e=>!isShadow(e) && e.phase==="finish" && e.output?.patch);
    const download=(latest.show_output || latest.upload) && result.patch;
    $("result").innerHTML='<div class="outcome">'+runSummary+'</div><div class="patch-actions">'+
      (patchStep<0?"":'<button type="button" class="outline-btn" id="view-patch">'+ico("code")+'View changes</button>')+
      (download?'<a class="download" id="download" download="result.diff">Download patch '+ico("down")+'</a>':"")+'</div>'+
      (result.reserved_cny?'<p>Unsettled reservation · CNY '+esc(result.reserved_cny)+'</p>':'');
    if(files)extra.insertAdjacentHTML("beforeend",'<details class="tool"><summary>Local patch and decision files</summary>'+files+'</details>');
    if($("view-patch"))$("view-patch").onclick=()=>{
      filter="all";selectedView="steps";inspectStep(patchStep);revealActivity();
    };
    if($("download")){
      if(patchURL)URL.revokeObjectURL(patchURL);
      patchURL=URL.createObjectURL(new Blob([result.patch],{type:"text/plain;charset=utf-8"}));
      $("download").href=patchURL;
    }
  }
}
let patchURL;
function watch(job,example=false,input=null) {
  pause();clearTimeout(pollId);mode="live";toggleLaunch(false);window.scrollTo({top:0});
  selectedView=null;
  if(!standalone)window.history.replaceState(null,"",location.pathname+location.hash);
  const id=++generation;filter="all";inspected=null;events=[];pointer=-1;connectionLost=false;
  latest={running:true,task:input?.task || "Loading local run",elapsed_ms:0,example,cap:example?status.example.cap:input?.cap,
    repository:input?status.repository:null,show_output:input?.show_output,intent:input?.intent || "code"};
  message("offline","");message("error","");updateHeading();render();
  async function poll() {
    try {
      const page=await request("/api/events?job="+encodeURIComponent(job)+"&after="+events.length+"&wait=1");
      if(generation!==id)return;
      const offset=events.length;
      const changed=page.next!==offset || page.running!==latest.running || page.task!==latest.task || connectionLost;
      if(latest.running && !page.running && page.repository && page.intent==="code" &&
         inspected===null && (!selectedView || selectedView==="map"))selectedView="overview";
      connectionLost=false;
      events.push(...page.events);pointer=events.length-1;latest=page;status.running=page.running;
      message("error",page.error);
      if(changed){updateHeading();render();}else showLive();
      window.dispatchEvent(new Event("encore-harness:job"));
      if(!$("workspace").hidden && page.events.length && (offset>0 || example || input))highlightDelivery(page.events,offset);
      if(page.running)pollId=setTimeout(poll,0);
    } catch(err) {
      if(generation!==id)return;
      if(err.status===404){
        status.running=false;status.job=null;latest.running=false;latest.error=true;connectionLost=false;
        message("error","The local monitor no longer has this run. Check your saved files before starting a new task.");updateHeading();render();return;
      }
      if(!connectionLost){connectionLost=true;render();}
      message("error","The event feed has paused. Reconnecting without starting another task.");
      pollId=setTimeout(poll,2000);
    }
  }
  poll();
}
let selecting=false, changing=false, awaitingConfirmation=false, previousDraft=null;
let selectedIntent="code";
// Presets fill the normal repository form. They never create a run or authorize it.
const exampleTasks={
  empty:[
    "Fix RRCache.popitem() on an empty cache",
    "With a custom choice function such as min, calling popitem() on an empty RRCache can raise ValueError. Raise KeyError without calling the selector. Preserve normal selection on a nonempty cache, including errors raised by the selector itself.",
    "Before editing, write and run a short, self-contained assertion using PYTHONPATH=src:. python - with a heredoc. Check the exception type and whether the selector ran. Fix the issue and run the existing tests with PYTHONPATH=src:. python -m unittest discover -s tests -t . -q. Report the outcome."
  ],
  expiry:[
    "Fix stale reads during paused cache iteration",
    "Reproduce this in TTLCache and TLRUCache using a manual clock and a lifetime of 5 seconds. Insert a at 0 and b at 2. Create an iterator, call next() once and keep the iterator open. Advance to 5 without resuming it.",
    "At 5, a must be absent, get('a') must return None and indexing a must raise KeyError. b must remain readable. Both len and the default currsize must be 1. Preserve lazy iteration, consistent timing within each operation and eviction behavior.",
    "Before editing, write one standalone reproducer for both caches. Run it using PYTHONPATH=src:. python - with a heredoc. Print the two results separately and finish with one combined assert with a fixed message. Do not sleep.",
    "Edit the two implementations separately. Review feedback after each change before deciding what to do next. Add regression tests without weakening existing ones. Run PYTHONPATH=src:. python -m unittest discover -s tests -t . -q and report the outcome."
  ]
};
let preset="", ownDraft=null;
const sampleFor=key=>key==="xml"?"xmltodict":"cachetools";
const availableSample=key=>key==="xml"?
  status.sample_repos?.includes("xmltodict") && !!status.xml_tasks?.[document.documentElement.lang]:
  status.sample_repo==="cachetools";
const onSample=()=>!changing && !!status.repository?.sample;
function switchToOwnRepo(){
  if(!onSample()){showRepository(true);return;}
  const saved=ownDraft;
  preset="";ownDraft=null;
  selectedIntent=saved?.intent || "code";
  $("task").value=saved?.task || "";
  $("show-output").checked=false;
  showRepository(true);
  $("github-url").value=saved?.github || "";
  $("repo-path").value=saved?.path || "";
  if(saved?.path && $("path-row").hidden)$("toggle-path").click();
}
function fillExample(key){
  if(!onSample()){
    ownDraft={task:$("task").value,intent:selectedIntent,path:$("repo-path").value,
      github:$("github-url").value || (!changing && status.repository?.url) || ""};
  }
  preset=key;selectedIntent="code";
  $("task").value=key==="xml"?status.xml_tasks[document.documentElement.lang]:
    exampleTasks[key].map(line=>displayText(line)).join("\n\n");
  $("task").scrollTop=0;
  $("show-output").checked=true;
}
$("presets").onclick=event=>{
  const button=event.target.closest("button[data-preset]");
  if(!button || !availableSample(button.dataset.preset) || selecting || posting || awaitingConfirmation)return;
  connectRepo({sample:sampleFor(button.dataset.preset)},button.dataset.preset);
};
const readOnly=()=>status.can_analyze && selectedIntent==="analyze";
const codingPlaceholder=$("task").placeholder;
const codingPrivacy=$("privacy").textContent;
function showIntent(){
  const analyze=!!readOnly();
  $("intent").hidden=!status.can_analyze;
  $("analyze").setAttribute("aria-pressed",analyze);
  $("code-mode").setAttribute("aria-pressed",!analyze);
  $("task").placeholder=analyze?"Ask a question about this repository.\n\nFor example, where does the parser turn a line break into HTML?":codingPlaceholder;
  $("task-route").classList.toggle("readonly",analyze);
  $("task-route").innerHTML=analyze?
    ico("eye")+"<span><b>One read-only answer</b> · No edits, tests or learning</span>":
    ico("stack")+"<span>Follow the live run map, then review the changes and harness decisions.</span>";
  $("task-help").textContent=analyze?"Ask about a function, file or behavior.":status.text_workspace?
    "Only eligible text files are exported.":
    "This server exports production Python only. Restart the latest monitor for other source files and tests.";
  $("run-type").textContent=analyze?"one paid read-only answer":"a paid coding run";
  $("show-output").closest("label").hidden=analyze;
  $("show-output").disabled=analyze;
  if(analyze)$("show-output").checked=false;
  document.querySelector(".run-note p").textContent=analyze?
    "DeepSeek reads selected source excerpts once. Use Code for a bug fix or a new feature.":
    "Edits stay in a separate Docker workspace. Nothing is pushed to GitHub.";
  $("privacy").textContent=analyze?"DeepSeek receives your question and selected source excerpts in one request. Keep secrets out.":codingPrivacy;
  $("followup").hidden=analyze;
}
for(const [id,intent] of [["analyze","analyze"],["code-mode","code"]]){
  $(id).onclick=()=>{selectedIntent=intent;showIntent();changed();};
}
const sameRevision=()=>status.repository && !changing && !selecting;
const isReady=()=>sameRevision() && status.has_key && !posting && !awaitingConfirmation;
function submissionState(reset=false) {
  if(reset)$("consent").checked=false;
  for(const option of $("presets").querySelectorAll("button")){
    option.hidden=!availableSample(option.dataset.preset);
    option.disabled=selecting || posting || awaitingConfirmation;
    option.setAttribute("aria-pressed",String(onSample() && option.dataset.preset===preset));
  }
  if(onSample() && status.repository.sample==="xmltodict" && !readOnly()){
    const original=Object.values(status.xml_tasks || {}).includes($("task").value.trim());
    $("task-help").textContent=original?
      "Uses 8 prior navigation votes. The submitted patch gets independent checks.":
      "Custom request. Example memory and XML acceptance checks are off.";
  }
  const cap=Number($("cap").value);
  $("task-count").textContent=$("task").value.length.toLocaleString("en-US")+" / 8,000";
  $("limit").textContent=cap>0&&cap<=100?"¥"+cap.toFixed(2):"the specified limit";
  $("consent").disabled=!isReady();
  $("send").disabled=!isReady() || !$("consent").checked || !$("task").value.trim() || !$("cap").validity.valid;
  $("send").innerHTML=posting?"Starting…":awaitingConfirmation?"Check run before retrying":
    readOnly()?ico("eye")+"Get read-only answer":ico("play")+(onSample()?"Run example":"Run Agent + Harness");
}
function changed() {
  submissionState(true);
  if(status.has_key && !awaitingConfirmation)message("submiterror","");
}
function showRepository(edit=false) {
  const repo=status.repository;
  const keepInputs=edit && changing;
  changing=edit || !repo;
  $("presets").hidden=!availableSample("empty") && !availableSample("xml");
  if(availableSample("xml"))$("open-memory").hidden=true;
  $("repo-info").classList.toggle("is-sample",onSample());
  $("switch-repo").textContent=onSample()?"Use my repository":"Change";
  $("repo-actions").hidden=!changing;
  $("repo-info").hidden=changing;
  $("refresh-repo").hidden=changing || onSample();
  $("switch-repo").hidden=!!status.fixed_repo;
  $("cancel-change").hidden=!repo || !!repo.sample;
  $("github-row").hidden=!status.github;
  if(!keepInputs)$("github-url").value="";
  $("pick").hidden=$("path-sep").hidden=$("toggle-path").hidden=!status.native_picker;
  $("repo-actions").querySelector(".chooser").hidden=!status.native_picker && $("cancel-change").hidden;
  if(!keepInputs){
    $("path-row").hidden=!!status.native_picker;
    $("toggle-path").textContent="Enter local path";
    $("repo-path").value="";
  }
  $("repo-label").textContent=repo?.name || "";
  $("branch").textContent=repo?.branch || "";
  $("commit").textContent=repo?.commit.slice(0,10) || "";
  $("commit").title=repo?.commit || "";
  const count=repo?.source_files ?? repo?.python_files;
  $("file-count").textContent=repo?count+(repo.source_files!=null?" candidate ":" Python ")+(count===1?"file":"files"):"";
  $("snapshot-note").textContent=changing?
    (status.github?"Connecting is free.":"Choose a local Git project with committed files."):
    onSample() && repo.sample==="xmltodict"?"Run on the original XML parser. The overview will summarize this run.":
    onSample()?"Bundled snapshot · Edit the task below before running.":
    repo.url?"Pinned to this commit on GitHub’s default branch. Refresh to check for updates.":
    "Only committed files are used. Uncommitted edits stay local.";
  showIntent();
  message("repo-error","");
  submissionState(true);
}
function repositoryRequest(payload,signal) {
  return request("/api/repository",{
    method:"POST",headers:{"Content-Type":"application/json","X-Encore-UI":"1"},
    body:JSON.stringify(payload),signal
  });
}
function showConnection(id,abort){
  const started=performance.now(), button=$("stop-connect");
  let closed=false, checking=false, stopping=false;
  $("repo-progress").hidden=false;
  $("repo-stage").textContent="Connecting to GitHub";
  $("repo-time").textContent="0s";
  $("snapshot-note").textContent="Fetching the default branch. You can write your task while you wait.";
  button.hidden=!id;
  button.disabled=false;
  function stop(){
    if(closed || stopping)return;
    stopping=true;button.disabled=true;
    $("repo-stage").textContent="Cancelling connection";
    repositoryRequest({cancel:id},AbortSignal.timeout(4500)).catch(err=>{
      if(!closed && err.status!==409)abort.abort();
    });
  }
  button.onclick=stop;
  const clock=setInterval(async()=>{
    $("repo-time").textContent=Math.floor((performance.now()-started)/1000)+"s";
    if(!id || stopping || checking)return;
    checking=true;
    try{
      const {connection}=await request("/api/status",{signal:AbortSignal.timeout(3500)});
      if(closed || stopping || connection?.id!==id)return;
      const fallback=connection.stage==="archive";
      $("repo-stage").textContent=fallback?"Downloading GitHub archive":"Downloading with Git";
      if(fallback)$("snapshot-note").textContent=(connection.reason || "Git did not finish.")+" Trying GitHub’s source archive automatically.";
    }catch{ /* The original POST owns the result. Never repeat it. */ }
    finally{checking=false;}
  },1000);
  const deadline=setTimeout(()=>{if(id)stop();abort.abort();},id?80000:115000);
  return ()=>{
    closed=true;clearInterval(clock);clearTimeout(deadline);
    $("repo-progress").hidden=true;button.onclick=null;
  };
}
async function connectRepo(payload,exampleKey="") {
  if(posting || selecting || mode!=="compose")return;
  const current=generation, previousNote=originalLabel($("snapshot-note").firstChild);
  const remote=payload.github || (payload.refresh && status.repository?.url);
  const controls=document.querySelectorAll('[aria-labelledby="source-title"] :is(input,button):not(#stop-connect)');
  selecting=true;submissionState(true);
  if(exampleKey){
    $("task").readOnly=true;
    $("presets").setAttribute("aria-busy","true");
  }
  controls.forEach(el=>el.disabled=true);
  message("repo-error","");
  const abort=new AbortController();
  let cleanup;
  try {
    if(remote){
      if("connection" in status)payload.request_id=crypto.randomUUID().replaceAll("-","");
      cleanup=showConnection(payload.request_id,abort);
    }else{
      $("snapshot-note").textContent=exampleKey?"Loading example…":payload.pick?"Choose a Git root in the macOS folder dialog.":"Checking the repository and current commit…";
    }
    const response=await repositoryRequest(payload,abort.signal);
    if(current!==generation)return;
    if(response.cancelled){
      $("snapshot-note").textContent=remote?"Connection cancelled. You can retry or use a local folder.":previousNote;
      return;
    }
    if(exampleKey){
      if(response.repository?.sample!==payload.sample)throw new Error("Unexpected example selection");
      fillExample(exampleKey);
    }else{
      preset="";ownDraft=null;
      $("show-output").checked=false;
    }
    status.repository=response.repository;
    status.repo=response.repository.name;
    showRepository();
    if(response.reused)$("snapshot-note").textContent="Reconnected to the saved commit. Refresh to check for updates.";
    else if(!exampleKey && response.repository.transport==="archive")$("snapshot-note").textContent="Connected via GitHub’s source archive. Refresh to check for updates.";
    if(status.has_key && !awaitingConfirmation)message("submiterror","");
    if(!$("task").value)$("task").focus({preventScroll:true});
  } catch(err) {
    if(current!==generation)return;
    $("snapshot-note").textContent=previousNote;
    message("repo-error",abort.signal.aborted?"Connection timed out. Retry or choose a local Git folder.":
      err.status?err.message:"Could not reach the local monitor. Reload to check the selection.");
  } finally {
    cleanup?.();controls.forEach(el=>el.disabled=false);
    $("task").readOnly=false;
    $("presets").removeAttribute("aria-busy");
    selecting=false;submissionState(true);
  }
}
$("pick").onclick=()=>connectRepo({pick:true});
$("connect-github").onclick=()=>{
  const github=$("github-url").value.trim();
  if(!github){message("repo-error","Enter a public GitHub repository URL.");return;}
  connectRepo({github});
};
$("github-url").onkeydown=event=>{
  if(event.key==="Enter" && !event.isComposing){event.preventDefault();$("connect-github").click();}
};
$("switch-repo").onclick=switchToOwnRepo;
$("cancel-change").onclick=()=>showRepository();
$("refresh-repo").onclick=()=>connectRepo({refresh:status.repository.id});
$("toggle-path").onclick=()=>{
  const open=$("path-row").hidden;
  $("path-row").hidden=!open;
  $("toggle-path").textContent=open?"Hide local path":"Enter local path";
  if(open)$("repo-path").focus();
};
$("connect").onclick=()=>{
  const path=$("repo-path").value.trim();
  if(!path){message("repo-error","Enter a local Git folder path.");return;}
  connectRepo(status.github && /^https?:\/\//i.test(path)?{github:path}:{path});
};
$("repo-path").onkeydown=event=>{
  if(event.key==="Enter" && !event.isComposing){event.preventDefault();$("connect").click();}
};
$("task").oninput=$("cap").oninput=$("show-output").onchange=changed;
$("consent").onchange=()=>submissionState();
$("examples").onclick=()=>prepareExample();
$("view-last").onclick=()=>watch(status.job);
function canReopen(page,current){
  const repo=page?.repository, selected=current.repository;
  return !standalone && !current.running && !current.connection && page?.job===current.job &&
    page?.intent==="analyze" && !page.running && page.result?.status==="Analyzed" &&
    !!repo && !!selected && (repo.url?repo.url===selected.url:page.same_repository && !selected.url) &&
    repo.name===selected.name && repo.commit===selected.commit && repo.branch===selected.branch;
}
// A draft can cross modes. Consent, output permissions and model answers cannot.
async function openInCode(job){
  const id=generation;
  try {
    const current=await request("/api/status");
    if(id!==generation)return;
    if(current.running && current.job){status=current;watch(current.job);return;}
    const page=current.job===job?await request("/api/events?job="+encodeURIComponent(job)+"&after=0"):null;
    if(id!==generation)return;
    if(!canReopen(page,current))throw new Error("Selection changed");
    status=current;previousDraft=page.job;selectedIntent="code";
    $("task").value=page.task;$("cap").value=Number(page.cap).toFixed(2);
    $("show-output").checked=false;
    compose();
    $("snapshot-note").textContent="Original task and limit copied from Analyze. Review before starting a new paid run.";
  } catch {
    if(id!==generation)return;
    if(!latest)compose();
    message(latest?"error":"repo-error","Could not match the last analysis to this repository and commit. No task was submitted. Reload to check the selection.");
  }
}
$("open-code").onclick=()=>openInCode(latest.job);
function compose() {
  if(posting || selecting || standalone)return;
  if(status.running && status.job){watch(status.job);return;}
  pause();clearTimeout(pollId);generation++;mode="compose";latest=null;inspected=null;
  $("workspace").classList.remove("running","series-run");toggleLaunch(false,true);
  message("error","");message("offline","");
  $("view-last").hidden=!status.job;
  $("free-check").hidden=!status.task_example;
  // A custom draft may still have the last sample selected on the server.
  showRepository(changing || (!!status.repository?.sample && !$("task").value));
  if(!("repository" in status))message("repo-error","Restart the monitor using Open Encore Harness.command to enable repository selection.");
  if(!awaitingConfirmation)message("submiterror",status.has_key?"":"Set DEEPSEEK_API_KEY in the terminal and restart. Never enter the key on this page.");
  window.history.replaceState(null,"",location.pathname+"?new=1"+location.hash);
  window.scrollTo({top:0});
}
async function newTask() {
  if(posting || selecting)return;
  if(standalone){
    dialog("Start a live task",'<p class="dialogtext">This offline file only plays recordings.</p>'+
      panel("Work on a Git repository","Double-click Open Encore Harness.command. Connect a public GitHub project or a local Git repository. Ask a question or request a change.")+
      panel("Before you run","Code mode requires Docker and the Encore Harness image. Enter your DeepSeek key only in the terminal. Review the spending limit before you start.")+
      '<div class="dialogfoot"><button class="text-btn" id="showall">Browse replays '+ico("arrow")+'</button><button class="dark-btn" id="gotit">Got it</button></div>');
    $("gotit").onclick=closeDialog;$("showall").onclick=browse;return;
  }
  try { status=await request("/api/status"); }
  catch { dialog("Monitor disconnected",'<p class="dialogtext">Reconnect to the local monitor before sending a task. No request has been sent.</p>');return; }
  if(mode!=="compose" && !awaitingConfirmation && (previousDraft || (latest && !latest.archived)))selectedIntent="code";
  if(previousDraft && !status.running && !awaitingConfirmation){
    preset="";ownDraft=null;
    previousDraft=null;$("task").value="";$("show-output").checked=false;
  }
  compose();
}
$("submitjob").onsubmit=async e=>{
  e.preventDefault();
  if(mode!=="compose" || !isReady() || !$("consent").checked)return;
  const task=$("task").value.trim(),cap=Number($("cap").value);
  if(!task){message("submiterror","Describe what the agent should change.");return;}
  const body={task,cap,live:true,selection:status.repository.id,show_output:$("show-output").checked};
  if(readOnly())body.intent="analyze";
  const previous=status.job;
  posting=true;$("draft").disabled=true;submissionState();message("submiterror","");
  try {
    const accepted=await request("/api/run",{method:"POST",headers:{"Content-Type":"application/json","X-Encore-UI":"1"},body:JSON.stringify(body)});
    status.job=previousDraft=accepted.job;status.running=true;
    watch(accepted.job,false,body);
  } catch(err) {
    if(err.status)message("submiterror",err.message);
    else {
      awaitingConfirmation=true;
      message("submiterror","Confirmation was lost. Refresh to check the run. This request will not be sent again automatically.");
      try {
        status=await request("/api/status");
        if(status.job && status.job!==previous){awaitingConfirmation=false;watch(status.job);}
      } catch { /* Leave submission locked until the server is reachable. */ }
    }
  } finally {
    posting=false;$("draft").disabled=false;submissionState(true);
  }
};
$("modal").addEventListener("cancel",e=>{if(posting)e.preventDefault();});
$("newtask").onclick=newTask;
async function init() {
  try {
    const params=new URLSearchParams(location.search);
    if(standalone){
      samples=JSON.parse(embedded.textContent);
      if(samples.check && (document.body.hasAttribute("data-check") || params.get("record")==="check"))await openCheck();
      else if(document.body.hasAttribute("data-store") || params.get("record")==="store")await openStore();
      else selectRun(6);
      return;
    }
    status=await request("/api/status");
    window.dispatchEvent(new Event("encore-harness:ready"));
    if(params.get("record")==="store" || params.get("record")==="check"){
      if(params.get("record")==="check"){
        if(!status.task_example){compose();message("error","This monitor has no in-task recording.");return;}
        await openCheck();
      } else await openStore();
      if(latest?.archived && params.get("play")==="1")replayRun();
      const step=Number(params.get("step"));
      if(latest?.archived && Number.isInteger(step) && step>0 && step<=events.length){
        if(mode!=="recording")replayRun();
        seek(step-1);
      }
    }
    else if(status.running && status.job)watch(status.job);
    else if(params.get("draft")==="check" && status.fixed_repo && status.task_example){
      const sample=await request("/check-example.json");
      selectedIntent="code";
      $("task").value=sample.task;
      $("show-output").checked=false;
      compose();
      $("snapshot-note").textContent="Live task on the selected local checkout. Request copied from the public recording. Review before authorizing a new paid run.";
    }
    else if(params.has("code"))await openInCode(params.get("code"));
    else if(params.get("new")==="1")compose();
    else if(["1","series"].includes(params.get("example")))prepareExample(params.get("example")==="series");
    else if(status.job)watch(status.job);
    else compose();
  } catch {
    message("error",standalone?"Open the complete standalone replay.":"The local monitor could not be reached. Reconnect before starting a run.");
  }
}
// Translate only display labels. The event stream and all editable values stay
// in the original language, including evidence that reached a model request.
const originalLabels=new WeakMap();
let displayText=text=>text;
const originalLabel=node=>node ? originalLabels.get(node)?.source ?? node.textContent : "";
function setupLanguage(){
  const dictionary=JSON.parse($("locale-zh-CN").textContent);
  const languageKey="encore-harness.language";
  const preferred=new URLSearchParams(location.search).get("lang");
  let saved;
  try{ saved=localStorage.getItem(languageKey) || localStorage.getItem("evoharness.language"); }catch{ /* Private browsing or a local file. */ }
  let locale=(preferred || saved)==="en"?"en":"zh-CN";
  const patterns=Object.entries(dictionary).filter(([key])=>key.includes("{0}"))
    .sort(([a],[b])=>b.length-a.length).map(([key,value])=>{
      const pieces=key.split(/\{\d+\}/g);
      const pattern=pieces.map(p=>p.replace(/[.*+?^$\x7b\x7d()|[\]\\]/g,"\\$&")).join("(.{1,200}?)");
      return {start:pieces[0],end:pieces.at(-1),regex:new RegExp("^"+pattern+"$"),value};
    });
  function translate(value,depth=0) {
    if(Object.hasOwn(dictionary,value))return dictionary[value];
    if(depth>=4 || !/[a-z]/i.test(value) || value.length>1500)return value;
    const part=piece=>translate(piece,depth+1);
    // Compound captions include independently sourced event descriptions.
    if(value.startsWith("· "))return "· "+part(value.slice(2));
    if(value.includes("\n") && !value.includes("\n\n"))return value.split("\n").map(part).join("\n");
    if(value.includes(" · "))return value.split(" · ").map(part).join(" · ");
    if(value.endsWith(".") && Object.hasOwn(dictionary,value.slice(0,-1)))return dictionary[value.slice(0,-1)];
    for(const {start,end,regex,value:format} of patterns){
      if(!value.startsWith(start) || !value.endsWith(end))continue;
      if(!start && !/^\d/.test(value) && !end.includes("occurred again") && !end.includes("function was imported"))continue;
      const match=value.match(regex);
      if(!match)continue;
      return format.replace(/\{(\d+)\}/g,(_,i)=>{
        const field=match[Number(i)+1];
        return /^(Step |Agent\. |Harness\. |Comparison only)/.test(value)?part(field):field;
      });
    }
    if(value.includes(". ")){
      const parts=value.split(/(?<=\.) (?=[A-Z0-9])/);
      if(parts.length>1)return parts.map(part).join(" ");
    }
    return value;
  }
  displayText=text=>locale==="en"?text:translate(text);
  const raw='[translate="no"],script,style,noscript,svg,pre,code,textarea,.procedure,.filebar b,#repo-label,#branch,#answer-body,#answer-sources a,#languages button,.case .sub';
  function localize(node){
    const text=node.nodeType===Node.TEXT_NODE;
    if(!text && node.nodeType!==Node.ELEMENT_NODE)return;
    const el=text?node.parentElement:node;
    if(!el || !el.isConnected || (text?el.closest(raw):el.closest('[translate="no"],script,style,noscript,svg,pre,code')))return;
    if(text && !node.data.trim())return;
    const fields=text?["data"]:["aria-label","aria-valuetext","title","placeholder"];
    for(const field of fields){
      const now=text?node.data:el.getAttribute(field);
      if(!now)continue;
      const storage=text?node:el.getAttributeNode(field);
      const before=originalLabels.get(storage);
      const source=before && before.display===now?before.source:now;
      const display=locale==="en"?source:source.replace(source.trim(),()=>translate(source.trim()));
      if(now===display)continue;
      originalLabels.set(storage,{source,display});
      if(text)node.data=display;
      else el.setAttribute(field,display);
    }
  }
  function visit(root){
    if(!root.isConnected)return;
    localize(root);
    if(root.nodeType!==Node.ELEMENT_NODE)return;
    const walk=document.createTreeWalker(root,NodeFilter.SHOW_ELEMENT|NodeFilter.SHOW_TEXT,{
      acceptNode:n=>n.nodeType===Node.ELEMENT_NODE && n.matches('script,style,noscript,svg,pre,code,[translate="no"]')?
        NodeFilter.FILTER_REJECT:NodeFilter.FILTER_ACCEPT
    });
    while(walk.nextNode())localize(walk.currentNode);
  }
  // Patch the new labels, never rebuild controls or restart polling on a toggle.
  const observer=new MutationObserver(records=>{
    if(locale==="en")return;
    for(const record of records){
      if(record.type==="childList")record.addedNodes.forEach(visit);
      else localize(record.target);
    }
  });
  function apply(){
    document.documentElement.lang=locale;
    document.querySelectorAll("[data-lang]").forEach(b=>b.setAttribute("aria-pressed",String(locale===b.dataset.lang)));
    visit(document.documentElement);
  }
  $("languages").onkeydown=event=>{
    if(!["ArrowLeft","ArrowRight"].includes(event.key))return;
    event.stopPropagation();event.preventDefault();
    const button=$("languages").querySelector('[aria-pressed="false"]');
    button.focus({preventScroll:true});button.click();
  };
  $("languages").onclick=event=>{
    const option=event.target.closest("[data-lang]");
    if(!option)return;
    locale=option.dataset.lang;
    try{localStorage.setItem(languageKey,locale);}catch{ /* Session-only choice. */ }
    if(!standalone && new URLSearchParams(location.search).has("lang")){
      const url=new URL(location.href);
      url.searchParams.set("lang",locale);
      window.history.replaceState(null,"",url);
    }
    apply();
  };
  apply();
  observer.observe(document.documentElement,{childList:true,subtree:true,attributes:true,
    attributeFilter:["aria-label","aria-valuetext","title","placeholder"]});
}
setupLanguage();
init();
