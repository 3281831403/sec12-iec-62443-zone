"""Spec-level regression tests for the sec12 IEC 62443 zone review.

These complement ``test_public.py`` and pin down every clause of the review
contract: identifier grammars, requirement folding, indexing rules, level
boundaries, conduit capacity downgrades, policy gating and the staged
rejection envelope (including order independence and determinism).
"""

from __future__ import annotations

import copy
import random

import pytest

from iec62443 import (
    STAGES,
    evaluate_design,
    judge,
    load_design,
    map_design,
    normalize_requirement,
    run_zone_review,
)

CATALOG = {"sr.1.1": {"level": 3}, "sr.2.1": {"level": 2}, "SR-3.2": {"level": 4}}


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


# ---------------------------------------------------------------- folding

@pytest.mark.parametrize(
    "raw,canonical",
    [
        ("SR 1.1", "sr.1.1"),
        ("  Sr_1-1  ", "sr.1.1"),
        ("sr (1)/1", "sr.1.1"),
        ("SR-1.1", "sr.1.1"),
        ("SR_1_1", "sr.1.1"),
        ("sr.1.1", "sr.1.1"),
        ("Sr(1)/1", "sr.1.1"),
        ("///sr///1///1///", "sr.1.1"),
        ("-sr.1.1-", "sr.1.1"),
        ("sr..1..1", "sr.1.1"),
        ("SR-3.2", "sr.3.2"),
    ],
)
def test_requirement_folding_matrix(raw, canonical):
    assert normalize_requirement(raw) == canonical


@pytest.mark.parametrize("raw", ["sr 1.1 $", "s" * 25, "", "   ", "sr@1", "sr#1",
                                 "sr 1\n1", "sr.一.1", 123, None, ["sr.1.1"]])
def test_requirement_folding_rejects_unrecognisable(raw):
    with pytest.raises(ValueError):
        normalize_requirement(raw)


def test_requirement_folded_length_boundary():
    assert normalize_requirement("s" * 24) == "s" * 24
    with pytest.raises(ValueError):
        normalize_requirement("a" * 12 + "." + "b" * 12)


# ---------------------------------------------------------------- parsing

@pytest.mark.parametrize("zid", ["zone-1", "zn", "zn-", "zn-a", "zn-1a", "ZN-1", "zn-1-2"])
def test_zone_id_grammar(zid):
    doc = design()
    doc["zones"][0]["id"] = zid
    with pytest.raises(ValueError):
        load_design(doc)


@pytest.mark.parametrize("pid", ["asset-1", "as", "as-", "as-a", "AS-1", "as-1-2"])
def test_asset_id_grammar(pid):
    doc = design()
    doc["zones"][0]["assets"] = [pid]
    with pytest.raises(ValueError):
        load_design(doc)


@pytest.mark.parametrize("cid", ["conduit-1", "cd", "cd-", "cd-a", "CD-1", "cd-1-2"])
def test_conduit_id_grammar(cid):
    doc = design()
    doc["conduits"][0]["id"] = cid
    with pytest.raises(ValueError):
        load_design(doc)


def test_duplicate_zone_id_is_mixed_coding():
    doc = design()
    doc["zones"].append({"id": "zn-2", "target": 1, "achieved": 1,
                         "assets": ["as-7"], "requirements": ["sr.2.1"]})
    with pytest.raises(ValueError):
        load_design(doc)


def test_duplicate_conduit_id_rejected():
    doc = design()
    doc["conduits"].append(dict(doc["conduits"][0]))
    with pytest.raises(ValueError):
        load_design(doc)


def test_asset_cannot_belong_to_two_zones():
    doc = design()
    doc["zones"][1]["assets"] = ["as-1"]
    with pytest.raises(ValueError):
        load_design(doc)


def test_asset_duplicated_inside_one_zone_rejected():
    doc = design()
    doc["zones"][0]["assets"] = ["as-1", "as-1"]
    with pytest.raises(ValueError):
        load_design(doc)


def test_empty_asset_slot_rejected():
    doc = design()
    doc["zones"][0]["assets"] = []
    with pytest.raises(ValueError):
        load_design(doc)


def test_duplicate_folded_requirement_in_zone_rejected():
    doc = design()
    doc["zones"][0]["requirements"] = ["SR 1.1", "sr.1.1"]
    with pytest.raises(ValueError):
        load_design(doc)


