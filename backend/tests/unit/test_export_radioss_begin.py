"""Radioss `/BEGIN` — HyperMesh 가 읽는 머리(ADR 0104).

실측(2026-12-28, HyperMesh 2026.1): `/BEGIN` 이 없던 파일은 「The file is not a correct
Radioss Block File (file version = 0)」 로 거절됐다. 사용자가 읽히는 것으로 확인한 머리를
그대로 낸다.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from app.shared import litdeck
from matcore import cards, export, extensions
from matcore.export.systems import MM_N_TONNE, SI, UnitSystem

BACKEND = pathlib.Path(__file__).resolve().parents[2]
extensions.load(BACKEND / "extensions")
cards.load_builtin()

CARDS = json.loads(
    (BACKEND / "tests" / "fixtures" / "export_twin_cards.json").read_text(encoding="utf-8")
)["cards"]
#: 확장의 셋(`_hill` · `_johnson_cook` · `_temperature`)은 아직 `/UNIT/1` 을 쓴다 — ADR 0104.
KEYS = [
    "openradioss",
    "openradioss_elastic",
    "openradioss_hyperelastic",
    "openradioss_rate",
    "openradioss_thermal",
    "openradioss_viscoelastic",
]

CONFIRMED = """/BEGIN
#Runname
MatNexus
#   Invers      Irun
      2024         0
#    Input_mass_unit   Input_length_unit     Input_time_unit
                  Mg                  mm                   s
#     Work_mass_unit    Work_length_unit      Work_time_unit
                  Mg                  mm                   s
"""


def _decks(key: str, system: UnitSystem = MM_N_TONNE) -> list[str]:
    out = []
    for blocks in CARDS.values():
        deck = export.Deck(name="DP600", solver_id=7, blocks=blocks, provenance=("재료 A",))
        try:
            out.append(export.render(key, deck, system).text)
        except export.ExportError:
            continue
    return out


@pytest.mark.parametrize("key", KEYS)
def test_Radioss_형식이_확인된_머리를_낸다(key: str) -> None:
    made = _decks(key)
    assert made, "낼 수 있는 카드가 하나도 없으면 이 시험은 아무것도 안 본다"
    for text in made:
        lines = text.split("\n")
        assert lines[0] == "#RADIOSS STARTER"
        assert text.count(CONFIRMED) == 1
        # 첫 키워드가 /BEGIN 이고, 그 앞은 전부 확실한 주석이다.
        before = lines[1 : lines.index("/BEGIN")]
        assert before and all(line.startswith("## ") for line in before)


@pytest.mark.parametrize("key", KEYS)
def test_없는_단위_번호를_가리키지_않는다(key: str) -> None:
    """`/UNIT/1` 을 뺐는데 재료가 `/1` 로 그것을 가리키면 Starter 가 멈춘다."""
    for text in _decks(key):
        assert "/UNIT" not in text
        heads = re.findall(r"^/(?:MAT|HEAT)/.*$", text, re.M)
        assert heads and all(re.fullmatch(r"/(MAT/LAW\d+|HEAT/MAT)/7", one) for one in heads)


def test_단위는_고른_계를_따른다() -> None:
    begin, _ = export.split_radioss_begin(_decks("openradioss", SI)[0].split("\n"))
    unit = f"{'kg':>20}{'m':>20}{'s':>20}"
    assert begin.count(unit) == 2


def test_합치면_BEGIN_은_하나고_재료_줄은_그대로다() -> None:
    first, second = _decks("openradioss")[:2]
    both = litdeck.combine_family([first, second], "openradioss")
    lines = both.rstrip("\n").split("\n")
    assert both.count(CONFIRMED) == 1 and lines.count("/BEGIN") == 1
    assert lines.count("#RADIOSS STARTER") == 1 and lines[0] == "#RADIOSS STARTER"
    assert lines.count("/END") == 1 and lines[-1] == "/END"
    for text in (first, second):
        body = text[text.index("/MAT/") : text.index("/END")]
        assert body in both


@pytest.mark.parametrize("old_first", [True, False])
def test_UNIT_을_쓰는_사용자_정의와_섞어도_번호가_산다(old_first: bool) -> None:
    """옛 정의는 재료 줄이 `/1` 로 `/UNIT/1` 을 가리킨다 — 떼면 없는 번호가 된다."""
    unit = "/UNIT/1\nMNX\n# u\n" + f"{'Mg':>20}{'mm':>20}{'s':>20}"
    old = f"#RADIOSS STARTER\n{unit}\n/MAT/LAW1/9/1\nOLD\n1.0\n/END\n"
    new = _decks("openradioss")[0]
    text = litdeck.combine_family([old, new] if old_first else [new, old], "openradioss")
    assert text.count("/BEGIN\n") == 1 and text.count(unit) == 1
    assert text.index("/BEGIN\n") < text.index("/UNIT/1") < text.index("/MAT/")
    assert "/MAT/LAW1/9/1\nOLD\n1.0\n" in text
