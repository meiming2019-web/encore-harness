"""Conservative, cross-project reuse of one Python first-file preference at a time.

Only verified, committed web jobs can contribute. The catalog is a projection of
local journals, never a writable prompt, copy of an episode or pool of shell commands.
Historical scores are display-only and never enter this module.
"""

from __future__ import annotations

import math
import re
import subprocess
from collections import Counter
from dataclasses import dataclass, field

from encore_harness.engine.core import digest, sha
from encore_harness.engine.sandbox import production

from . import repository
from .applicability import fingerprint
from .github_source import canonical_url

PROTOCOL = "python-first-file-web-v1"
FEATURES = ("test_peer", "named", "module", "definition", "reference", "lexical", "path")
# One family-wide false-positive budget. Never tune against the displayed historical panels.
ALPHA = 0.05
REQUIRED = len(FEATURES) / ALPHA


def project(url):
    """The same GitHub origin counts once, independent of path, transport or case."""
    return digest(["github", canonical_url(url).lower()])


def checkout_project(repo):
    """Do not publish remote names, credentials or local checkout paths."""
    try:
        raw = repository._git(
            repo, "config", "--local", "--no-includes", "--get", "remote.origin.url"
        )
        url = raw.decode("ascii").strip()
        url = re.sub(
            r"^(?:git@github\.com:|ssh://git@github\.com/)", "https://github.com/", url, flags=re.I
        )
        return project(url)
    except (OSError, ValueError, subprocess.SubprocessError):
        # Anonymous paths, sample directories and unrecognized remotes cannot
        # establish independent project identities.
        return None


def version(feature, sources):
    return digest([PROTOCOL, feature, sorted(sources)])[:12]


def evidence(wins, losses):
    """A uniform mixture of Bernoulli likelihood ratios against a fair sign.

    Use only the positive side. Looking again after each independent project is
    allowed under the conditional fair-sign null. This is not a success probability.
    """
    n = wins + losses
    if wins <= losses:
        return 0.0
    return 2**n / ((n + 1) * math.comb(n, wins))


@dataclass
class Rule:
    name: str
    support: Counter = field(default_factory=Counter)
    sources: tuple = ()
    checks: dict = field(default_factory=dict)
    uses: int = 0
    suspended: tuple[str, str] | None = None

    @property
    def key(self):
        return version(self.name, self.sources) if self.sources else None

    def discover(self, repo, vote):
        if self.sources:
            return
        self.support[repo] += vote
        if sum(v > 0 for v in self.support.values()) >= 2 and sum(self.support.values()) > 0:
            # Freeze *all* contributors, including those that disagreed.
            self.sources = tuple(sorted(self.support))

    def totals(self):
        return Counter(self.checks.values())

    @property
    def stage(self):
        if self.suspended:
            return "suspended"
        scores = self.totals()
        wins, losses = scores["win"], scores["loss"]
        if self.sources and wins - 1 > losses and evidence(wins, losses) >= REQUIRED:
            return "active"
        return "candidate"

    def summary(self, labels):
        scores = self.totals()
        stage = self.stage
        reason = {"active": "qualified", "suspended": "regression"}.get(
            stage, "need_validation" if self.sources else "need_sources"
        )
        checks = [
            dict(
                repo=labels[k], wins=int(v == "win"), losses=int(v == "loss"), ties=int(v == "tie")
            )
            for k, v in self.checks.items()
        ]
        result = dict(
            rule=self.name,
            version=self.key,
            stage=stage,
            origin="live",
            reason=reason,
            sources=[labels[k] for k in self.sources or self.support],
            validation=checks,
            wins=scores["win"],
            losses=scores["loss"],
            ties=scores["tie"],
            evidence=round(evidence(scores["win"], scores["loss"]), 3),
            required=REQUIRED,
            uses=self.uses,
        )
        if self.suspended:
            repo, cause = self.suspended
            result["pause"] = dict(repo=labels[repo], cause=cause)
        return result


def _hex(value, width=64):
    return isinstance(value, str) and bool(re.fullmatch(rf"[a-f0-9]{{{width}}}", value))


