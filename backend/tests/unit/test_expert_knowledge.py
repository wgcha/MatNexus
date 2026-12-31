"""재료 지식 — matfit 사본을 SI 로 감싼 것(ADR 0111)."""

from __future__ import annotations

import hashlib

import pytest

from matcore.expert import knowledge

#: 전문가가 읽는 matfit 파일. 원본(커밋 `SOURCE_COMMIT`)에서 고치지 않았는지 본다.
FILES = (
    "domain/cohesive.py",
    "domain/hardening.py",
    "domain/hashing.py",
    "domain/knowledge/catalog.py",
    "domain/knowledge/matching.py",
    "domain/knowledge/plausibility.py",
    "domain/materials.py",
    "domain/units.py",
    "plugins/materials/plastic_erosion.py",
    "resources/knowledge/catalog.yaml",
    "resources/knowledge/sources.yaml",
)
DIGEST = "14ba58d28cc6ae9490040f090022ec3b5bd15359c68908a66730bdc05e119292"


def test_vendored_files_are_the_original() -> None:
    digest = hashlib.sha256()
    for name in FILES:
        raw = (knowledge.VENDOR / "ap_pkg_matfit" / name).read_bytes()
        digest.update(raw.replace(b"\r\n", b"\n"))
    assert digest.hexdigest() == DIGEST, "사본을 고치지 말고 matfit 에서 고쳐 다시 가져온다"


def test_names_find_the_family_and_values_come_in_si() -> None:
    advice = knowledge.advise(["SUS304"])
    assert advice.family_id == "metal.stainless_steel"
    assert advice.confidence == "high"
    assert advice.starts["static_e"].typical == pytest.approx(193e9)
    assert advice.starts["rho"].typical == pytest.approx(7900)
    assert advice.starts["static_e"].sources
    assert advice.starts["etan"].estimate


def test_impossible_value_is_flagged_and_normal_value_is_not() -> None:
    bad = knowledge.advise(["SUS304"], {"static_e": 1.4e12})
    assert bad.unphysical and bad.warnings
    good = knowledge.advise(["SUS304"], {"static_e": 195e9})
    assert not good.unphysical and not good.warnings


def test_unknown_name_gives_nothing_instead_of_a_guess() -> None:
    advice = knowledge.advise(["정체불명"])
    assert advice.family_id == "" and not advice.starts


def test_unknown_parameter_is_refused() -> None:
    with pytest.raises(knowledge.KnowledgeError):
        knowledge.advise(["SUS304"], {"없는계수": 1.0})
