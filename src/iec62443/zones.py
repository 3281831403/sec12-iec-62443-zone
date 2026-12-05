"""IEC 62443 zone and conduit design review with staged verdicts."""

from __future__ import annotations

ERROR = "invalid zone design"
STAGES = ("parse", "link", "evaluate", "policy", "report")
POLICIES = ("strict", "baseline")
DEFAULT_POLICY = "strict"
MODES = ("one-way", "two-way")
LEVELS = (1, 2, 3, 4)
MAX_LEVEL = 4
MAX_ZONES = 8
MAX_CONDUITS = 8
MAX_ASSETS = 8
MAX_ASSET_TOTAL = 24
MAX_LABEL = 32
MAX_REQUIREMENT = 24
SEPARATORS = " ()/._-"


def _base(state, stage):
    state = dict(state)
    state["stage"] = stage
    state["stages"] = list(STAGES[: STAGES.index(stage) + 1])
    return state


def _reject(stage, reason):
    return {
        "state": "rejected",
        "stage": stage,
        "reason": reason,
        "stages": list(STAGES[: STAGES.index(stage) + 1]),
        "verdict": "undetermined",
        "zones": {},
        "conduits": {},
        "counts": {"zones": 0, "blocking": []},
    }


def _text(value, limit):
    if not isinstance(value, str) or not value.isascii():
        raise ValueError(ERROR)
    if not 1 <= len(value) <= limit:
        raise ValueError(ERROR)
    if any(char.isspace() for char in value):
        raise ValueError(ERROR)
    return value


def _level(value):
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(ERROR)
    if not 1 <= value <= MAX_LEVEL:
        raise ValueError(ERROR)
    return value


def profile(policy=DEFAULT_POLICY):
    """Report the review budget and the vocabulary one policy accepts."""
    if policy not in POLICIES:
        raise ValueError(ERROR)
    return {
        "policy": policy,
        "modes": list(MODES),
        "levels": list(LEVELS),
        "max_zones": MAX_ZONES,
        "max_conduits": MAX_CONDUITS,
        "max_assets": MAX_ASSETS,
        "strict": policy == "strict",
        "stages": list(STAGES),
    }


def normalize_requirement(value):
    """Fold one requirement identifier into the dotted lowercase form."""
    if not isinstance(value, str):
        raise ValueError(ERROR)
    text = value.strip()
    out = []
    for char in text:
        if char.isalnum():
            out.append(char)
        elif char in "._":
            if out and out[-1] != ".":
                out.append(".")
        else:
            raise ValueError(ERROR)
    folded = "".join(out).strip(".")
    if not 1 <= len(folded) <= MAX_REQUIREMENT:
        raise ValueError(ERROR)
    return folded


def load_design(document):
    """Parse one zone design and index its assets and conduits."""
    if not isinstance(document, dict):
        raise ValueError(ERROR)
    if set(document) != {"id", "zones", "conduits"}:
        raise ValueError(ERROR)
    ident = _text(document["id"], MAX_LABEL)
    zones_in = document["zones"]
    conduits_in = document["conduits"]
    if not isinstance(zones_in, list) or not 1 <= len(zones_in) <= MAX_ZONES:
        raise ValueError(ERROR)
    if not isinstance(conduits_in, list) or not 0 <= len(conduits_in) <= MAX_CONDUITS:
        raise ValueError(ERROR)
    zones = {}
    assets = set()
    for item in zones_in:
        if not isinstance(item, dict) or set(item) != {
            "id",
            "target",
            "achieved",
            "assets",
            "requirements",
        }:
            raise ValueError(ERROR)
        zid = _text(item["id"], MAX_LABEL)
        if not zid.startswith("zn-") or not zid[3:].isdigit():
            raise ValueError(ERROR)
        members = item["assets"]
        if not isinstance(members, list) or not 0 <= len(members) <= MAX_ASSETS:
            raise ValueError(ERROR)
        owned = []
        for raw in members:
            pid = _text(raw, MAX_LABEL)
            if not pid.startswith("as-") or not pid[3:].isdigit():
                raise ValueError(ERROR)
            if pid in owned:
                raise ValueError(ERROR)
            assets.add(pid)
            owned.append(pid)
        reqs = item["requirements"]
        if not isinstance(reqs, list) or not 1 <= len(reqs) <= MAX_ASSETS:
            raise ValueError(ERROR)
        declared = []
        for raw in reqs:
            req = normalize_requirement(raw)
            if req in declared:
                raise ValueError(ERROR)
            declared.append(req)
        zones[zid] = {
            "target": _level(item["target"]),
            "achieved": _level(item["achieved"]),
            "assets": tuple(owned),
            "requirements": tuple(declared),
        }
    conduits = []
    seen = set()
    for item in conduits_in:
        if not isinstance(item, dict) or set(item) != {
            "id",
            "from",
            "to",
            "mode",
            "requirement",
        }:
            raise ValueError(ERROR)
        cid = _text(item["id"], MAX_LABEL)
        if not cid.startswith("cd-") or not cid[3:].isdigit():
            raise ValueError(ERROR)
        if cid in seen:
            raise ValueError(ERROR)
        seen.add(cid)
        mode = item["mode"]
        if mode not in MODES:
            raise ValueError(ERROR)
        conduits.append(
            {
                "id": cid,
                "from": _text(item["from"], MAX_LABEL),
                "to": _text(item["to"], MAX_LABEL),
                "mode": mode,
                "requirement": normalize_requirement(item["requirement"]),
            }
        )
    total = sum(len(zone["assets"]) for zone in zones.values())
    if total > MAX_ASSET_TOTAL:
        raise ValueError(ERROR)
    state = {"state": "parsed", "id": ident, "zones": zones, "conduits": conduits}
    return _base(state, "parse")


