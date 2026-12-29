"""사용목적 준비도 — 일반 사용자 화면의 「이 재료로 낙하 카드가 나오나」.

조용히 틀리는 자리는 둘이다. **준비됐다고 해 놓고 내려받기가 거절하는 것**, 그리고
**모자란 카드를 맞는 카드처럼 보이는 것**(속도 의존 없는 카드로 낙하를 푼다).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_bom_deck import make_card

from app.modules.fitting import purposes
from app.modules.fitting.models import PropertyCard
from app.modules.materials.models import Material, MaterialPart, Sample, Specimen
from app.modules.tests.models import TestRun, TestType
from app.modules.workspaces.models import Workspace
from matcore import export

CURVE = [
    {"plastic_strain": 0.0, "true_stress": 440e6},
    {"plastic_strain": 0.05, "true_stress": 520e6},
]
ELASTIC = {"youngs_modulus": 205e9, "poisson_ratio": 0.29, "density": 7850.0}


def ask(client: TestClient, headers: dict[str, str], *ids: uuid.UUID) -> list[dict[str, Any]]:
    got = client.post(
        "/api/fitting/purpose-readiness",
        json={"material_ids": [str(one) for one in ids]},
        headers=headers,
    )
    assert got.status_code == 200, got.text
    body: list[dict[str, Any]] = got.json()
    return body


def purpose(row: dict[str, Any], key: str) -> dict[str, Any]:
    found: dict[str, Any] = next(one for one in row["purposes"] if one["key"] == key)
    return found


def test_표의_형식이_전부_실제로_있다() -> None:
    """오타 난 key 는 조용히 건너뛴다 — 그 솔버가 화면에서 사라질 뿐이라 여기서 잡는다."""
    known = {one.key for one in export.list_renderers()}
    used = {
        key
        for one in purposes.load()
        for solver in one.solvers
        for key in (*solver.full, *solver.basic)
    }
    assert used <= known, used - known


def test_목적_표가_온다(client: TestClient, admin_headers: dict[str, str]) -> None:
    got = client.get("/api/fitting/purposes", headers=admin_headers)
    assert got.status_code == 200, got.text
    by_key = {one["key"]: one for one in got.json()}
    assert set(by_key) == {"static", "drop", "vibration", "thermal", "forming"}
    assert by_key["forming"]["unsupported"] == ["Moldflow", "Moldex3D"]
    # 피로는 달라고 할 때만 — 설치된 CAE 플러그인은 S-N 카드를 새 재료로 등록하려 든다.
    every = client.get("/api/fitting/purposes?addons=true", headers=admin_headers).json()
    assert {one["key"] for one in every} - set(by_key) == {"fatigue"}


def test_준비됐다는_형식은_전부_내려받아진다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    material, card = make_card(db)
    row = ask(client, admin_headers, material.id)[0]
    checked = 0
    for one in row["purposes"]:
        for solver in one["solvers"]:
            for fmt in solver["formats"]:
                got = client.get(
                    f"/api/fitting/cards/{card.id}/export",
                    params={"format": fmt["key"]},
                    headers=admin_headers,
                )
                assert fmt["ready"] == (got.status_code == 200), f"{fmt} / {got.text[:200]}"
                checked += 1
    assert checked > 10


def test_속도_의존이_없으면_낙하는_모자란_카드다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    material, _ = make_card(db)
    row = ask(client, admin_headers, material.id)[0]
    assert purpose(row, "static")["state"] == "ready"
    assert purpose(row, "drop")["state"] == "basic"


def test_표가_덱에_못_실리면_준비됐다고_하지_않는다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    """네킹 뒤를 안 자른 곡선 — 블록은 있는데 내려받기가 422 다."""
    material, card = make_card(db)
    card.blocks = {
        "elastic": {"values": ELASTIC},
        "table": {"rows": [*CURVE, {"plastic_strain": 0.1, "true_stress": 300e6}]},
    }
    db.commit()
    row = ask(client, admin_headers, material.id)[0]
    abaqus = next(s for s in purpose(row, "static")["solvers"] if s["key"] == "abaqus")
    plastic = next(f for f in abaqus["formats"] if f["key"] == "abaqus")
    assert not plastic["ready"] and "소성 표" in plastic["missing"][0]["label"]
    assert abaqus["state"] == "basic"


def test_사용_중지된_카드와_지운_재료는_세지_않는다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    material, card = make_card(db)
    card.status = "deprecated"
    db.commit()
    gone = uuid.uuid4()
    rows = ask(client, admin_headers, gone, material.id)
    assert [one["material_id"] for one in rows] == [str(material.id)]
    assert purpose(rows[0], "static")["state"] == "none"


def test_카드가_없고_시험이_있으면_만들_수_있다고_말한다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    material = Material(record_name="시험만", family="Metal", category="Steel", grade="T")
    space = Workspace(slug="lab-p", name="시험 부서")
    tensile = TestType(key="tensile", label="인장시험", abbr="TEN")
    db.add_all([material, space, tensile])
    db.flush()
    sample = Sample(
        workspace_id=space.id, material_id=material.id, seq_no=1, record_name="시험만_S1"
    )
    db.add(sample)
    db.flush()
    specimen = Specimen(
        workspace_id=space.id,
        sample_id=sample.id,
        seq_no=1,
        orientation="MD",
        record_name="시험만_MD_01",
    )
    db.add(specimen)
    db.flush()
    db.add(
        TestRun(
            workspace_id=space.id,
            specimen_id=specimen.id,
            test_type_id=tensile.id,
            seq_no=1,
            record_name="시험만__TEN_01",
        )
    )
    db.commit()
    row = ask(client, admin_headers, material.id)[0]
    assert purpose(row, "static")["state"] == "data"
    abaqus = purpose(row, "static")["solvers"][0]["formats"][0]
    table = next(one for one in abaqus["missing"] if one["tests"])
    assert table["tests"] == ["인장시험"] and table["has_data"]


def wanted(row: dict[str, Any], key: str, solver: str) -> list[str]:
    """화면과 요청서가 적는 모자란 물성."""
    state = next(one for one in purpose(row, key)["solvers"] if one["key"] == solver)
    fmt = next(one for one in state["formats"] if one["key"] == state["wanted"])
    return [one["label"] for one in fmt["missing"]]


@pytest.mark.parametrize(
    ("family", "key", "solver", "labels"),
    [
        ("Metal", "static", "abaqus", ["탄성", "소성 표"]),
        ("Metal", "static", "dyna", ["탄성", "소성 표"]),
        ("Metal", "thermal", "ansys", ["탄성", "온도별 소성 표"]),
        ("Polymer", "static", "abaqus", ["탄성", "소성 표"]),
        ("Rubber", "static", "abaqus", ["초탄성"]),
        ("Rubber", "drop", "dyna", ["초탄성", "탄성"]),
        ("Rubber", "vibration", "abaqus", ["탄성", "점탄성"]),
        ("Foam", "drop", "dyna", ["탄성", "폼 압축 곡선 (공칭)"]),
        ("처음 보는 계열", "static", "abaqus", ["탄성", "소성 표"]),
    ],
)
def test_카드가_없으면_재료_계열에_맞는_물성을_모자라다고_한다(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    family: str,
    key: str,
    solver: str,
    labels: list[str],
) -> None:
    """블록 수가 적은 형식을 고르면 카드 없는 강판이 초탄성을 요청한다(2026-12-24)."""
    material = Material(record_name="빈 재료", family=family, category="X", grade="X")
    db.add(material)
    db.commit()
    assert wanted(ask(client, admin_headers, material.id)[0], key, solver) == labels


def test_가진_것이_있으면_그것을_채우는_물성만_모자라다고_한다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    material, _ = make_card(db)
    row = ask(client, admin_headers, material.id)[0]
    assert wanted(row, "drop", "dyna") == ["속도별 소성 표"]
    assert wanted(row, "thermal", "ansys") == ["온도별 소성 표"]
    # 맞는 카드가 있으면 만들 것이 없다.
    assert purpose(row, "static")["solvers"][0]["wanted"] is None


def test_확정된_카드를_먼저_고른다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    material, card = make_card(db)
    db.add(
        PropertyCard(material_id=material.id, label="초안", status="draft", blocks=card.blocks)
    )
    db.commit()
    row = ask(client, admin_headers, material.id)[0]
    fmt = purpose(row, "static")["solvers"][0]["formats"][0]
    assert fmt["card_id"] == str(card.id) and fmt["card_status"] == "published"


def test_제품_트리는_한_재료를_부품마다_세운다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    material, _ = make_card(db)
    for part, code in (("후면커버", "SA-1"), ("후면커버", "SA-2"), (None, None)):
        db.add(
            MaterialPart(
                material_id=material.id, product_name="폰 A", part_name=part, part_code=code
            )
        )
    db.commit()
    got = client.get("/api/materials/parts/tree", headers=admin_headers)
    assert got.status_code == 200, got.text
    body = got.json()
    assert not body["truncated"]
    assert body["products"][0]["product"] == "폰 A"
    parts = {one["part"]: one for one in body["products"][0]["parts"]}
    assert parts["후면커버"]["part_codes"] == ["SA-1", "SA-2"]
    assert parts["후면커버"]["materials"] == [
        {
            "id": str(material.id),
            "name": material.record_name,
            "family": material.family,
            "category": material.category,
        }
    ]
    assert "(미지정)" in parts
