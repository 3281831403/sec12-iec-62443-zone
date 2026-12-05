"""Public smoke tests for IEC 62443 zone and conduit review."""

from __future__ import annotations

import pytest

from iec62443 import (
    DEFAULT_POLICY,
    STAGES,
    evaluate_design,
    judge,
    load_design,
    map_design,
    normalize_requirement,
    profile,
    run_zone_review,
)

CATALOG = {"sr.1.1": {"level": 3}, "sr.2.1": {"level": 2}}


def design():
    return {
        "id": "zd-1",
        "zones": [
            {
                "id": "zn-1",
                "target": 3,
                "achieved": 3,
                "assets": ["as-1"],
                "requirements": ["sr.1.1"],
            },
            {
                "id": "zn-2",
                "target": 2,
                "achieved": 2,
                "assets": ["as-2"],
                "requirements": ["sr.1.1", "sr.2.1"],
            },
        ],
        "conduits": [
            {
                "id": "cd-1",
                "from": "zn-1",
                "to": "zn-2",
                "mode": "one-way",
                "requirement": "sr.1.1",
            }
        ],
    }


def linked(document, catalog=CATALOG):
    return map_design(load_design(document), catalog)


def evaluated(document, policy="strict", catalog=CATALOG):
    return evaluate_design(linked(document, catalog), policy)


def test_profile_and_requirement_folding():
    front = profile()
    assert front["policy"] == DEFAULT_POLICY and front["strict"] is True
    assert front["stages"] == list(STAGES)
    assert front["max_zones"] == 8 and front["max_conduits"] == 8
    assert front["levels"] == [1, 2, 3, 4]
    assert profile("baseline")["strict"] is False
    assert normalize_requirement("SR 1.1") == "sr.1.1"
    assert normalize_requirement("  Sr_1-1  ") == "sr.1.1"
    assert normalize_requirement("sr (1)/1") == "sr.1.1"
    with pytest.raises(ValueError):
        normalize_requirement("sr 1.1 $")
    with pytest.raises(ValueError):
        normalize_requirement("s" * 25)
    with pytest.raises(ValueError):
        profile("lenient")


def test_parsing_refuses_repeated_and_empty_slots():
    doubled = design()
    doubled["zones"].append(
        {
            "id": "zn-2",
            "target": 1,
            "achieved": 1,
            "assets": ["as-7"],
            "requirements": ["sr.2.1"],
        }
    )
    with pytest.raises(ValueError):
        load_design(doubled)
    shared = design()
    shared["zones"][1]["assets"] = ["as-1"]
    with pytest.raises(ValueError):
        load_design(shared)
    hollow = design()
    hollow["zones"][0]["assets"] = []
    with pytest.raises(ValueError):
        load_design(hollow)
    assert load_design(design())["stages"] == ["parse"]


def test_linking_refuses_unknown_or_self_conduits():
    dangling = design()
    dangling["conduits"][0]["to"] = "zn-9"
    with pytest.raises(ValueError):
        linked(dangling)
    loop = design()
    loop["conduits"][0]["to"] = "zn-1"
    with pytest.raises(ValueError):
        linked(loop)
    uncatalogued = design()
    uncatalogued["zones"][1]["requirements"] = ["sr.1.1", "sr.9.9"]
    with pytest.raises(ValueError):
        linked(uncatalogued)


def test_zone_level_edges_and_conduit_capacity():
    edge = evaluated(design())
    assert edge["zones"]["zn-1"]["status"] == "compliant"
    assert edge["conduits"]["cd-1"]["status"] == "adequate"
    assert edge["conduits"]["cd-1"]["ceiling"] == 3
    assert edge["stages"] == ["parse", "link", "evaluate"]
    below = design()
    below["zones"][0]["achieved"] = 2
    under = evaluated(below)
    assert under["zones"]["zn-1"]["status"] == "gap"
    assert judge(under)["verdict"] == "fail"


def test_policy_gate_counts_conditional_zones():
    weak = design()
    weak["conduits"][0]["requirement"] = "sr.2.1"
    strict = run_zone_review(CATALOG, weak)
    assert strict["state"] == "reported"
    assert strict["zones"]["zn-1"]["status"] == "conditional"
    assert strict["verdict"] == "fail"
    assert strict["counts"]["blocking"] == ["zn-1", "zn-2"]
    baseline = run_zone_review(CATALOG, weak, "baseline")
    assert baseline["verdict"] == "pass"
    assert baseline["policy"] == "baseline"