"""Review packets bind exact inactive records without granting activation."""

from copy import deepcopy

import pytest

from catalogue_review import packet, packets, template, validate_review


def test_packets_are_deterministic_and_inactive():
    entries = packets()
    assert entries == packets()
    assert len(entries) == 8
    assert len({entry["packet_sha256"] for entry in entries}) == 8
    assert sum(entry["record"]["stage"] == "candidate" for entry in entries) == 6
    assert sum(entry["record"]["stage"] == "quarantined" for entry in entries) == 2
    for entry in entries:
        assert not entry["eligible_for_assignment"]
        assert not entry["independent_review_complete"]
        assert not entry["activation_authorized"]


def test_completed_form_is_not_an_approval():
    item = packets()[0]
    review = template(item)
    review["reviewer"] = "reviewer-example"
    assert not validate_review(review, item)["all_checks_marked_pass"]
    for check in review["checks"].values():
        check.update(decision="pass", evidence="Example evidence reference")
    result = validate_review(review, item)
    assert result["all_checks_marked_pass"]
    assert not result["reviewer_identity_verified"]
    assert not result["evidence_independently_verified"]
    assert not result["activation_authorized"]
    assert not result["eligible_for_assignment"]


def test_changed_statement_invalidates_review():
    original = packets()[0]
    review = template(original)
    review["reviewer"] = "reviewer-example"
    changed = deepcopy(original["record"])
    changed["statement"] = "False"
    current = packet(changed, original["required_gates"])
    assert current["packet_sha256"] != original["packet_sha256"]
    with pytest.raises(ValueError, match="stale"):
        validate_review(review, current)


@pytest.mark.parametrize("mutation", ["missing", "extra", "blank", "bad_decision", "reviewer"])
def test_incomplete_or_invalid_review_structure(mutation):
    item = packets()[0]
    review = template(item)
    review["reviewer"] = "reviewer-example"
    first = item["required_gates"][0]
    if mutation == "missing":
        review["checks"].pop(first)
    elif mutation == "extra":
        review["activation_authorized"] = True
    elif mutation == "blank":
        review["checks"][first]["decision"] = "pass"
    elif mutation == "bad_decision":
        review["checks"][first]["decision"] = "approved"
    else:
        review["reviewer"] = " "
    with pytest.raises(ValueError):
        validate_review(review, item)
