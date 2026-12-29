"""일반 모드가 권하는 ANSYS · LS-DYNA 형식이 전부 Mechanical 플러그인에 들어갈 꼴인가.

플러그인은 받은 파일에서 정해진 줄만 고친다(ADR 0099). 형식이 바뀌어 그 줄이 달라지면 등록이
막히거나 남의 재료를 덮는다 — 쓰는 사람보다 여기서 먼저 멈춘다.
"""

from __future__ import annotations

import importlib.util
import re
from typing import Any

import mechanical_mock as mock
import pytest
from test_export_twins import CARDS

from app.modules.fitting import purposes
from app.modules.fitting.plugin_routes import MECHANICAL_SCRIPT
from matcore import export
from matcore.export.systems import MM_N_TONNE

SPEC = importlib.util.spec_from_file_location("matnexus_mechanical_unit", MECHANICAL_SCRIPT)
assert SPEC is not None and SPEC.loader is not None
plugin: Any = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plugin)

MID = plugin.FIRST_MID


def _params(model: str, *terms: tuple[str, float, str]) -> dict[str, Any]:
    return {
        "elastic": {"values": {"youngs_modulus": 45e9, "poisson_ratio": 0.36}},
        "model_params": {
            "values": {"sets": 1, "models": model},
            "rows": [
                {"set": f"{model}/x", "group": "x", "name": n, "value": v, "unit": u}
                for n, v, u in terms
            ],
        },
    }


#: `export_twin_cards.json` 이 안 드는 형식의 카드(정의판이 없는 것들).
EXTRA: dict[str, dict[str, Any]] = {
    "anand": _params(
        "anand",
        *(("a", 1.77, "1"), ("A", 3175.0, "1/s"), ("h0", 183000.0, "MPa")),
        *(("m", 0.263, "1"), ("n", 0.011, "1"), ("Q/R", 9580.0, "K")),
        *(("s_hat", 31.3, "MPa"), ("s0", 23.65, "MPa"), ("xi", 4.0, "1")),
    ),
    "garofalo": _params(
        "garofalo",
        *(("C1", 32000.0, "1/s"), ("C2", 0.037, "1/MPa"), ("C3", 5.1, "1")),
        ("C4", 6524.7, "K"),
    ),
    "norton": _params(
        "norton", ("A", 1e-9, "1/(s.MPa^n)"), ("n", 5.0, "1"), ("Q", 60.0, "kJ/mol")
    ),
    "foam": {
        "elastic": {"values": {"youngs_modulus": 0.1e6, "density": 45.0}},
        "foam_curve": {
            "values": {"sample_count": 2},
            "rows": [
                {"strain": 0.0, "stress": 0.0},
                {"strain": 0.1, "stress": 5e3},
                {"strain": 0.6, "stress": 5e4},
            ],
        },
    },
}


def _texts(key: str) -> list[str]:
    target = export.renderer(key)
    out = []
    for blocks in [*CARDS.values(), *EXTRA.values()]:
        deck = export.Deck(name="한글_이름", solver_id=MID, blocks=blocks)
        if export.missing_for(deck, target):
            continue
        try:
            out.append(export.render(target, deck, MM_N_TONNE).text)
        except export.ExportError:
            continue
    return out


def _keys(solver_key: str) -> list[str]:
    """플러그인이 받을 수 있는 형식 — 덧붙이는 카드(피로)의 목적은 서버가 안 준다(ADR 0107)."""
    return sorted(
        {
            key
            for one in purposes.load()
            for solver in one.solvers
            if solver.key == solver_key and not one.addon
            for key in [*solver.full, *solver.basic]
        }
    )


@pytest.mark.parametrize("key", _keys("ansys"))
def test_APDL_형식은_번호를_한_줄에만_적는다(key: str) -> None:
    texts = _texts(key)
    assert texts, "이 형식을 내는 카드가 시험에 없다"
    for text in texts:
        made = plugin.apdl_snippet(text)
        assert made.count("MNX_MAT = matid") >= 1
        commands = "\n".join(x for x in made.splitlines() if not x.startswith("!"))
        assert str(MID) not in commands
        # 온도가 든 표가 있으면 섭씨 모델을 막는 자리가 알아본다.
        if re.search(
            r"(?m)^(MPTEMP,\d|TBTEMP|MP,REFT|TB,CREEP|TB,SHIFT|TB,RATE.*ANAND)", text
        ):
            assert plugin.ABSOLUTE.search(made)


@pytest.mark.parametrize("key", _keys("dyna"))
def test_LS_DYNA_형식은_재료_하나이고_번호를_알아본다(key: str) -> None:
    texts = _texts(key)
    assert texts, "이 형식을 내는 카드가 시험에 없다"
    for text in texts:
        made = plugin.dyna_snippet(text)
        assert made.startswith("*") and "*END" not in made and "*KEYWORD" not in made
        host = plugin.Mechanical(mock.api("LSDYNA", "nmm"))
        host.bodies()[0].AddCommandSnippet().Input = made
        assert host.free_mids(1) == [MID + 1]
        # 곡선 · 표의 번호가 전부 재료 번호에서 나온다 — Workbench 가 매긴 것과 안 겹친다.
        data = [line for line in made.splitlines() if not line.startswith("$")]
        for at, line in enumerate(data):
            if line.startswith("*DEFINE_"):
                assert data[at + 1][:10].strip().startswith(str(MID))
