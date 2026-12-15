"""Tests for pure VoiceProfile lineage graph operations."""
from __future__ import annotations

import copy

import pytest

from oneclick_cover.voice_lineage import (
    VoiceLineageError,
    find_duplicate_profiles,
    validate_lineage,
)
from test_voice_profiles import make_profile


def profile(profile_id: str, parent: str | None = None) -> dict:
    result = make_profile()
    result["profile_id"] = profile_id
    result["derived_from_profile_id"] = parent
    return result


def test_lineage_returns_parent_before_child_independent_of_input_order():
    root = profile("vp_root")
    child = profile("vp_child", "vp_root")
    grandchild = profile("vp_grandchild", "vp_child")

    assert validate_lineage([grandchild, child, root]) == (
        "vp_root",
        "vp_child",
        "vp_grandchild",
    )


def test_lineage_order_is_deterministic_for_independent_roots():
    profiles = [profile("vp_z"), profile("vp_b"), profile("vp_a")]
    assert validate_lineage(profiles) == ("vp_a", "vp_b", "vp_z")
    assert validate_lineage(reversed(profiles)) == ("vp_a", "vp_b", "vp_z")


def test_lineage_allows_external_parent_for_partial_or_erased_ancestor():
    child = profile("vp_child", "vp_erased_ancestor")
    assert validate_lineage([child]) == ("vp_child",)


def test_lineage_rejects_direct_and_indirect_cycles():
    with pytest.raises(VoiceLineageError, match="itself"):
        validate_lineage([profile("vp_a", "vp_a")])

    with pytest.raises(VoiceLineageError, match="cycle"):
        validate_lineage([
            profile("vp_a", "vp_b"),
            profile("vp_b", "vp_c"),
            profile("vp_c", "vp_a"),
        ])


def test_lineage_rejects_duplicate_profile_ids():
    with pytest.raises(VoiceLineageError, match="Duplicate profile_id"):
        validate_lineage([profile("vp_same"), profile("vp_same")])


def test_duplicate_profiles_are_reported_as_stable_groups_without_mutation():
    first = profile("vp_z")
    second = profile("vp_a")
    before = copy.deepcopy([first, second])

    groups = find_duplicate_profiles([first, second])

    assert groups == (("vp_a", "vp_z"),)
    assert [first, second] == before


def test_duplicate_identity_requires_same_artifacts_engine_and_consent_statement():
    first = profile("vp_a")
    second = profile("vp_b")
    third = profile("vp_c")
    third["consent"]["statement_sha256"] = "b" * 64

    assert find_duplicate_profiles([first, second, third]) == (("vp_a", "vp_b"),)


def test_duplicate_identity_groups_and_profile_order_are_deterministic():
    first = profile("vp_z")
    second = profile("vp_b")
    third = profile("vp_a")
    fourth = profile("vp_c")
    assert find_duplicate_profiles([first, second, third, fourth]) == (
        ("vp_a", "vp_b", "vp_c", "vp_z"),
    )


def test_duplicate_detection_rejects_missing_identity_material():
    candidate = profile("vp_candidate")
    candidate["consent"]["statement_sha256"] = None
    with pytest.raises(VoiceLineageError, match="consent statement"):
        find_duplicate_profiles([candidate])
