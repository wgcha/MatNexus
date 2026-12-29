"""채택 전 시험으로 초안 카드(ADR 0105) — 조용히 틀리는 자리.

볼 것이 있는 결과로 카드가 나가는 것
카드를 만들며 시험이 채택돼 통계 · 남의 카드가 바뀌는 것
채택 전 시험으로 만든 카드가 그렇다고 말하지 않는 것
채택한 시험이 있는데 채택 전 시험이 기본으로 서는 것
"""

from __future__ import annotations

import uuid
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_bend_compress_api import _import, _instron_compression, _zwick_flexural
from test_bend_compress_api import _runs as _bend
from test_bend_compress_api import seeded as seeded
from test_fitting_basis import _material, _runs
from test_test_data import _look, _make, _ready, _set, _static, _switch

from app.modules.materials.models import Material, Specimen
from app.modules.processing.models import ProcessingResult
from app.modules.tests.models import Curve, TestRun
from app.modules.workspaces.models import Workspace
from app.shared import filestore
from matcore import curves
from matcore.parsers import Channel

Headers = dict[str, str]
E, GAUGE, WIDTH, THICKNESS = 200e9, 0.05, 0.0125, 0.001


def _draft(db: Session, run_ids: list[str], *, yields: float = 300e6, drop: float = 0) -> None:
    """채택 · 결과를 걷고 원본 곡선(변위 · 하중)만 둔다. `drop` 은 최대하중 앞의 하강(비율)."""
    strain = np.concatenate(
        [np.linspace(0, yields / E, 60, endpoint=False), np.linspace(yields / E, 0.2, 400)]
    )
    plastic = np.clip(strain - yields / E, 0, None)
    stress = np.where(strain < yields / E, E * strain, yields + 500e6 * plastic**0.5)
    # 최대하중 뒤로 내려와야 네킹 자리가 있다.
    stress = stress * np.where(strain > 0.17, 1 - 3 * (strain - 0.17), 1)
    stress = stress * np.where((strain > 0.08) & (strain < 0.1), 1 - drop, 1)
    for run_id in run_ids:
        run = db.get(TestRun, uuid.UUID(run_id))
        assert run is not None
        old = db.get(ProcessingResult, run.adopted_result_id)
        run.adopted_result_id = None
        db.flush()
        db.delete(old)
        specimen = db.get(Specimen, run.specimen_id)
        assert specimen is not None
        specimen.dimensions = {
            "gauge_length": GAUGE,
            "width": WIDTH,
            "thickness": THICKNESS,
        }
        data = curves.to_parquet(
            [
                Channel("displacement", "변위", "m", tuple(map(float, strain * GAUGE))),
                Channel("force", "하중", "N", tuple(map(float, stress * WIDTH * THICKNESS))),
            ]
        )
        stored = filestore.write_bytes(
            data, relative_dir="test-draft", filename=f"{uuid.uuid4().hex}.parquet"
        )
        db.add(
            Curve(
                test_run_id=run.id,
                key="raw",
                storage_path=stored.relative_path,
                row_count=len(strain),
                sha256=stored.sha256,
                byte_size=stored.size,
                channels=["displacement", "force"],
            )
        )
    db.commit()


@pytest.fixture
def steel(
    client: TestClient, admin_headers: Headers, db: Session, workspace: Workspace
) -> tuple[str, list[str], list[str]]:
    """10/1 에 두 건, 10/5 에 두 건 — 모두 채택돼 있다."""
    material = str(_material(client, admin_headers, "DRAFT")["id"])
    row = db.get(Material, uuid.UUID(material))
    assert row is not None
    row.poisson_ratio = 0.3
    old = _set(db, _runs(client, admin_headers, db, workspace, material, [1.0, 1.1]), 1)
    new = _set(db, _runs(client, admin_headers, db, workspace, material, [1.2, 1.4]), 5)
    return material, old, new


def _adopted(db: Session, runs: list[str]) -> list[Any]:
    db.expire_all()
    ids = [uuid.UUID(one) for one in runs]
    return list(db.scalars(select(TestRun.adopted_result_id).where(TestRun.id.in_(ids))))


def _results(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(ProcessingResult)) or 0