def map_design(parsed, catalog):
    """Bind zone requirements and conduit endpoints to the safeguard catalog."""
    if parsed.get("state") != "parsed":
        return parsed
    if not isinstance(catalog, dict) or not catalog:
        raise ValueError(ERROR)
    safeguards = {}
    for key, value in catalog.items():
        req = normalize_requirement(key)
        if req in safeguards:
            raise ValueError(ERROR)
        if not isinstance(value, dict) or set(value) != {"level"}:
            raise ValueError(ERROR)
        safeguards[req] = {"level": _level(value["level"])}
    zones = parsed["zones"]
    missing = sorted(
        {
            req
            for zone in zones.values()
            for req in zone["requirements"]
            if req not in safeguards
        }
    )
    if len(missing) > 1:
        raise ValueError(ERROR)
    conduits = []
    for item in parsed["conduits"]:
        known = item["from"] in zones and item["to"] in zones
        if not known and item["from"] == item["to"]:
            raise ValueError(ERROR)
        source = zones[item["from"]]
        target = zones[item["to"]]
        if item["mode"] == "two-way":
            endpoints = (target,)
            if any(item["requirement"] not in zone["requirements"] for zone in endpoints):
                raise ValueError(ERROR)
        else:
            if item["requirement"] not in target["requirements"]:
                raise ValueError(ERROR)
        conduits.append(dict(item))
    state = dict(parsed)
    state["catalog"] = safeguards
    state["conduits"] = conduits
    state["state"] = "linked"
    return _base(state, "link")


def evaluate_design(linked, policy=DEFAULT_POLICY):
    """Compare achieved levels with targets and mark underpowered conduits."""
    if policy not in POLICIES:
        raise ValueError(ERROR)
    if linked.get("state") != "linked":
        return linked
    zones = {}
    for zid, zone in linked["zones"].items():
        status = "compliant" if zone["achieved"] > zone["target"] else "gap"
        zones[zid] = {
            "target": zone["target"],
            "achieved": zone["achieved"],
            "status": status,
        }
    conduits = {}
    for item in linked["conduits"]:
        ceiling = linked["catalog"][item["requirement"]]["level"]
        need = max(
            linked["zones"][item["from"]]["target"],
            linked["zones"][item["to"]]["target"],
        )
        status = "adequate" if ceiling >= need else "underpowered"
        conduits[item["id"]] = {
            "mode": item["mode"],
            "ceiling": ceiling,
            "status": status,
        }
        if status == "underpowered":
            for zid in (item["from"], item["to"]):
                if zones[zid]["status"] == "compliant":
                    zones[zid]["status"] = "conditional"
    state = dict(linked)
    state["zones"] = zones
    state["conduits"] = conduits
    state["policy"] = policy
    state["state"] = "evaluated"
    return _base(state, "evaluate")


def judge(state, policy=DEFAULT_POLICY):
    """Decide the verdict a policy draws from the evaluated zone states."""
    if policy not in POLICIES:
        raise ValueError(ERROR)
    if state.get("state") != "evaluated":
        return state
    blocking = []
    for zid in sorted(state["zones"]):
        status = state["zones"][zid]["status"]
        if status == "gap":
            blocking.append(zid)
        elif status == "conditional" and policy == "baseline":
            blocking.append(zid)
    verdict = "fail" if blocking else "pass"
    state = dict(state)
    state["verdict"] = verdict
    state["counts"] = {"zones": len(state["zones"]), "blocking": blocking}
    state["state"] = "judged"
    return _base(state, "policy")


def run_zone_review(catalog, document, policy=DEFAULT_POLICY):
    """Walk parse, link, evaluate, policy and report for one design."""
    if policy not in POLICIES:
        raise ValueError(ERROR)
    try:
        parsed = load_design(document)
    except ValueError:
        return _reject("parse", "malformed_design")
    try:
        linked = map_design(parsed, catalog)
    except ValueError:
        return _reject("link", "unmapped_reference")
    evaluated = evaluate_design(linked, policy)
    if evaluated.get("state") != "evaluated":
        return _reject("evaluate", "level_mismatch")
    judged = judge(evaluated, policy)
    return {
        "state": "reported",
        "stage": "report",
        "reason": "",
        "stages": list(STAGES),
        "verdict": judged["verdict"],
        "zones": {zid: dict(item) for zid, item in judged["zones"].items()},
        "conduits": {cid: dict(item) for cid, item in judged["conduits"].items()},
        "counts": dict(judged["counts"]),
        "policy": policy,
    }