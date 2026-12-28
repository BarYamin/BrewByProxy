"""Unit tests for packaging/prune-beta-releases.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT_PATH = Path(__file__).resolve().parents[1] / "packaging" / "prune-beta-releases.py"
_SPEC = importlib.util.spec_from_file_location("prune_beta_releases", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

select_releases_to_prune = _MOD.select_releases_to_prune


def _rel(tag: str, *, pre: bool = False, draft: bool = False) -> dict:
    return {"tagName": tag, "isPrerelease": pre, "isDraft": draft}


def test_stable_release_prunes_matching_and_older_betas_only():
    releases = [
        _rel("v2.1.0-beta.1", pre=True),
        _rel("v2.0.3", pre=False),
        _rel("v2.0.3-beta.3", pre=True),
        _rel("v2.0.3-beta.2", pre=True),
        _rel("v2.0.3-beta.1", pre=True),
        _rel("v2.0.2", pre=False),
        _rel("v2.0.1-beta.1", pre=True),
        _rel("v2.0.3-beta.99", pre=True, draft=True),
    ]
    pruned = select_releases_to_prune(releases, "v2.0.3", is_prerelease=False)
    assert pruned == [
        "v2.0.3-beta.3",
        "v2.0.3-beta.2",
        "v2.0.3-beta.1",
        "v2.0.1-beta.1",
    ]


def test_beta_release_keeps_latest_two_betas_in_cycle():
    releases = [
        _rel("v2.0.3-beta.4", pre=True),
        _rel("v2.0.3-beta.3", pre=True),
        _rel("v2.0.3-beta.2", pre=True),
        _rel("v2.0.3-beta.1", pre=True),
        _rel("v2.0.2", pre=False),
        _rel("v2.0.2-beta.1", pre=True),
    ]
    pruned = select_releases_to_prune(releases, "v2.0.3-beta.4", is_prerelease=True, keep_betas=2)
    assert pruned == ["v2.0.3-beta.2", "v2.0.3-beta.1"]


def test_beta_release_handles_double_digit_beta_numbers():
    releases = [
        _rel("v2.0.3-beta.10", pre=True),
        _rel("v2.0.3-beta.9", pre=True),
        _rel("v2.0.3-beta.8", pre=True),
        _rel("v2.0.3-beta.2", pre=True),
    ]
    pruned = select_releases_to_prune(releases, "v2.0.3-beta.10", is_prerelease=True, keep_betas=2)
    assert pruned == ["v2.0.3-beta.8", "v2.0.3-beta.2"]


def test_never_prunes_current_tag_or_invalid_tags():
    releases = [
        _rel("v2.0.3-beta.1", pre=True),
        _rel("v2.0.3-beta.2", pre=True),
        _rel("nightly", pre=True),
    ]
    assert select_releases_to_prune(releases, "v2.0.3-beta.2", is_prerelease=True, keep_betas=2) == []
    assert select_releases_to_prune(releases, "not-a-tag", is_prerelease=False) == []