def test_채택한_것이_없으면_기본_처리로_초안_카드를_만들고_채택은_하지_않는다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    steel: tuple[str, list[str], list[str]],
) -> None:
    material, old, new = steel
    _draft(db, old + new)
    body = _look(client, admin_headers, material)
    assert body["recommended"] == "tests"
    source = body["sources"][0]
    assert source["reason"] is None and source["left_out"] == 0
    bundle = source["branches"][body["default"]["branch"]]["bundles"][
        body["default"]["bundle"]
    ]
    assert bundle["day"] == "2026-10-05"
    assert {one["id"]: one["adopted"] for one in bundle["runs"]} == dict.fromkeys(new, False)

    made = _make(client, admin_headers, material, new)
    assert made.status_code == 201, made.text
    card = made.json()
    assert card["status"] == "draft" and "채택 전 2건" in card["label"]
    assert len(card["source"]["unadopted"]) == 2
    assert any(one.startswith("미채택 결과로 만든 카드") for one in card["source"]["notes"])
    assert card["blocks"]["elastic"]["values"]["youngs_modulus"] == pytest.approx(E, rel=0.01)
    assert card["blocks"]["table"]["rows"][0]["true_stress"] == pytest.approx(3.2e8, rel=0.1)
    assert _adopted(db, new) == [None, None]
    # 덱에도 적힌다.
    deck = client.get(
        f"/api/fitting/cards/{card['id']}/export?format=abaqus", headers=admin_headers
    )
    assert deck.status_code == 200, deck.text
    assert "미채택 결과로 만든 카드" in deck.text
    # 남의 기본 카드가 되지 않는다.
    assert _static(_ready(client, admin_headers, material))["state"] == "data"

    # 다시 눌러도 결과 · 카드가 쌓이지 않는다.
    count = _results(db)
    assert count == 2
    assert _make(client, admin_headers, material, new).json()["id"] == card["id"]
    assert _results(db) == count


def test_나중에_채택되면_미채택이라_적힌_옛_카드를_다시_주지_않는다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    steel: tuple[str, list[str], list[str]],
) -> None:
    material, _, new = steel
    _draft(db, new)
    first = _make(client, admin_headers, material, new).json()
    for item in db.scalars(select(ProcessingResult)):
        run = db.get(TestRun, item.test_run_id)
        assert run is not None
        if str(run.id) in new:
            run.adopted_result_id = item.id
    db.commit()
    again = _make(client, admin_headers, material, new).json()
    assert again["id"] != first["id"]
    assert "unadopted" not in again["source"] and "채택 전" not in again["label"]


@pytest.mark.parametrize("trouble", ["warning", "failure", "origin"])
def test_하나라도_걸리면_까닭을_대고_아무것도_남기지_않는다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    steel: tuple[str, list[str], list[str]],
    trouble: str,
) -> None:
    material, _, new = steel
    _draft(db, new[:1])
    _draft(db, new[1:], drop=0.1 if trouble == "warning" else 0)
    bad = db.get(TestRun, uuid.UUID(new[1]))
    assert bad is not None
    if trouble == "failure":
        specimen = db.get(Specimen, bad.specimen_id)
        assert specimen is not None
        specimen.dimensions = {}
    if trouble == "origin":
        bad.curve_origin = "deck"
    db.commit()
    before = _results(db)
    got = _make(client, admin_headers, material, new)
    assert got.status_code == 422, got.text
    error = got.json()["error"]
    assert error["code"] == "MNX-FITTING-0058"
    assert error["details"]["reasons"]
    assert all(one.startswith(bad.record_name) for one in error["details"]["reasons"])
    db.expire_all()
    assert _results(db) == before


def test_채택한_시험이_있으면_그것이_기본이고_채택_전_시험은_골라야_들어간다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    steel: tuple[str, list[str], list[str]],
) -> None:
    material, old, new = steel
    _draft(db, new)
    body = _look(client, admin_headers, material)
    bundles = body["sources"][0]["branches"][0]["bundles"]
    # 더 새것이어도 채택 전이면 기본이 아니다.
    assert bundles[0]["day"] == "2026-10-05"
    assert {one["id"] for one in bundles[body["default"]["bundle"]]["runs"]} == set(old)
    mixed = _make(client, admin_headers, material, [old[0], new[0]])
    assert mixed.status_code == 201, mixed.text
    assert len(mixed.json()["source"]["unadopted"]) == 1
    assert _adopted(db, new) == [None, None]


