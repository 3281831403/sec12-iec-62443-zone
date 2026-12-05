"""IEC 62443 zone and conduit design review with staged verdicts.

The review walks five stages in order:

``parse`` -> ``link`` -> ``evaluate`` -> ``policy`` -> ``report``.

A refusal at any stage stops the pipeline at that stage and returns an
undetermined verdict with an empty zone table.  All results are deterministic
and independent of the order in which zones and conduits are written.
"""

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
# Every one of these characters is a hierarchy separator when folding a
# requirement identifier into its lowercase dotted canonical form.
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


def _prefixed_id(value, prefix):
    """Validate a fixed-prefix identifier: ``prefix`` followed by digits."""
    if not value.startswith(prefix):
        raise ValueError(ERROR)
    number = value[len(prefix):]
    if not number or not number.isdigit():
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
    """Fold one requirement identifier into the lowercase dotted form.

    Uppercase letters are lower-cased; spaces, parentheses, slashes, dashes,
    dots and underscores all act as hierarchy separators and collapse into a
    single dot.  Anything else (including non-ASCII characters) is
    unrecognisable and raises ``ValueError``.
    """
    if not isinstance(value, str):
        raise ValueError(ERROR)
    segments = []
    current = []
    for char in value.strip():
        if "a" <= char <= "z" or "A" <= char <= "Z" or "0" <= char <= "9":
            current.append(char.lower())
        elif char in SEPARATORS:
            if current:
                segments.append("".join(current))
                current = []
        else:
            raise ValueError(ERROR)
    if current:
        segments.append("".join(current))
    folded = ".".join(segments)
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
        _prefixed_id(zid, "zn-")
        # A repeated zone number is mixed coding and is refused on the spot.
        if zid in zones:
            raise ValueError(ERROR)
        members = item["assets"]
        if not isinstance(members, list) or not 1 <= len(members) <= MAX_ASSETS:
            raise ValueError(ERROR)
        owned = []
        for raw in members:
            pid = _text(raw, MAX_LABEL)
            _prefixed_id(pid, "as-")
            # The same asset may never be attached to two zones (nor listed
            # twice inside one zone).
            if pid in owned or pid in assets:
                raise ValueError(ERROR)
            owned.append(pid)
            assets.add(pid)
        reqs = item["requirements"]
        if not isinstance(reqs, list) or not 1 <= len(reqs) <= MAX_ASSETS:
            raise ValueError(ERROR)
        declared = []
        for raw in reqs:
            req = normalize_requirement(raw)
            # Two writings that fold to the same canonical requirement in one
            # zone are the same number repeated under mixed coding.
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
        _prefixed_id(cid, "cd-")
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
        # Two catalog writings folding to one canonical id conflict.
        if req in safeguards:
            raise ValueError(ERROR)
        if not isinstance(value, dict) or set(value) != {"level"}:
            raise ValueError(ERROR)
        safeguards[req] = {"level": _level(value["level"])}
    zones = parsed["zones"]
    missing = {
        req
        for zone in zones.values()
        for req in zone["requirements"]
        if req not in safeguards
    }
    # Every requirement declared by any zone must have a catalog entry.
    if missing:
        raise ValueError(ERROR)
    conduits = []
    for item in parsed["conduits"]:
        source_id = item["from"]
        target_id = item["to"]
        # Both ends must be registered zones and the ends must be distinct.
        if source_id not in zones or target_id not in zones or source_id == target_id:
            raise ValueError(ERROR)
        source = zones[source_id]
        target = zones[target_id]
        if item["mode"] == "two-way":
            # A bidirectional conduit carries a requirement that both endpoint
            # zones must declare.
            if (
                item["requirement"] not in source["requirements"]
                or item["requirement"] not in target["requirements"]
            ):
                raise ValueError(ERROR)
        else:
            # A one-way conduit only needs the requirement at the receiver.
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
    for zid in sorted(linked["zones"]):
        zone = linked["zones"][zid]
        # Equality of target and achieved is already compliant.
        status = "compliant" if zone["achieved"] >= zone["target"] else "gap"
        zones[zid] = {
            "target": zone["target"],
            "achieved": zone["achieved"],
            "status": status,
        }
    conduits = {}
    for item in sorted(linked["conduits"], key=lambda conduit: conduit["id"]):
        ceiling = linked["catalog"][item["requirement"]]["level"]
        # The conduit must support the larger target level of its two ends.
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
            # Only zones that already meet their target are downgraded to
            # conditional; zones already in gap stay in gap.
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
            # A level gap blocks under every policy.
            blocking.append(zid)
        elif status == "conditional" and policy == "strict":
            # Strict review counts conditional (conditionally passed) zones
            # as blocking; the baseline policy may release them.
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
        # Emit mappings in canonical id order so the report never depends on
        # the order in which the design listed its zones and conduits.
        "zones": {zid: dict(judged["zones"][zid]) for zid in sorted(judged["zones"])},
        "conduits": {
            cid: dict(judged["conduits"][cid]) for cid in sorted(judged["conduits"])
        },
        "counts": dict(judged["counts"]),
        "policy": policy,
    }