def _pick(rows, feature):
    """The only transferable action is moving one production file to the front."""
    if not rows or rows[0]["reason"] == "traceback" or not rows[0]["path"].endswith(".py"):
        return None
    for item in rows:
        if feature in item["features"] and production(item["path"]):
            return item if item["path"] != rows[0]["path"] else None
    return None


def apply(navigator, plan):
    if plan and plan["status"] == "applied":
        chosen = _pick(navigator.rows, plan["rule"])
        if not chosen or digest(chosen["path"]) != plan["options"][plan["rule"]]:
            raise ValueError("Unmatched global suggestion")
        navigator.queue.remove(chosen)
        navigator.queue.insert(0, chosen)
        navigator.global_rule = plan["rule"]


def public(plan):
    """Return a narrow per-run explanation, never an origin hash or candidate path."""
    if not plan:
        return None
    feature = plan["rule"]
    receipt = dict(
        rule=feature,
        status=plan["status"],
        version=plan["versions"].get(feature),
        delivery=plan.get("delivery"),
        outcome=plan.get("results", {}).get(feature),
    )
    if len(plan["versions"]) > 1:
        receipt["comparisons"] = [
            dict(rule=k, version=v, outcome=plan["results"].get(k))
            for k, v in plan["versions"].items()
        ]
    return receipt


def finish(plan, event, trace, navigator):
    """Score preselected locations only after the independent repository check."""
    if not plan:
        return
    event["global_ranking"] = plan
    initial = trace.get("navigation", {}).get("initial", {})
    delivered = initial.get("first_changed")
    plan["delivery"] = (delivered is True) if plan["status"] == "applied" else None
    if (
        event["navigation"]["verification"] != "reproduced_and_fixed"
        or type(delivered) is not bool
        or not plan["options"]
        or not all(production(k) and isinstance(v, str) for k, v in trace["changes"].items())
    ):
        return
    changed = {
        digest(path)
        for path, body in trace["changes"].items()
        if production(path)
        and path in navigator.files
        and isinstance(body, str)
        and navigator.files[path] != body.encode()
    }
    if not changed:
        return
    before = plan["baseline"] in changed
    for feature, target in plan["options"].items():
        after = target in changed
        plan["results"][feature] = "tie" if before == after else "win" if after else "loss"


class Book:
    """Replay observations in chronological order. Never learn from the current request."""

    def __init__(self, available=True):
        self.available = available
        self.rules = {name: Rule(name) for name in FEATURES}
        self.labels = {}
        self.seen = set()
        self.owners = {}

    def summary(self):
        return dict(
            schema=1,
            available=self.available,
            rules=[
                rule.summary(self.labels)
                for rule in self.rules.values()
                if rule.sources or any(v > 0 for v in rule.support.values())
            ]
            if self.available
            else [],
        )

    def independent(self, repo, task, base, tree):
        return task not in self.seen and all(
            self.owners.get(key, repo) == repo for key in (base, tree)
        )

    def prepare(self, repo, base, nav):
        tree = digest(
            [(path, sha(nav.files[path])) for path in sorted(nav.files) if production(path)]
        )
        task = fingerprint(nav.task)
        plan = dict(
            protocol=PROTOCOL,
            project=repo,
            tree=tree,
            rule=None,
            status="unchanged",
            baseline=digest(nav.rows[0]["path"]) if nav.rows else None,
            options={},
            versions={},
            results={},
        )
        if not self.available:
            plan["status"] = "unavailable"
        elif not self.independent(repo, task, base, tree):
            plan["status"] = "ineligible"
        elif nav.eligible_votes:
            plan["status"] = "local"
        else:
            for name, rule in self.rules.items():
                if not rule.sources or repo in rule.sources or rule.suspended:
                    continue
                chosen = _pick(nav.rows, name)
                if not chosen:
                    continue
                if rule.stage == "active":
                    # Never stack rules or use a validation project for self-confirmation.
                    plan.update(
                        rule=name,
                        status="applied",
                        versions={name: rule.key},
                        options={name: digest(chosen["path"])},
                    )
                    break
                if repo not in rule.checks:
                    plan["options"][name] = digest(chosen["path"])
                    plan["versions"][name] = rule.key
                    if not plan["rule"]:
                        plan.update(rule=name, status="shadow")
        apply(nav, plan)
        return plan

    def add(self, event, vote, label, base):
        plan = event["global_ranking"]
        task, repo, tree = event["task"], plan["project"], plan["tree"]
        if plan["status"] in ("ineligible", "unavailable") or not self.independent(
            repo, task, base, tree
        ):
            return
        self.labels.setdefault(repo, label or ("Git " + repo[:8]))
        self.seen.add(task)
        self.owners[base] = self.owners[tree] = repo
        applied = plan["status"] == "applied"
        for name, key in plan["versions"].items():
            rule = self.rules[name]
            if not rule.sources or rule.key != key or repo in rule.sources:
                continue
            outcome = plan["results"].get(name)
            if applied:
                if not plan["delivery"]:
                    continue
                rule.uses += 1
                # An intervention can veto future use but never confirm itself.
                if not rule.suspended:
                    if outcome == "loss":
                        rule.suspended = (repo, "loss")
                    elif event["navigation"]["verification"] == "still_failing":
                        rule.suspended = (repo, "still_failing")
            elif outcome and repo not in rule.checks and rule.stage == "candidate":
                rule.checks[repo] = outcome
        if not applied and vote:
            for name in FEATURES:
                if name in vote["helped"] or name in vote["missed"]:
                    self.rules[name].discover(repo, 1 if name in vote["helped"] else -1)