@pytest.mark.parametrize("bad_level", [0, 5, True, False, "3", 3.0, None])
def test_level_must_be_integer_1_to_4(bad_level):
    doc = design()
    doc["zones"][0]["target"] = bad_level
    with pytest.raises(ValueError):
        load_design(doc)


def test_parse_does_not_mutate_input_and_is_deterministic():
    doc = design()
    before = copy.deepcopy(doc)
    first = load_design(doc)
    second = load_design(copy.deepcopy(doc))
    assert doc == before
    assert first == second
    assert first["stages"] == ["parse"]


# ---------------------------------------------------------------- indexing

def test_single_uncatalogued_requirement_rejected():
    doc = design()
    doc["zones"][1]["requirements"] = ["sr.1.1", "sr.9.9"]
    with pytest.raises(ValueError):
        linked(doc)


@pytest.mark.parametrize("endpoint,value", [("to", "zn-9"), ("from", "zn-9")])
def test_conduit_endpoint_must_be_registered(endpoint, value):
    doc = design()
    doc["conduits"][0][endpoint] = value
    with pytest.raises(ValueError):
        linked(doc)


def test_self_conduit_rejected():
    doc = design()
    doc["conduits"][0]["to"] = "zn-1"
    with pytest.raises(ValueError):
        linked(doc)


def test_one_way_requires_requirement_only_at_receiver():
    doc = design()
    doc["conduits"][0]["requirement"] = "sr.2.1"  # only zn-2 (the "to" end) declares it
    assert linked(doc)["state"] == "linked"

    reversed_doc = design()
    reversed_doc["conduits"][0] = {
        "id": "cd-1", "from": "zn-2", "to": "zn-1",
        "mode": "one-way", "requirement": "sr.2.1",
    }
    with pytest.raises(ValueError):
        linked(reversed_doc)


def test_two_way_requires_requirement_at_both_ends():
    def build(req, first_reqs, second_reqs):
        doc = design()
        doc["zones"][0]["requirements"] = first_reqs
        doc["zones"][1]["requirements"] = second_reqs
        doc["conduits"][0] = {"id": "cd-1", "from": "zn-1", "to": "zn-2",
                              "mode": "two-way", "requirement": req}
        return doc

    assert linked(build("sr.1.1", ["sr.1.1"], ["sr.1.1", "sr.2.1"]))["state"] == "linked"
    with pytest.raises(ValueError):  # only target declares
        linked(build("sr.2.1", ["sr.1.1"], ["sr.1.1", "sr.2.1"]))
    with pytest.raises(ValueError):  # only source declares
        linked(build("sr.2.1", ["sr.2.1"], ["sr.1.1"]))
    with pytest.raises(ValueError):  # neither declares
        linked(build("sr.2.1", ["sr.1.1"], ["sr.1.1"]))


def test_catalog_folded_duplicate_rejected():
    catalog = dict(CATALOG)
    catalog["SR.1.1"] = {"level": 2}
    with pytest.raises(ValueError):
        map_design(load_design(design()), catalog)


# ---------------------------------------------------------------- evaluation

def test_equality_of_target_and_achieved_is_compliant():
    for level in (1, 2, 3, 4):
        doc = design()
        doc["conduits"] = []
        doc["zones"][0]["target"] = level
        doc["zones"][0]["achieved"] = level
        result = evaluate_design(linked(doc))
        assert result["zones"]["zn-1"]["status"] == "compliant"


def test_conduit_capacity_uses_max_endpoint_target_and_downgrades():
    doc = design()
    doc["conduits"][0]["requirement"] = "sr.2.1"  # ceiling 2; targets 3 and 2 -> need 3
    result = evaluate_design(linked(doc))
    assert result["conduits"]["cd-1"]["ceiling"] == 2
    assert result["conduits"]["cd-1"]["status"] == "underpowered"
    assert result["zones"]["zn-1"]["status"] == "conditional"
    assert result["zones"]["zn-2"]["status"] == "conditional"


def test_gap_zone_is_not_downgraded_by_underpowered_pipe():
    doc = design()
    doc["conduits"][0]["requirement"] = "sr.2.1"
    doc["zones"][0]["achieved"] = 1  # target 3 -> gap
    result = evaluate_design(linked(doc))
    assert result["zones"]["zn-1"]["status"] == "gap"
    assert result["zones"]["zn-2"]["status"] == "conditional"


