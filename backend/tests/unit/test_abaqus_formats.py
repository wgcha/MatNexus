"""일반 모드가 권하는 Abaqus 형식이 전부 들어갈 꼴이고, 빠진 것을 알아채는가(ADR 0100)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import abaqus_mock as mock
import pytest
from test_mechanical_formats import _keys, _texts

from app.modules.fitting.plugin_routes import ABAQUS_DIR

SPEC = importlib.util.spec_from_file_location(
    "matnexus_abaqus_core", ABAQUS_DIR / "matnexus_core.py"
)
assert SPEC is not None and SPEC.loader is not None
core: Any = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(core)


def _read(tmp_path: Path, text: str, drop: set[str]) -> Any:
    path = tmp_path / "material.inp"
    path.write_bytes(core.snippet(text, "Steel", "MatNexus").encode("ascii"))
    mdb = mock.Mdb()
    mdb.drop = drop
    (made,) = mdb.ModelFromInputFile("x", str(path)).materials.values()
    return made


@pytest.mark.parametrize("key", _keys("abaqus"))
def test_형식마다_그대로_들어가고_하나라도_빠지면_안다(key: str, tmp_path: Path) -> None:
    texts = _texts(key)
    assert texts, "이 형식을 내는 카드가 시험에 없다"
    for text in texts:
        assert core.differences(text, _read(tmp_path, text, set())) == []
        heads = {name for name, _, _ in core.blocks(text)} - {"MATERIAL"}
        for head in heads:
            # 다른 것을 품는 키워드는 품은 것까지 함께 빠진다.
            inside = {
                "PLASTIC": {"RATE DEPENDENT", "POTENTIAL"},
                "VISCOELASTIC": {"TRS"},
            }.get(head, set())
            found = core.differences(text, _read(tmp_path, text, {head} | inside))
            assert any(head in one for one in found), (head, found)


def test_숫자_하나가_달라도_안다(tmp_path: Path) -> None:
    text = _texts("abaqus")[0]
    made = _read(tmp_path, text, set())
    first, *rest = made.plastic.table
    made.plastic.table = ((first[0] * 1.001, *first[1:]), *rest)
    assert core.differences(text, made) == ["*PLASTIC has different numbers"]


def test_순간_탄성계수가_장기로_읽히면_안다(tmp_path: Path) -> None:
    text = _texts("abaqus_viscoelastic")[0]
    made = _read(tmp_path, text, set())
    made.elastic.moduli = "LONG_TERM"
    assert core.differences(text, made) == ["*ELASTIC: moduli is not INSTANTANEOUS"]


def test_온도가_적힌_카드를_안다() -> None:
    assert all(core.uses_kelvin(text) for text in _texts("abaqus_temperature"))
    head = "*MATERIAL, NAME=x\n"
    assert core.uses_kelvin(head + "*EXPANSION, TYPE=ISO, ZERO=293.15\n1.2E-5,\n")
    assert core.uses_kelvin(head + "*TRS, DEFINITION=WLF\n296.15, 12.5, 105.\n")
    assert not core.uses_kelvin(head + "*DENSITY\n7.8E-9,\n*PLASTIC\n350., 0.\n400., 0.1\n")


@pytest.mark.parametrize(
    ("wanted", "name"),
    [
        (("SGARC440 1.2t", "M-1"), "SGARC440_1_2t"),
        (("6061-T6", "M-1"), "M_6061-T6"),
        (("한글 재료", "MAT-0012"), "MAT-0012"),
        (("PC+ABS (흑색)", "M-1"), "PC_ABS"),
        (("한글", "한글"), "MatNexus"),
    ],
)
def test_재료_이름(wanted: tuple[str, str], name: str) -> None:
    assert core.safe_name(*wanted) == name
    assert core.NAME.match(name)


def test_모르는_키워드는_넣지_않는다() -> None:
    with pytest.raises(core.Problem) as caught:
        core.snippet("*MATERIAL, NAME=x\n*HYPERFOAM, N=1\n1., 2., 0.\n", "x", "")
    assert "*HYPERFOAM" in caught.value.text
