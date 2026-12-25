"""Use Mini's original loop, OpenAI-style bash tool, default templates, and explicit submit."""

import re
import time
from pathlib import Path
from types import SimpleNamespace

import minisweagent
import yaml
from minisweagent.agents.default import DefaultAgent
from minisweagent.exceptions import FormatError, LimitsExceeded, Submitted
from minisweagent.models.utils.actions_toolcall import (
    BASH_TOOL,
    format_toolcall_observation_messages,
    parse_toolcall_actions,
)

from .core import digest, save
from .sandbox import SUBMIT, Box, patch, unpack
from .tasks import problem

if minisweagent.__version__ != "2.4.6":
    raise RuntimeError("Pin mini-swe-agent to 2.4.6")
CONFIG = yaml.safe_load((Path(minisweagent.__file__).parent / "config/mini.yaml").read_text())
NATIVE = dict(name="native", window=10000)
MANUAL = dict(
    name="manual",
    window=4000,
    skill="Search narrowly, inspect the relevant code, implement a general solution and verify it. Combine independent shell operations. Use concise output and avoid rereading unchanged files. Do not repeat probes. Run focused tests and submit when finished.",
    repeat="This result has already been seen. Change approach and make progress on the source edit.",
    cadence="progress",
)
GROUND = """Work in /job on the supplied Python repository. Only production Python changes are exported automatically. Keep tests and configuration unchanged. No network, git or rg. Use grep/find, sed, python and python -m pytest. Each bash call starts at /job. Finish with the single command: echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"""
SYSTEM = CONFIG["agent"]["system_template"].strip()


class Shell:
    config = SimpleNamespace(timeout=28)

    def __init__(self, box):
        self.box = box
        self.events = []
        self.closed = False

    def get_template_vars(self):
        return {
            "system": "Linux",
            "release": "container",
            "version": "Python 3.11",
            "machine": "aarch64",
        }

    def execute(self, action):
        cmd = action["command"].strip()
        if cmd == SUBMIT:
            self.closed = True
            raise Submitted(
                dict(
                    role="exit",
                    content="Submitted",
                    extra={"exit_status": "Submitted", "submission": ""},
                )
            )
        out = self.box.run(cmd)
        if out["returncode"] == 0 and out["output"].splitlines()[:1] == [
            "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
        ]:
            self.closed = True
            raise Submitted(
                dict(
                    role="exit",
                    content="Submitted",
                    extra={"exit_status": "Submitted", "submission": ""},
                )
            )
        out["exception_info"] = ""
        self.events.append(dict(cmd=cmd, rc=out["returncode"], text=out["output"]))
        return out

    def serialize(self):
        return {}


def public_message(m):
    return {k: m[k] for k in ("role", "content", "tool_calls", "tool_call_id") if k in m}


class Provider:
    def __init__(self, meter, scope, policy, ceiling, limit):
        self.meter, self.scope, self.policy = meter, scope, policy
        self.calls = []
        self.ceiling = ceiling
        self.limit = limit
        self.notes = []
        self.outputs = []
        self.seen = set()
        self.last_delta = None
        self.checked = False

    def get_template_vars(self):
        return {}

    def serialize(self):
        return {}

    def format_message(self, **kwargs):
        return kwargs

    def query(self, history):
        messages = [public_message(m) for m in history]
        if self.policy.get("retain"):
            from .learning import project_context

            messages = project_context(messages, self.policy, self.notes)
        if sum(b["flat"] for b in self.calls) >= self.ceiling:
            raise LimitsExceeded(
                dict(
                    role="exit", content="Budget", extra={"exit_status": "Budget", "submission": ""}
                )
            )
        if self.policy.get("mode") == "json":
            from .workflow import as_json_chat, convert

            raw, bill = self.meter.ask(self.scope, as_json_chat(messages), None, self.limit)
            raw = convert(raw, len(self.calls))
        else:
            raw, bill = self.meter.ask(self.scope, messages, [BASH_TOOL], self.limit)
        self.calls.append(bill)
        calls = raw.get("tool_calls") or []
        actions = [
            SimpleNamespace(id=c["id"], function=SimpleNamespace(**c["function"])) for c in calls
        ]
        parsed = parse_toolcall_actions(
            actions, format_error_template=CONFIG["model"]["format_error_template"]
        )
        if any(not isinstance(a["command"], str) for a in parsed):
            raise FormatError(dict(role="user", content="Specify one bash command as a string."))
        return dict(
            role="assistant",
            content=raw.get("content") or "",
            tool_calls=calls,
            extra=dict(cost=bill["units"] / 1e8, actions=parsed),
        )

    def format_observation_messages(self, message, outputs, template_vars):
        cap = self.policy["window"]
        if self.policy["name"] == "native":
            return format_toolcall_observation_messages(
                actions=message["extra"]["actions"],
                outputs=outputs,
                observation_template=CONFIG["model"]["observation_template"],
                template_vars=template_vars,
            )
        rows = []
        duplicate = False
        for a, out in zip(message["extra"]["actions"], outputs, strict=True):
            text = out["output"]
            size = cap
            if self.policy.get("widen") and any(
                c == a["command"] and n > cap for c, n in self.outputs
            ):
                size = 10000
                self.notes.append({"adapt": "reread", "cap": size})
            self.outputs.append((a["command"], len(text)))
            if len(text) > size:
                n = size // 2
                tail = out["returncode"] != 0 and self.policy.get("errors") == "tail"
                if tail:
                    n = size // 5
                text = (
                    text[:n]
                    + "\n[... omitted; narrow the command to recover ...]\n"
                    + text[-(size - n) :]
                )
            response = "exit " + str(out["returncode"]) + "\n" + text
            signature = digest([a["command"], out["returncode"], out["output"]])
            if signature in self.seen and self.policy.get("repeat"):
                duplicate = True
                response += "\n[Harness] " + self.policy["repeat"]
                self.notes.append(dict(adapt="repeat", call=len(self.calls)))
            self.seen.add(signature)
            rows.append(dict(role="tool", tool_call_id=a["tool_call_id"], content=response))
        hint = self.policy.get("guide", "off")
        if rows and (self.policy.get("cadence") == "progress" or hint != "off"):
            paths = self.state()
            remaining = self.steps - len(self.calls)
            if hint != "off":
                from .workflow import guide

                delta = digest(paths)
                if delta != self.last_delta:
                    self.checked = False
                elif paths:
                    for event, out in zip(message["extra"]["actions"], outputs, strict=True):
                        if out["returncode"] == 0 and re.search(
                            r"\b(pytest|unittest|assert)\b", event["command"]
                        ):
                            self.checked = True
                self.last_delta = delta
                if hint == "phase" or duplicate:
                    rows[-1]["content"] += "\n[Harness] " + guide(paths, self.checked, duplicate)
                    self.notes.append(
                        dict(
                            adapt="guide",
                            changed=bool(paths),
                            checked=self.checked,
                            call=len(self.calls),
                        )
                    )
            if self.policy.get("cadence") == "progress":
                rows[-1]["content"] += (
                    "\n[Harness] Calls left: "
                    + str(remaining)
                    + ". Changed source: "
                    + (", ".join(paths)[:250] or "none yet")
                )
        return rows


