"""대체 재료 — **비슷하지 않은 것을 비슷하다고 하면** 남의 물성으로 푼 해석이 조용히 틀린다.

그래서 「무엇이 나오나」 보다 「무엇이 안 나오나」 를 더 본다.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_catalog import link_builtin

from app.modules.catalog.models import CatalogDefinition
from app.modules.fitting import purposes
from app.modules.fitting.models import PropertyCard
from app.modules.materials.models import Material, Sample, Specimen
from app.modules.processing.models import ProcessingResult
from app.modules.tests.models import TestRun, TestType
from app.modules.workspaces.models import Workspace
from matcore import cards, registry


def link_items(db: Session) -> None:
    """사내 물성 항목(항복강도 …)과 물성 키를 잇는다 — 운영의 기본 연결과 같다."""
    for key, one in purposes.load_properties().items():
        db.add(
            CatalogDefinition(
                key=key,
                name=one.label,
                domain=key.split(".")[0],
                si_unit=one.si_unit,
                value_type="scalar",
            )
        )
    db.flush()
    link_builtin(db)
    db.commit()


def stated(**items: float) -> list[dict[str, Any]]:
    return [
        {"item": name, "source": "datasheet", "points": [{"value_si": value}]}
        for name, value in items.items()
    ]


def add(
    db: Session,
    name: str,
    *,
    family: str = "Metal",
    category: str = "Steel",
    grade: str | None = None,
    stress: float | None = None,
    modulus: float = 205e9,
    status: str = "published",
    **items: float,
) -> Material:
    """`stress` 를 주면 그 항복응력의 소성 카드(구조 강도 · Abaqus 가 나온다)까지."""
    material = Material(
        record_name=name,
        family=family,
        category=category,
        grade=grade or name,
        declared_properties=stated(**items),
    )
    db.add(material)
    db.flush()
    if stress is not None:
        db.add(
            PropertyCard(
                material_id=material.id,
                label=name,
                status=status,
                blocks={
                    "elastic": {
                        "values": {
                            "youngs_modulus": modulus,
                            "poisson_ratio": 0.3,
                            "density": 7850.0,
                        }
                    },
                    "table": {
                        "rows": [
                            {"plastic_strain": 0.0, "true_stress": stress},
                            {"plastic_strain": 0.05, "true_stress": stress * 1.2},
                        ]
                    },
                },
            )
        )
    db.commit()
    return material


def ask(
    client: TestClient,
    headers: dict[str, str],
    material: Material,
    purpose: str = "static",
    solver: str = "abaqus",
) -> dict[str, Any]:
    got = client.get(
        "/api/fitting/substitutes",
        params={"material_id": str(material.id), "purpose": purpose, "solver": solver},
        headers=headers,
    )
    assert got.status_code == 200, got.text
    body: dict[str, Any] = got.json()
    return body


def names(body: dict[str, Any]) -> list[str]:
    return [one["material_name"] for one in body["items"]]


def test_견줄_물성_표가_레지스트리와_맞는다() -> None:
    """key 를 잘못 적으면 그 물성이 조용히 안 견줘지고, 단위가 틀리면 화면 숫자가 틀린다."""
    cards.load_builtin()
    made = [one for spec in cards.list_blocks() for one in spec.produces]
    made += [one for plugin in registry.list_plugins() for one in plugin.makes_values]
    units = {one.property_key: one.si_unit for one in made if one.property_key}
    table = purposes.load_properties()
    assert {key: one.si_unit for key, one in table.items()} == {
        key: units[key] for key in table
    }
    for purpose in purposes.load():
        assert purpose.core and set(purpose.core) <= set(purpose.compare) <= set(table)


def test_가까운_것부터_서고_먼_것은_안_나온다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    link_items(db)
    origin = add(db, "찾는강", 항복강도=300e6, 탄성계수=205e9)
    add(db, "딱맞음", stress=303e6)
    add(db, "조금다름", stress=360e6)
    add(db, "고장력", stress=980e6)
    add(db, "카드없음", 항복강도=300e6, 탄성계수=205e9)
    add(db, "중지", stress=300e6, status="deprecated")
    body = ask(client, admin_headers, origin)
    assert names(body) == ["딱맞음", "조금다름"]
    assert (body["checked"], body["found"], body["unknown"], body["lacking"]) == (3, 2, 0, [])
    first, second = (
        next(v for v in one["values"] if v["key"] == "mechanical.yield_strength")
        for one in body["items"]
    )
    assert first["close"] and first["mine_source"] == "declared"
    assert first["theirs_source"] == "card" and abs(first["difference"] - 0.01) < 1e-9
    assert not second["close"] and second["theirs"] == 360e6


def test_강도를_모르면_탄성계수만_같다고_권하지_않는다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    link_items(db)
    origin = add(db, "강도모름", grade="SECC", 탄성계수=205e9)
    add(db, "초고장력", stress=1200e6)
    add(db, "같은규격", grade="SECC", stress=200e6)
    body = ask(client, admin_headers, origin)
    assert names(body) == ["같은규격"]
    assert body["items"][0]["basis"] == "grade"
    assert body["lacking"] == ["항복강도", "인장강도"] and body["unknown"] == 2


def test_다른_분류는_탄성계수까지_맞아야_한다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    link_items(db)
    known = add(db, "강A", 항복강도=280e6, 탄성계수=205e9)
    unknown = add(db, "강B", 항복강도=280e6)
    add(db, "AL6061", category="Aluminum", stress=280e6, modulus=69e9)
    add(db, "STS", category="Stainless", stress=280e6, modulus=200e9)
    add(db, "수지", family="Polymer", category="PC", stress=280e6)
    assert names(ask(client, admin_headers, known)) == ["STS"]
    assert names(ask(client, admin_headers, unknown)) == []


def test_모자란_카드뿐인_재료는_권하지_않는다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    """속도 의존 없는 카드로 낙하를 권하지 않는다."""
    link_items(db)
    origin = add(db, "찾는강", 항복강도=300e6)
    add(db, "준정적만", stress=300e6)
    assert ask(client, admin_headers, origin, "drop", "dyna")["checked"] == 0


def test_잰_값이_밀시트보다_앞서고_고온과_보류는_뺀다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    link_items(db)
    origin = add(db, "쟀음")
    space = Workspace(slug="lab-s", name="시험 부서")
    tensile = TestType(key="tensile", label="인장시험", abbr="TEN")
    db.add_all([space, tensile])
    db.flush()
    sample = Sample(
        workspace_id=space.id,
        material_id=origin.id,
        seq_no=1,
        record_name="쟀음_S1",
        declared_properties=stated(항복강도=900e6, 인장강도=370e6),
    )
    db.add(sample)
    db.flush()
    specimen = Specimen(
        workspace_id=space.id,
        sample_id=sample.id,
        seq_no=1,
        orientation="MD",
        record_name="쟀음_MD_01",
    )
    db.add(specimen)
    db.flush()
    for number, (stress, kelvin, hold) in enumerate(
        [
            (300e6, None, None),
            (310e6, 296.15, None),
            (100e6, 473.15, None),
            (50e6, None, "불량"),
        ]
    ):
        run = TestRun(
            workspace_id=space.id,
            specimen_id=specimen.id,
            test_type_id=tensile.id,
            seq_no=number + 1,
            record_name=f"쟀음__TEN_{number}",
            conditions={} if kelvin is None else {"temperature": kelvin},
            hold_reason=hold,
        )
        db.add(run)
        db.flush()
        result = ProcessingResult(
            test_run_id=run.id,
            source_curve_key="raw",
            storage_path="test/none.parquet",
            row_count=0,
            sha256="0" * 64,
            byte_size=0,
            scalars=[{"key": "proof_stress", "value": stress, "si_unit": "Pa"}],
        )
        db.add(result)
        db.flush()
        run.adopted_result_id = result.id
    db.commit()
    add(db, "비슷", stress=305e6)
    found = ask(client, admin_headers, origin)["items"][0]
    value = found["values"][0]
    assert value["mine"] == 305e6 and value["mine_source"] == "measured"
    # 밀시트의 인장강도는 이 재료의 값인데 상대 카드에 없다 — 못 견줬다고 말한다.
    assert found["unknown"] == ["인장강도"]


def test_없는_목적과_재료는_404(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    origin = add(db, "아무거나")
    for params in (
        {"material_id": str(origin.id), "purpose": "없음", "solver": "abaqus"},
        {"material_id": str(origin.id), "purpose": "static", "solver": "Moldflow"},
        {
            "material_id": "00000000-0000-0000-0000-000000000000",
            "purpose": "static",
            "solver": "abaqus",
        },
    ):
        got = client.get("/api/fitting/substitutes", params=params, headers=admin_headers)
        assert got.status_code == 404, got.text
