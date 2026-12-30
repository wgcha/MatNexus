"""3점 굽힘 탄소성(확장 `flexural.elastoplastic`, 2026-12-30).

**답을 아는 곡선으로 되돌아오는지**와, 그 곡선을 만든 식 자체가 맞는지를 따로 본다 — 같은
식으로 만들고 같은 식으로 풀면 식이 틀려도 통과한다(탄성 구간을 한 칸으로 적분해 처음 기울기가
16 % 크던 것을 그렇게 놓쳤다). 식은 닫힌 해 · 따로 짠 미분방정식 · 유한요소(CalculiX)
셋과 견준다.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from matcore import cards, extensions
from matcore.groups import GroupError, GroupOutcome, Member, run_group

extensions.load(Path(__file__).resolve().parents[2] / "extensions")
cards.load_builtin()

plastic = importlib.import_module(f"{extensions.PACKAGE}.flexural.plastic")

E = 200e9
SPAN = 0.030
WIDTH = 0.010
THICKNESS = 0.0015
RADIUS = 0.002
STIFFNESS = 48 * E * (WIDTH * THICKNESS**3 / 12) / SPAN**3

LAW = plastic.Law(
    swift=np.array([800e6, 0.005, 0.18]),
    hockett=np.array([300e6, 350e6, 8.0, 0.7]),
    alpha=0.5,
)

#: CalculiX 2.24, C3D8I 두께 방향 10칸, 평면응력, 롤러 반지름 2 mm(누르개 · 받침), 마찰 없음,
#: 큰 변형. 위 치수 · 경화식 그대로다. (처짐 mm, 하중 N)
FINITE_ELEMENT = (
    (0.0500, 48.65),
    (0.0875, 86.21),
    (0.1438, 142.60),
    (0.2281, 213.29),
    (0.3281, 247.72),
    (0.4281, 264.30),
    (0.6281, 284.76),
    (0.8281, 300.13),
    (1.0281, 311.18),
    (1.4281, 328.89),
    (1.8281, 343.27),
    (2.2281, 353.60),
    (2.6281, 362.86),
    (3.0281, 369.58),
    (3.4281, 374.76),
    (3.8281, 378.45),
    (4.1281, 381.14),
)


def _curve(
    law: Any = LAW,
    *,
    wide: bool = False,
    thickness: float = THICKNESS,
    compliance: float = 0.0,
    deepest: float = 0.005,
    noise: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    beam = plastic.section(law, E, 0.3, WIDTH, thickness, wide=wide, top=0.5, points=400)
    drop, force = plastic.load_deflection(
        beam,
        SPAN,
        thickness=thickness,
        support_radius=RADIUS,
        shear_stiffness=5 / 6 * E / 2.6 * WIDTH * thickness,
    )
    at = np.linspace(0.0, deepest, 800)
    found = np.interp(at, drop + compliance * force, force)
    random = np.random.default_rng(1)
    return at, found + noise * found.max() * random.standard_normal(len(found))


def _member(
    deflection: np.ndarray, force: np.ndarray, *, thickness: float = THICKNESS, **values: float
) -> Member:
    return Member(
        label="S-01",
        columns={"force": force, "flexural_strain": 6 * thickness * deflection / SPAN**2},
        values={
            "support_span": SPAN,
            "load_span": 0.0,
            "beam_width": WIDTH,
            "beam_thickness": thickness,
            **values,
        },
    )


def _run(*members: Member, **options: Any) -> GroupOutcome:
    return run_group("flexural.elastoplastic", members, {"support_radius_mm": "2", **options})


def _worst(outcome: GroupOutcome, law: Any = LAW) -> float:
    """시험이 이른 구간에서 되돌아온 소성 표의 가장 큰 상대 오차."""
    at = np.linspace(0.002, outcome.values["plastic_strain_max"], 40)
    found = np.interp(
        at, outcome.columns["strain_true_plastic"], outcome.columns["stress_true"]
    )
    return float(np.max(np.abs(found / law.stress(at) - 1.0)))


# ── 식이 맞는가 ───────────────────────────────────────────────────────────


def test_탄성이면_보_식_그대로() -> None:
    at, force = _curve()
    slope = np.polyfit(at[1:20], force[1:20], 1)[0]
    # 전단 처짐은 휨의 12EI/(κGAL²) 배 — 스팬/두께 20 에서 0.8 %.
    shear = 12 * E * THICKNESS**2 / 12 / (5 / 6 * E / 2.6 * SPAN**2)
    assert slope == pytest.approx(STIFFNESS / (1 + shear), rel=2e-3)


def test_완전_소성이면_모멘트가_항복모멘트의_1_5배() -> None:
    flat = plastic.Law(np.ones(3), np.array([300e6, 1.0, 1.0, 1.0]), 0.0)
    beam = plastic.section(flat, E, 0.3, WIDTH, THICKNESS, wide=False, top=0.5)
    yielding = 300e6 * WIDTH * THICKNESS**2 / 6
    assert beam.moment[-1] / yielding == pytest.approx(1.5, rel=1e-3)
    wide = plastic.section(flat, E, 0.3, WIDTH, THICKNESS, wide=True, top=0.5)
    assert wide.moment[-1] / beam.moment[-1] == pytest.approx(2 / np.sqrt(3), rel=1e-3)


def test_큰_처짐이_따로_짠_미분방정식과_같다() -> None:
    """받침에서 안쪽으로 dθ/ds = κ(M) 을 그대로 적분한다 — 닫힌 식을 쓰지 않는다."""
    beam = plastic.section(LAW, E, 0.3, WIDTH, THICKNESS, wide=False, top=0.4, points=600)
    contact = RADIUS + THICKNESS / 2

    def shape(normal: float, angle: float) -> tuple[float, float]:
        """반력 · 받침 기울기 → (반 스팬, 처짐). 가운데(기울기 0)까지 간다."""

        def rate(_s: float, y: np.ndarray) -> list[float]:
            x, v, theta = y
            moment = normal * (x * np.cos(angle) + v * np.sin(angle))
            return [
                np.cos(theta),
                np.sin(theta),
                -float(np.interp(moment, beam.moment, beam.curvature)),
            ]

        def level(_s: float, y: np.ndarray) -> float:
            return float(y[2])

        level.terminal = True  # type: ignore[attr-defined]
        end = solve_ivp(
            rate, (0, 2 * SPAN), [0.0, 0.0, angle], events=level, rtol=1e-8, atol=1e-10
        ).y[:, -1]
        half = end[0] + contact * np.sin(angle)
        return float(half), float(end[1] + contact * (1 - np.cos(angle)))

    drop, force = plastic.load_deflection(
        beam, SPAN, thickness=THICKNESS, support_radius=RADIUS
    )
    for angle in (0.1, 0.3, 0.45):
        normal = brentq(lambda n, a=angle: shape(n, a)[0] - SPAN / 2, 60.0, 400.0, xtol=1e-4)
        assert np.interp(shape(normal, angle)[1], drop, force) == pytest.approx(
            2 * normal * np.cos(angle), rel=2e-3
        )


def test_유한요소와_2퍼센트_안에서_같다() -> None:
    """롤러 접촉 · 큰 변형 · 전단이 다 든 풀이와 견준다. 처음 0.1 mm 는 뺀다 — 유한요소의 접촉
    벌칙이 처짐을 2 µm 쯤 늦춰 거기서는 그 몫이 2 % 를 넘는다."""
    at, force = _curve()
    for deflection, expected in FINITE_ELEMENT:
        if deflection < 0.1:
            continue
        assert np.interp(deflection / 1e3, at, force) == pytest.approx(expected, rel=0.02)


# ── 되돌아오는가 ──────────────────────────────────────────────────────────


def test_유한요소_하중_처짐에서_소성_표가_돌아온다() -> None:
    points = np.array([(0.0, 0.0), *FINITE_ELEMENT])
    outcome = _run(_member(points[:, 0] / 1e3, points[:, 1]), section_state="beam")
    # 표 끝(바깥 면)이 4 % 쯤 크다 — 굽힘 모멘트는 그 자리의 응력에 둔하다.
    assert _worst(outcome) < 0.05


def test_소성_표와_E_가_돌아온다() -> None:
    outcome = _run(_member(*_curve(noise=0.005)), section_state="beam")
    assert outcome.values["youngs_modulus_fit"] == pytest.approx(E, rel=0.02)
    assert _worst(outcome) < 0.03
    table = outcome.columns["stress_true"]
    assert np.all(np.diff(table) > 0) and np.all(
        np.diff(outcome.columns["strain_true_plastic"]) > 0
    )


def test_두께가_다른_시편_둘을_함께_맞춘다() -> None:
    outcome = _run(
        _member(*_curve()),
        _member(*_curve(thickness=0.0010), thickness=0.0010),
        section_state="beam",
    )
    assert outcome.values["sample_count"] == 2
    assert _worst(outcome) < 0.01


def test_넓은_판을_좁은_보로_풀면_15퍼센트_크다() -> None:
    member = _member(*_curve(wide=True))
    assert _worst(_run(member, section_state="wide")) < 0.01
    assert _worst(_run(member, section_state="beam")) > 0.10


def test_아는_E_를_주면_장비_처짐이_빠진다() -> None:
    """크로스헤드로 잰 짧고 단단한 시편 — E 를 모르면 소성 표까지 틀어지므로 말한다."""
    member = _member(*_curve(compliance=2e-6))
    given = _run(member, section_state="beam", youngs_modulus_gpa="200")
    assert given.detail["members"][0]["machine_compliance"] == pytest.approx(2e-6, rel=0.02)
    assert _worst(given) < 0.01
    blind = _run(member, section_state="beam")
    assert blind.values["youngs_modulus_fit"] < 0.5 * E
    assert any("장비 처짐" in one for one in blind.warnings)


def test_비중은_데이터가_못_정한다고_말하고_늘린_구간을_가른다() -> None:
    member = _member(*_curve())
    free = _run(member, section_state="beam", extrapolate_to="1.0")
    assert any("이 시험이 정한 값이 아닙니다" in one for one in free.warnings)
    low = _run(member, section_state="beam", swift_weight="0", extrapolate_to="1")
    high = _run(member, section_state="beam", swift_weight="1", extrapolate_to="1")
    # 잰 구간에서는 같고 밖에서 갈린다.
    assert _worst(low) < 0.03 and _worst(high) < 0.03
    assert high.columns["stress_true"][-1] > 1.05 * low.columns["stress_true"][-1]
    assert free.columns["strain_true_plastic"][-1] == pytest.approx(1.0)


# ── 카드 · 막는 자리 ──────────────────────────────────────────────────────


def test_카드는_탄성_경화식_소성_표() -> None:
    outcome = _run(_member(*_curve()), section_state="beam", extrapolate_to="0.5")
    blocks = plastic.card_blocks(outcome.values, outcome.detail, outcome.warnings)
    assert set(blocks) == {"elastic", "hardening", "table"}
    assert blocks["elastic"]["values"]["youngs_modulus_source"] == "equivalent:3점 굽힘"
    rows = blocks["table"]["rows"]
    assert rows[0]["plastic_strain"] == 0.0 and rows[-1]["plastic_strain"] == pytest.approx(
        0.5
    )
    assert blocks["table"]["values"]["measured_max"] < 0.2
    # 카드에 적힌 계수로 다시 그리면 표와 같다.
    found = {one["name"]: one["value"] for one in blocks["hardening"]["rows"]}
    swift = [found[f"Swift·{name}"] for name in plastic.SWIFT.parameter_names]
    hockett = [found[f"Hockett-Sherby·{name}"] for name in plastic.HOCKETT.parameter_names]
    law = plastic.Law(np.array(swift), np.array(hockett), found["Swift 비중 α"])
    x = np.array([one["plastic_strain"] for one in rows])
    assert law.stress(x) == pytest.approx([one["true_stress"] for one in rows])


@pytest.mark.parametrize(
    ("values", "options", "said"),
    [
        ({"load_span": 0.01}, {}, "4점"),
        ({"beam_width": 0.0}, {}, "시편 폭"),
        ({}, {"swift_weight": "1.5"}, "0~1"),
        ({}, {"youngs_modulus_gpa": "강"}, "숫자"),
        ({}, {"extrapolate_to": "0.01"}, "이하입니다"),
    ],
)
def test_못_하는_것은_까닭을_댄다(
    values: dict[str, float], options: dict[str, Any], said: str
) -> None:
    with pytest.raises(GroupError, match=said):
        at, force = _curve()
        _run(_member(at, force, **values), **options)


def test_탄성뿐인_시험은_거절한다() -> None:
    with pytest.raises(GroupError, match="거의 탄성"):
        _run(_member(*_curve(deepest=0.0001)))
