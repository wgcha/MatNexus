"""시험데이터 고르기(ADR 0103) — 조용히 틀리는 자리.

최신 묶음이 아닌 시험이 평균에 섞이는 것
누가 만든 하위 카드가 남의 기본 카드가 되는 것
단추를 누를 때마다 초안이 쌓이는 것
80 °C 시험이 가장 새것이라고 기본이 되는 것
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_fitting_basis import BASE, STRAIN, _material, _runs

from app.modules.fitting.models import PropertyCard
from app.modules.grouping.models import GroupResult
from app.modules.materials.models import Material
from app.modules.processing.models import ProcessingResult
from app.modules.tests.models import TestRun, TestType
from app.modules.workspaces.models import Workspace
from app.shared import filestore
from matcore import curves
from matcore.parsers import Channel

Headers = dict[str, str]


def _set(db: Session, names: list[str], day: int, **conditions: float) -> list[str]:
    runs = list(db.scalars(select(TestRun).where(TestRun.record_name.in_(names))))
    for one in runs:
        one.tested_at = datetime(2026, 10, day, 3, tzinfo=UTC)
        one.conditions = dict(conditions)
    db.commit()
    return [str(one.id) for one in runs]


@pytest.fixture
def two_days(
    client: TestClient, admin_headers: Headers, db: Session, workspace: Workspace
) -> tuple[str, list[str], list[str]]:
    """10/1 에 세 건(0.9 · 1.0 · 1.1 배), 10/5 에 두 건(1.2 · 1.4 배)."""
    material = str(_material(client, admin_headers, "TESTDATA")["id"])
    row = db.get(Material, uuid.UUID(material))
    assert row is not None
    row.poisson_ratio = 0.3
    old = _set(db, _runs(client, admin_headers, db, workspace, material, [0.9, 1.0, 1.1]), 1)
    new = _set(db, _runs(client, admin_headers, db, workspace, material, [1.2, 1.4]), 5)
    return material, old, new


def _look(client: TestClient, headers: Headers, material: str, purpose: str = "static") -> Any:
    got = client.get(
        "/api/fitting/test-data",
        params={"material_id": material, "purpose": purpose},
        headers=headers,
    )
    assert got.status_code == 200, got.text
    return got.json()


def _make(
    client: TestClient, headers: Headers, material: str, runs: list[str], **more: Any
) -> Any:
    return client.post(
        "/api/fitting/test-data/card",
        json={
            "material_id": material,
            "purpose": "static",
            "test_type_key": "tensile",
            "orientation": "MD",
            "temperature_k": None,
            "test_run_ids": runs,
            **more,
        },
        headers=headers,
    )


def _ready(client: TestClient, headers: Headers, material: str, *cards: str) -> Any:
    got = client.post(
        "/api/fitting/purpose-readiness",
        json={"material_ids": [material], "card_ids": list(cards)},
        headers=headers,
    )
    assert got.status_code == 200, got.text
    return got.json()[0]


def _static(row: Any) -> Any:
    return next(one for one in row["purposes"] if one["key"] == "static")


def _stress(card: Any) -> np.ndarray:
    return np.asarray([one["true_stress"] for one in card["blocks"]["table"]["rows"]])


def test_기본은_가장_최근_시험일의_묶음이다(
    client: TestClient, admin_headers: Headers, two_days: tuple[str, list[str], list[str]]
) -> None:
    material, _, new = two_days
    body = _look(client, admin_headers, material)
    assert body["recommended"] == "tests"
    source = body["sources"][0]
    assert source["start"] == body["default"]["branch"]
    bundles = source["branches"][body["default"]["branch"]]["bundles"]
    assert [one["day"] for one in bundles] == ["2026-10-05", "2026-10-01"]
    assert {one["id"] for one in bundles[body["default"]["bundle"]]["runs"]} == set(new)
    assert [one["key"] for one in source["stats"]] == ["mean", "lower", "upper"]


def test_고른_시험만으로_평균_하위_상위를_낸다(
    client: TestClient, admin_headers: Headers, two_days: tuple[str, list[str], list[str]]
) -> None:
    material, old, new = two_days
    mean = _make(client, admin_headers, material, new)
    assert mean.status_code == 201, mean.text
    assert np.allclose(_stress(mean.json()), 1.3 * BASE)
    assert mean.json()["status"] == "draft"
    lower = _make(client, admin_headers, material, old, stat="lower").json()
    upper = _make(client, admin_headers, material, old, stat="upper").json()
    assert np.allclose(_stress(lower), 0.8 * BASE)
    assert np.allclose(_stress(upper), 1.2 * BASE)
    assert "하위(평균 - 2σ)" in lower["label"] and "3건" in lower["label"]


def test_시편이_하나면_하위를_이유와_함께_거절한다(
    client: TestClient, admin_headers: Headers, two_days: tuple[str, list[str], list[str]]
) -> None:
    material, _, new = two_days
    got = _make(client, admin_headers, material, new[:1], stat="lower")
    assert got.status_code == 422 and "하한" in got.text


def test_같은_선택은_같은_카드이고_값이_바뀌면_새_카드다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    two_days: tuple[str, list[str], list[str]],
) -> None:
    material, _, new = two_days
    first = _make(client, admin_headers, material, new).json()
    again = _make(client, admin_headers, material, new[::-1]).json()
    assert again["id"] == first["id"]
    row = db.get(Material, uuid.UUID(material))
    assert row is not None
    row.poisson_ratio = 0.31
    db.commit()
    assert _make(client, admin_headers, material, new).json()["id"] != first["id"]


def test_골라_만든_초안은_남의_기본_카드가_되지_않는다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    two_days: tuple[str, list[str], list[str]],
) -> None:
    material, old, _ = two_days
    card = _make(client, admin_headers, material, old, stat="lower").json()
    plain = _ready(client, admin_headers, material)
    assert plain["chosen"] is None and _static(plain)["state"] == "data"
    # 카드 번호로 부르면 그 카드로만 본다.
    picked = _ready(client, admin_headers, material, card["id"])
    assert picked["chosen"]["card_id"] == card["id"]
    assert picked["chosen"]["lacks"] == ["밀도"]
    formats = [f for s in _static(picked)["solvers"] for f in s["formats"] if f["ready"]]
    assert formats and {one["card_id"] for one in formats} == {card["id"]}
    # 부품표 덱이 재료로 카드를 찾을 때도 안 집는다.
    deck = client.post(
        "/api/fitting/decks/bom",
        json={"rows": [{"mid": 1, "name": "A", "material_id": material}], "format": "abaqus"},
        headers=admin_headers,
    )
    assert deck.status_code != 500 and card["code"] not in deck.text
    # 확정하면 여느 카드다.
    row = db.get(PropertyCard, uuid.UUID(card["id"]))
    assert row is not None
    row.status = "published"
    db.commit()
    assert _static(_ready(client, admin_headers, material))["state"] != "data"


def test_못_쓰는_카드를_고르면_골랐다고_하지_않는다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    two_days: tuple[str, list[str], list[str]],
) -> None:
    material, old, _ = two_days
    card = _make(client, admin_headers, material, old).json()
    row = db.get(PropertyCard, uuid.UUID(card["id"]))
    assert row is not None
    row.status = "deprecated"
    db.commit()
    assert _ready(client, admin_headers, material, card["id"])["chosen"] is None


def test_확정_카드가_있으면_그것이_기본이고_새_시험을_알린다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    two_days: tuple[str, list[str], list[str]],
) -> None:
    material, old, _ = two_days
    card = _make(client, admin_headers, material, old).json()
    row = db.get(PropertyCard, uuid.UUID(card["id"]))
    assert row is not None
    row.status = "published"
    db.commit()
    body = _look(client, admin_headers, material)
    assert body["recommended"] == "card"
    assert body["newer"] == {
        "card_code": card["code"],
        "card_day": "2026-10-01",
        "day": "2026-10-05",
        "count": 2,
    }


def test_고온_시험은_최신이어도_기본이_아니고_속도가_다르면_묶음이_갈린다(
    client: TestClient, admin_headers: Headers, db: Session, workspace: Workspace
) -> None:
    material = str(_material(client, admin_headers, "HOT")["id"])
    slow = _set(
        db,
        _runs(client, admin_headers, db, workspace, material, [1.0]),
        1,
        temperature=296.15,
        speed_plastic=1e-4,
    )
    _set(
        db,
        _runs(client, admin_headers, db, workspace, material, [1.1]),
        1,
        temperature=296.15,
        speed_plastic=1.0,
    )
    _set(
        db,
        _runs(client, admin_headers, db, workspace, material, [0.5]),
        9,
        temperature=353.15,
        speed_plastic=1e-4,
    )
    body = _look(client, admin_headers, material)
    branch = body["sources"][0]["branches"][body["default"]["branch"]]
    assert branch["temperature"] == "23 °C" and len(branch["bundles"]) == 2
    assert [one["id"] for one in branch["bundles"][body["default"]["bundle"]]["runs"]] == slow


def _switch(
    db: Session, names: list[str], kind: str, columns: dict[str, np.ndarray], scalars: Any
) -> list[str]:
    """시험을 다른 종류로, 채택 결과를 이 열들로 바꾼다."""
    test_type = db.scalar(select(TestType).where(TestType.key == kind))
    assert test_type is not None
    runs = list(db.scalars(select(TestRun).where(TestRun.record_name.in_(names))))
    for one in runs:
        result = db.get(ProcessingResult, one.adopted_result_id)
        assert result is not None
        one.test_type_id = test_type.id
        stored = filestore.write_bytes(
            curves.to_parquet(
                [
                    Channel(
                        key=key,
                        label=key,
                        si_unit="1" if "strain" in key else "Pa",
                        values=tuple(float(value) for value in values),
                    )
                    for key, values in columns.items()
                ]
            ),
            relative_dir="test-data",
            filename=f"{uuid.uuid4().hex}.parquet",
        )
        result.storage_path = stored.relative_path
        result.columns = list(columns)
        result.scalars = scalars
    db.commit()
    return [str(one.id) for one in runs]


def test_굽힘은_등가_탄성으로_평균만_낸다(
    client: TestClient, admin_headers: Headers, db: Session, workspace: Workspace
) -> None:
    material = str(_material(client, admin_headers, "BEND")["id"])
    names = _runs(client, admin_headers, db, workspace, material, [1.0, 1.0])
    runs = _switch(
        db,
        names,
        "flexural",
        {"flexural_strain": STRAIN, "flexural_stress": BASE},
        [{"key": "flexural_modulus", "value": 3e9, "si_unit": "Pa"}],
    )
    body = _look(client, admin_headers, material)
    source = body["sources"][0]
    assert source["key"] == "flexural" and source["min_runs"] == 2
    # 소성이 있어야 하는 목적에서는 채택돼 있어도 저절로 고르지 않는다. 고유진동수에는 쓴다.
    assert source["linear_only"] and body["default"] is None and body["recommended"] == "card"
    assert _look(client, admin_headers, material, "vibration")["default"] is not None
    assert [one["key"] for one in source["stats"]] == ["mean"]
    made = _make(client, admin_headers, material, runs, test_type_key="flexural")
    assert made.status_code == 201, made.text
    assert made.json()["blocks"]["elastic"]["values"]["youngs_modulus"] == pytest.approx(3e9)
    assert "table" not in made.json()["blocks"]
    again = _make(client, admin_headers, material, runs, test_type_key="flexural")
    assert again.json()["id"] == made.json()["id"]
    assert db.scalar(select(func.count()).select_from(GroupResult)) == 1
    refused = _make(
        client, admin_headers, material, runs, test_type_key="flexural", stat="lower"
    )
    assert refused.status_code == 422 and "평균" in refused.text


@pytest.mark.parametrize(
    ("family", "block"), [("Rubber", "hyperelastic"), ("Foam", "foam_curve"), ("Metal", None)]
)
def test_압축은_재료_계열에_맞는_카드가_된다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    workspace: Workspace,
    family: str,
    block: str | None,
) -> None:
    """금속 압축을 폼 카드로 내면 안 된다 — 못 만든다고 말한다."""
    material = str(_material(client, admin_headers, f"CMP{family}")["id"])
    row = db.get(Material, uuid.UUID(material))
    assert row is not None
    row.family = family
    names = _runs(client, admin_headers, db, workspace, material, [1.0, 1.0])
    strain = np.linspace(0.0, 0.3, 41)
    stretch = 1 - strain
    runs = _switch(
        db,
        names,
        "compression",
        {
            "compressive_strain": strain,
            "compressive_stress": 1e6 * (1 / stretch**2 - stretch),
        },
        [],
    )
    source = _look(client, admin_headers, material)["sources"][0]
    made = _make(client, admin_headers, material, runs, test_type_key="compression")
    if block is None:
        assert source["reason"] and not source["branches"] and made.status_code == 422
        return
    assert made.status_code == 201, made.text
    assert block in made.json()["blocks"]
    assert "table" not in made.json()["blocks"]