def test_capacity_equality_is_adequate():
    doc = design()
    doc["zones"][1]["target"] = 3
    doc["zones"][1]["achieved"] = 3
    result = evaluate_design(linked(doc))  # sr.1.1 ceiling 3, need max(3, 3) = 3
    assert result["conduits"]["cd-1"]["status"] == "adequate"
    assert all(z["status"] == "compliant" for z in result["zones"].values())


# ---------------------------------------------------------------- judgment

def test_gap_blocks_under_both_policies():
    doc = design()
    doc["zones"][0]["achieved"] = 2
    evaluated = evaluate_design(linked(doc))
    assert judge(evaluated, "strict")["verdict"] == "fail"
    assert judge(evaluated, "baseline")["verdict"] == "fail"
    assert judge(evaluated, "baseline")["counts"]["blocking"] == ["zn-1"]


def test_conditional_policy_gate_is_inverted_correctly():
    doc = design()
    doc["conduits"][0]["requirement"] = "sr.2.1"
    evaluated = evaluate_design(linked(doc))
    strict = judge(evaluated, "strict")
    baseline = judge(evaluated, "baseline")
    assert strict["verdict"] == "fail"
    assert strict["counts"]["blocking"] == ["zn-1", "zn-2"]
    assert baseline["verdict"] == "pass"
    assert baseline["counts"]["blocking"] == []


# ---------------------------------------------------------------- end-to-end

def test_reported_success_envelope():
    result = run_zone_review(CATALOG, design())
    assert result["state"] == "reported"
    assert result["stage"] == "report"
    assert result["reason"] == ""
    assert result["stages"] == list(STAGES)
    assert result["verdict"] == "pass"
    assert result["policy"] == "strict"
    assert list(result["zones"]) == ["zn-1", "zn-2"]


@pytest.mark.parametrize(
    "mutate,stage,reason,stages",
    [
        (lambda d: d["zones"].append({"id": "zn-2", "target": 1, "achieved": 1,
                                      "assets": ["as-9"], "requirements": ["sr.2.1"]}),
         "parse", "malformed_design", ["parse"]),
        (lambda d: d["zones"][0]["assets"].append("as-2"),
         "parse", "malformed_design", ["parse"]),
        (lambda d: d["conduits"][0].update(to="zn-9"),
         "link", "unmapped_reference", ["parse", "link"]),
        (lambda d: d["conduits"][0].update(to="zn-1"),
         "link", "unmapped_reference", ["parse", "link"]),
        (lambda d: d["zones"][1]["requirements"].append("sr.9.9"),
         "link", "unmapped_reference", ["parse", "link"]),
        (lambda d: d["conduits"][0].update(mode="two-way", requirement="sr.2.1"),
         "link", "unmapped_reference", ["parse", "link"]),
    ],
)
def test_rejection_stops_at_stage_with_undetermined_empty_table(mutate, stage, reason, stages):
    doc = design()
    mutate(doc)
    result = run_zone_review(CATALOG, doc)
    assert result == {
        "state": "rejected",
        "stage": stage,
        "reason": reason,
        "stages": stages,
        "verdict": "undetermined",
        "zones": {},
        "conduits": {},
        "counts": {"zones": 0, "blocking": []},
    }
    # Repeated review of the same refused design is identical.
    assert run_zone_review(CATALOG, doc) == result


def test_review_is_order_independent_and_repeatable():
    def shuffled(doc, seed):
        rng = random.Random(seed)
        out = copy.deepcopy(doc)
        rng.shuffle(out["zones"])
        rng.shuffle(out["conduits"])
        return out

    weak = design()
    weak["conduits"][0]["requirement"] = "sr.2.1"
    for policy in ("strict", "baseline"):
        expected = run_zone_review(CATALOG, weak, policy)
        for seed in range(25):
            assert run_zone_review(CATALOG, shuffled(weak, seed), policy) == expected
        assert run_zone_review(CATALOG, copy.deepcopy(weak), policy) == expected


def test_run_does_not_mutate_input():
    doc = design()
    before = copy.deepcopy(doc)
    run_zone_review(CATALOG, doc)
    assert doc == before


def test_invalid_policy_raises():
    with pytest.raises(ValueError):
        run_zone_review(CATALOG, design(), "lenient")