def task_prompt(task, files, policy):
    """Render the frozen worker instructions, with only the requested source context."""
    if policy["name"] == "native":
        return task + "\n\n" + GROUND
    ground = GROUND
    if policy.get("mode") == "json":
        ground = ground.replace(
            "Finish with the single command: echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT",
            "Use JSON to submit explicitly.",
        )
    question = ground + "\n" + policy["skill"] + "\nTask:\n" + task
    if policy.get("prefetch") == "rank":
        from .workflow import ranked, render

        return question + render(
            files, ranked(files, task, policy["radius"], policy["clips"]), policy["radius"]
        )
    if policy.get("prefetch"):
        from .learning import prefetch

        return question + prefetch(files, task, policy)
    return question


def run_in_box(
    provider, packed, files, prompt, steps, *, box_factory, worker=DefaultAgent, native=False
):
    """One Mini lifecycle. Specialised workers can observe an edit before the next call."""
    with box_factory(packed) as box:

        def snapshot():
            provider.latest = box.export(files)
            return provider.latest

        provider.steps = steps
        provider.state = snapshot
        env = Shell(box)
        agent = worker(
            provider,
            env,
            system_template=CONFIG["agent"]["system_template"] if native else SYSTEM,
            instance_template=CONFIG["agent"]["instance_template"] if native else "{{task}}",
            step_limit=steps,
            cost_limit=0,
            wall_time_limit_seconds=520,
            output_path=None,
        )
        status = agent.run(prompt)["exit_status"]
        return status, env.events, box.export(files)


def run_task(meta, packed, policy, meter, scope, folder, *, steps=26, ceiling=400000, limit=1900):
    t = time.monotonic()
    files = unpack(packed)
    question = task_prompt(meta["task"], files, policy)
    provider = Provider(meter, scope, policy, ceiling, limit)
    status, events, changes = run_in_box(
        provider, packed, files, question, steps, box_factory=Box, native=policy["name"] == "native"
    )
    trace = dict(
        scope=scope,
        task=meta,
        policy=policy,
        events=events,
        receipts=provider.calls,
        notes=provider.notes,
        status=status,
        changes=changes,
        seconds=round(time.monotonic() - t, 3),
        budget=[steps, ceiling, limit],
    )
    save(folder / "trace.json", trace)
    (folder / "result.diff").write_text(patch(files, changes))
    return trace


def solve(name, policy, meter, folder, *, draw="main", **kwargs):
    if (folder / "trace.json").exists():
        from .core import load

        trace = load(folder / "trace.json")
        if (
            trace["policy"] != policy
            or trace["task"]["id"] != name
            or trace["scope"] != draw + "/" + name
        ):
            raise ValueError("Do not overwrite a different run")
        return trace
    return run_task(*problem(name), policy, meter, draw + "/" + name, folder, **kwargs)
