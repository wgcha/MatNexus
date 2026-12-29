"""사용목적 「피로 · 내구」 — 표로 적은 피로 시험에서 S-N 카드 · 덱까지 일반 모드의 길로.

조용히 틀리는 자리: 응력비가 다른 시험이 한 곡선이 되는 것, 인장 카드가 피로 카드로 서는 것,
설치된 CAE 플러그인이 S-N 카드를 새 재료로 등록하는 것.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.materials.models import Material
from app.modules.tests.definitions import ensure_builtin_test_types
from app.modules.tests.models import TestRun

Headers = dict[str, str]
A, B = 1000e6, -0.1
HEADER = "시편\t방향\t응력 진폭 (MPa)\t응력비 R\tcycles_to_failure\trunout"


def _enter(client: TestClient, headers: Headers, sample: str, rows: list[str]) -> None:
    made = client.post(
        "/api/test-runs/import",
        json={
            "sample_id": sample,
            "test_type": "fatigue",
            "values": [HEADER, *rows],
            "create_missing": True,
        },
        headers=headers,
    )
    assert made.status_code == 200, made.text


def _rows(start: int, ratio: float, scale: float) -> list[str]:
    return [
        f"{start + at}\tNA\t{stress}\t{ratio:g}\t"
        f"{(stress * 1e6 / (A * scale)) ** (1.0 / B):.0f}\tno"
        for at, stress in enumerate((420, 350, 300, 260))
    ]


@pytest.fixture
def material(client: TestClient, db: Session, admin_headers: Headers) -> str:
    """R = -1 네 건 + 런아웃 하나, R = 0.1 네 건(A 가 0.8 배)."""
    ensure_builtin_test_types(db)
    db.commit()
    made = client.post(
        "/api/materials",
        json={"family": "Metal", "category": "Steel", "grade": "SM490", "spec_thickness": 3.0},
        headers=admin_headers,
    ).json()
    sample = client.post(
        f"/api/materials/{made['id']}/samples", json={}, headers=admin_headers
    ).json()
    _enter(
        client,
        admin_headers,
        sample["id"],
        [*_rows(1, -1, 1.0), "5\tNA\t240\t-1\t10000000\tyes", *_rows(6, 0.1, 0.8)],
    )
    return str(made["id"])


def _look(client: TestClient, headers: Headers, material: str, purpose: str) -> Any:
    got = client.get(
        "/api/fitting/test-data",
        params={"material_id": material, "purpose": purpose},
        headers=headers,
    )
    assert got.status_code == 200, got.text
    return got.json()


def _make(client: TestClient, headers: Headers, material: str) -> Any:
    source = _look(client, headers, material, "fatigue")["sources"][0]
    runs = [one["id"] for one in source["branches"][0]["bundles"][0]["runs"]]
    got = client.post(
        "/api/fitting/test-data/card",
        json={
            "material_id": material,
            "purpose": "fatigue",
            "test_type_key": "fatigue",
            "orientation": "NA",
            "temperature_k": None,
            "test_run_ids": runs,
        },
        headers=headers,
    )
    assert got.status_code == 201, got.text
    return got.json()


def _fatigue(
    client: TestClient, headers: Headers, material: str, *cards: str
) -> tuple[Any, dict[str, Any]]:
    got = client.post(
        "/api/fitting/purpose-readiness",
        json={"material_ids": [material], "card_ids": list(cards), "addons": True},
        headers=headers,
    )
    assert got.status_code == 200, got.text
    row = got.json()[0]
    state = next(one for one in row["purposes"] if one["key"] == "fatigue")
    return row, {"state": state["state"], **{one["key"]: one for one in state["solvers"]}}


def test_피로_시험을_응력비로_나눠_고르고_S_N_카드와_덱이_나온다(
    client: TestClient, admin_headers: Headers, material: str
) -> None:
    _, before = _fatigue(client, admin_headers, material)
    assert before["state"] == "data"
    lacking = before["dyna"]["formats"][0]["missing"]
    assert [(one["label"], one["has_data"]) for one in lacking] == [("S-N 곡선", True)]
    assert lacking[0]["tests"]

    body = _look(client, admin_headers, material, "fatigue")
    assert body["recommended"] == "tests"
    (source,) = body["sources"]
    assert source["key"] == "fatigue" and source["reason"] is None
    bundles = source["branches"][0]["bundles"]
    assert [(one["speed"], len(one["runs"])) for one in bundles] == [
        ("R = -1", 5),
        ("R = 0.1", 4),
    ]
    # 채택할 처리 결과가 없는 시험이다 — 「채택 전」 이라고 하지 않는다.
    assert all(run["adopted"] for one in bundles for run in one["runs"])

    card = _make(client, admin_headers, material)
    values = card["blocks"]["sn_curve"]["values"]
    assert values["basquin_a"] == pytest.approx(A, rel=1e-3)
    assert values["basquin_b"] == pytest.approx(B, rel=1e-3)
    assert values["runout_count"] == 1
    assert card["status"] == "draft"
    # 같은 선택은 같은 카드다.
    assert _make(client, admin_headers, material)["id"] == card["id"]

    row, after = _fatigue(client, admin_headers, material, card["id"])
    assert after["dyna"]["state"] == "ready"
    deck = client.get(
        f"/api/fitting/cards/{card['id']}/export?format=dyna_fatigue", headers=admin_headers
    )
    assert deck.status_code == 200 and "*MAT_ADD_FATIGUE" in deck.text
    # OptiStruct · Nastran 은 인장강도가 더 있어야 한다 — 피로 시험을 다시 하라고 하지 않는다.
    missing = after["optistruct"]["formats"][0]["missing"]
    assert [(one["label"], one["tests"]) for one in missing] == [
        ("인장강도 (UTS) — 재료에 적는 값", [])
    ]
    assert row["chosen"]["lacks"] == ["인장강도 (UTS)"]


def test_서버에_등록한_HyperLife_정의가_있으면_그것으로_받는다(
    client: TestClient, admin_headers: Headers, material: str
) -> None:
    """형식 key 는 서버마다 다르다 — 이름과 읽는 블록으로 찾는다. 없으면 요청만 된다."""

    def fatigue() -> Any:
        rows = client.get("/api/fitting/purposes?addons=true", headers=admin_headers).json()
        return next(one for one in rows if one["key"] == "fatigue")

    def register(key: str, label: str, block: str, value: str) -> None:
        made = client.post(
            "/api/fitting/export-profiles",
            json={
                "key": key,
                "label": label,
                "definition": {
                    "extension": "xml",
                    "describe": "시험용",
                    "keywords": ["<Material>"],
                    "needs": [{"block": block, "values": [value]}],
                    "lines": [{"text": f"<Material>{{{block}.{value}}}</Material>"}],
                },
            },
            headers=admin_headers,
        )
        assert made.status_code == 201, made.text

    register("hl_elastic", "HyperLife 탄성", "elastic", "youngs_modulus")
    assert "HyperLife" in fatigue()["unsupported"]
    register("deck_1a2b", "Hyper Life S-N", "sn_curve", "basquin_a")
    assert "HyperLife" not in fatigue()["unsupported"]
    assert "hyperlife" in {one["key"] for one in fatigue()["solvers"]}

    card = _make(client, admin_headers, material)
    _, state = _fatigue(client, admin_headers, material, card["id"])
    assert [(one["key"], one["ready"]) for one in state["hyperlife"]["formats"]] == [
        ("deck_1a2b", True)
    ]


def test_피로_시험은_다른_목적의_기본이_되지_않는다(
    client: TestClient, admin_headers: Headers, material: str
) -> None:
    body = _look(client, admin_headers, material, "static")
    assert body["default"] is None
    assert body["sources"][0]["reason"]


def test_파단_수명이_없는_시험은_빼고_하나도_없으면_까닭을_말한다(
    client: TestClient, db: Session, admin_headers: Headers, material: str
) -> None:
    runs = list(db.scalars(select(TestRun)))
    first = next(one for one in runs if (one.conditions or {})["stress_ratio"] == -1)
    first.conditions = {"stress_ratio": -1.0}
    db.commit()
    source = _look(client, admin_headers, material, "fatigue")["sources"][0]
    assert source["left_out"] == 1
    assert len(source["branches"][0]["bundles"][0]["runs"]) == 4
    for one in runs:
        one.conditions = {}
    db.commit()
    source = _look(client, admin_headers, material, "fatigue")["sources"][0]
    assert "응력 진폭" in source["reason"] and source["branches"] == []


def test_플러그인이_묻는_꼴에는_피로가_없다(
    client: TestClient, db: Session, admin_headers: Headers, material: str
) -> None:
    assert db.get(Material, uuid.UUID(material)) is not None
    _make(client, admin_headers, material)
    got = client.post(
        "/api/fitting/purpose-readiness",
        json={"material_ids": [material]},
        headers=admin_headers,
    ).json()[0]
    assert "fatigue" not in {one["key"] for one in got["purposes"]}
    assert "fatigue" not in str([one["solvers"] for one in got["purposes"]])