def check(plan, event, source, repo, trace):
    """Reject malformed or cross-scoped artifacts before indexing even a single field."""
    if (
        plan["protocol"] != PROTOCOL
        or source not in {"connected", "local"}
        or not trace["task"].get("workspace")
        or not _hex(plan["project"])
        or not _hex(plan["tree"])
        or (repo and plan["project"] != project("https://github.com/" + repo))
    ):
        raise ValueError("Invalid project")
    status = plan["status"]
    options, versions, results = plan["options"], plan["versions"], plan["results"]
    if (
        status not in {"local", "ineligible", "unavailable", "unchanged", "shadow", "applied"}
        or not all(isinstance(x, dict) for x in (options, versions, results))
        or not set(options) <= set(FEATURES)
        or set(options) != set(versions)
        or not set(results) <= set(options)
        or any(not _hex(k, 12) for k in versions.values())
        or any(not _hex(v) or v == plan["baseline"] for v in options.values())
        or (options and not _hex(plan["baseline"]))
        or any(v not in {"win", "loss", "tie"} for v in results.values())
        or (results and event["navigation"]["verification"] != "reproduced_and_fixed")
        or ((status in {"applied", "shadow"}) != bool(options))
        or (plan["rule"] not in options if options else plan["rule"] is not None)
    ):
        raise ValueError("Invalid transfer decision")
    initial = trace.get("navigation", {}).get("initial", {})
    if options:
        actions = trace["navigation"]["actions"]
        expected = options[plan["rule"]] if status == "applied" else plan["baseline"]
        if (
            event["navigation"]["actions"] != actions
            or initial.get("eligible_votes") != 0
            or (results and set(results) != set(options))
            or (results and type(initial.get("first_changed")) is not bool)
            or (results and trace["status"] != "Submitted")
            or (results and not trace["changes"])
            or (
                initial.get("first_changed") is not None
                and (
                    initial["first_changed"] is not (status == "applied")
                    or not actions
                    or actions[0]["action"] != "initial"
                    or digest(actions[0]["path"]) != expected
                )
            )
        ):
            raise ValueError("Invalid first-file comparison")
    if status == "applied":
        if (
            len(options) != 1
            or initial.get("global_rule") != plan["rule"]
            or plan["delivery"] is not (initial.get("first_changed") is True)
        ):
            raise ValueError("Inconsistent global delivery")
    elif plan["delivery"] is not None or initial.get("global_rule") is not None:
        raise ValueError("Unexpected transfer")