def test_채택한_굽힘이_있어도_소성이_필요하면_채택_전_인장이_기본이다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    steel: tuple[str, list[str], list[str]],
) -> None:
    material, old, new = steel
    _switch(
        db,
        [run.record_name for run in db.scalars(select(TestRun)) if str(run.id) in old],
        "flexural",
        {"flexural_strain": np.linspace(0, 0.01, 20), "flexural_stress": np.arange(20.0)},
        [{"key": "flexural_modulus", "value": 3e9, "si_unit": "Pa"}],
    )
    _draft(db, new)
    assert _look(client, admin_headers, material)["default"]["source"] == "tensile"
    assert (
        _look(client, admin_headers, material, "vibration")["default"]["source"] == "flexural"
    )


def test_기본_처리로_안_되는_시험은_까닭을_말한다(
    client: TestClient,
    admin_headers: Headers,
    db: Session,
    steel: tuple[str, list[str], list[str]],
) -> None:
    material, old, new = steel
    _draft(db, old + new)
    for one in db.scalars(select(Curve)):
        db.delete(one)
    db.commit()
    source = _look(client, admin_headers, material)["sources"][0]
    assert "곡선이 없어" in source["reason"] and source["branches"] == []
    for run in db.scalars(select(TestRun)):
        run.hold_reason = "재시험"
    db.commit()
    assert "보류" in _look(client, admin_headers, material)["sources"][0]["reason"]


def test_굽힘은_선형으로_충분한_목적에서만_기본_처리로_카드가_된다(
    client: TestClient, admin_headers: Headers, db: Session, seeded: None
) -> None:
    standard = _import(client, admin_headers, "iso_178")[0]["value"]
    runs = _bend(
        client,
        db,
        admin_headers,
        standard=standard,
        test_type="flexural",
        filename="bend.csv",
        data=_zwick_flexural(3e9),
        count=2,
    )
    material = str(db.scalar(select(Material.id)))
    bend = {"test_type_key": "flexural", "orientation": "NA"}
    # 소성이 필요한 목적에는 요청으로 보낸다 — 화면도, 카드를 만드는 창구도.
    source = _look(client, admin_headers, material)["sources"][0]
    assert "소성이 필요" in source["reason"] and source["branches"] == []
    assert _make(client, admin_headers, material, runs, **bend).status_code == 422
    assert _results(db) == 0

    made = _make(client, admin_headers, material, runs, purpose="vibration", **bend)
    assert made.status_code == 201, made.text
    assert len(made.json()["source"]["unadopted"]) == 2
    assert made.json()["blocks"]["elastic"]["values"]["youngs_modulus"] == pytest.approx(
        3e9, rel=0.02
    )
    assert _adopted(db, runs) == [None, None]


@pytest.mark.parametrize("family", ["Foam", "Rubber"])
def test_압축의_비선형_카드는_채택_전이면_만들지_않고_까닭을_말한다(
    client: TestClient, admin_headers: Headers, db: Session, seeded: None, family: str
) -> None:
    standard = _import(client, admin_headers, "iso_7743_a")[0]["value"]
    runs = _bend(
        client,
        db,
        admin_headers,
        standard=standard,
        test_type="compression",
        filename="raw.csv",
        data=_instron_compression(),
        count=2,
    )
    material = db.scalar(select(Material))
    assert material is not None
    material.family = family
    db.commit()
    key = str(material.id)
    for purpose in ("static", "vibration"):
        body = _look(client, admin_headers, key, purpose)
        assert body["default"] is None and body["recommended"] == "card"
        assert "담당자" in body["sources"][0]["reason"]
        assert body["sources"][0]["branches"] == []
    made = _make(
        client, admin_headers, key, runs, test_type_key="compression", orientation="NA"
    )
    assert made.status_code == 422
    assert _results(db) == 0 and _adopted(db, runs) == [None, None]
