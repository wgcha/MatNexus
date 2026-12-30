"""사용목적과 카드 분류를 화면에서 고친다(ADR 0108).

조용히 틀리는 자리: 분류한 카드가 준비됐다고 해 놓고 안 받아지는 것, 한 형식을 더했더니
**상관없는 재료의 요청서**가 그 계수를 달라고 하는 것, 한 번 고친 서버가 다음 배포의 변경을
못 받는 것.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_bom_deck import make_card
from test_purpose_readiness import ask, purpose, wanted

from app.modules.accounts.models import User
from app.modules.audit.models import AuditEntry
from app.modules.fitting.models import (
    ExportProfile,
    PropertyCard,
    PurposeFormat,
    PurposeSetting,
)
from app.modules.materials.models import Material
from matcore import cards

Headers = dict[str, str]
URL = "/api/fitting/purpose-settings"
XIA = "deck_xia"


@pytest.fixture()
def box(db: Session) -> tuple[Material, PropertyCard]:
    """골판지 박스 — 시험 없이 적어 둔 계수로만 만든 카드와, 화면에서 등록한 Xia 형식."""
    material = Material(
        record_name="박스_DW", family="Paper", category="Corrugated", grade="DW"
    )
    db.add(material)
    db.flush()
    card = PropertyCard(
        material_id=material.id,
        label="박스 Xia",
        status="published",
        source={"declared_only": True},
        blocks={"xia": {"values": {"s0": 4.0e6, "a0": 2.1e7}}},
    )
    db.add(card)
    db.add(
        ExportProfile(
            key=XIA,
            label="LS-DYNA 박스 Xia",
            definition={
                "extension": "k",
                "describe": "박스",
                "needs": [{"block": "xia", "values": ["s0", "a0"]}],
                "lines": [{"text": "*MAT_PAPER"}, {"text": "{xia.s0}, {xia.a0}"}],
            },
        )
    )
    db.commit()
    return material, card


def read(client: TestClient, headers: Headers) -> dict[str, Any]:
    got = client.get(URL, headers=headers)
    assert got.status_code == 200, got.text
    body: dict[str, Any] = got.json()
    return body


def fmt(body: dict[str, Any], key: str) -> dict[str, Any]:
    found: dict[str, Any] = next(one for one in body["formats"] if one["key"] == key)
    return found


def classify(
    client: TestClient, headers: Headers, key: str, solver: str, **levels: str
) -> dict[str, Any]:
    got = client.put(
        f"{URL}/formats/{key}", json={"solver": solver, "levels": levels}, headers=headers
    )
    assert got.status_code == 200, got.text
    body: dict[str, Any] = got.json()
    return body


def solver_of(row: dict[str, Any], key: str, solver: str) -> dict[str, Any]:
    found: dict[str, Any] = next(
        one for one in purpose(row, key)["solvers"] if one["key"] == solver
    )
    return found


def test_아무것도_안_고치면_배포본의_표_그대로다(
    client: TestClient, admin_headers: Headers
) -> None:
    body = read(client, admin_headers)
    assert [one["key"] for one in body["purposes"]] == [
        "static",
        "drop",
        "vibration",
        "thermal",
        "forming",
        "fatigue",
    ]
    assert not any(one["changed"] for one in [*body["purposes"], *body["formats"]])
    assert fmt(body, "dyna")["levels"] == {
        "static": "full",
        "drop": "basic",
        "forming": "basic",
    }
    assert "json" not in {one["key"] for one in body["formats"]}


def test_계수로만_만든_카드가_분류하면_구조와_낙하에서_받아진다(
    client: TestClient, admin_headers: Headers, box: tuple[Material, PropertyCard]
) -> None:
    material, card = box
    before = fmt(read(client, admin_headers), XIA)
    # 분류 전 — 목록에는 있고, 어느 솔버인지 이름에서 짐작한다.
    assert (before["levels"], before["solver"], before["builtin"]) == ({}, "LS-DYNA", False)
    assert before["requires"]
    assert purpose(ask(client, admin_headers, material.id)[0], "drop")["state"] == "none"

    classify(client, admin_headers, XIA, "ls-dyna", static="full", drop="full")
    row = ask(client, admin_headers, material.id)[0]
    for key in ("static", "drop"):
        state = solver_of(row, key, "dyna")
        assert (purpose(row, key)["state"], state["wanted"]) == ("ready", None)
        ready = [one for one in state["formats"] if one["ready"]]
        assert [(one["key"], one["card_id"]) for one in ready] == [(XIA, str(card.id))]
        got = client.get(
            f"/api/fitting/cards/{card.id}/export",
            params={"format": XIA},
            headers=admin_headers,
        )
        assert got.status_code == 200 and "*MAT_PAPER" in got.text
    assert purpose(row, "vibration")["state"] == "none"


def test_더한_형식은_상관없는_재료의_요청서에_안_나온다(
    client: TestClient,
    db: Session,
    admin_headers: Headers,
    box: tuple[Material, PropertyCard],
) -> None:
    steel, _ = make_card(db)
    classify(client, admin_headers, XIA, "LS-DYNA", drop="full")
    row = ask(client, admin_headers, steel.id)[0]
    assert purpose(row, "drop")["state"] == "basic"
    assert wanted(row, "drop", "dyna") == ["속도별 소성 표"]


def test_배포본의_분류도_고치고_되돌린다(
    client: TestClient, db: Session, admin_headers: Headers
) -> None:
    material, _ = make_card(db)
    body = classify(client, admin_headers, "dyna", "LS-DYNA", static="full", drop="full")
    assert fmt(body, "dyna")["levels"] == {"static": "full", "drop": "full"}
    row = ask(client, admin_headers, material.id)[0]
    assert solver_of(row, "drop", "dyna")["state"] == "ready"
    forming = solver_of(row, "forming", "dyna")
    assert [one["key"] for one in forming["formats"]] == ["dyna_hill"]

    # 처음 분류와 같게 저장하면 행이 없다 — 다음 배포의 변경을 따라간다.
    body = classify(
        client, admin_headers, "dyna", "LS-DYNA", static="full", drop="basic", forming="basic"
    )
    assert not fmt(body, "dyna")["changed"]
    assert db.scalar(select(PurposeFormat)) is None

    classify(client, admin_headers, "dyna", "LS-DYNA")
    assert fmt(read(client, admin_headers), "dyna")["levels"] == {}
    got = client.delete(f"{URL}/formats/dyna", headers=admin_headers)
    assert fmt(got.json(), "dyna")["levels"]["drop"] == "basic"


def test_해석용_물성_정의에_있는_솔버는_전부_고를_수_있다(
    client: TestClient, db: Session, admin_headers: Headers
) -> None:
    """목적 표가 쓰는 솔버만 나와서 HFSS · CST 를 고를 수 없었다."""

    def define(key: str, label: str, *, on: bool = True, **more: str) -> ExportProfile:
        row = ExportProfile(
            key=key,
            label=label,
            is_active=on,
            definition={
                "extension": "txt",
                "describe": "시험",
                "needs": [{"block": "xia", "values": ["s0"]}],
                "lines": [{"text": "{xia.s0}"}],
                **more,
            },
        )
        db.add(row)
        return row

    hfss = define("deck_hfss", "HFSS (유전)")
    define("deck_feko", "Feko (유전)", on=False)
    define("deck_same", "ls dyna (박스)")
    define("deck_box", "LS-DYNA 박스 Xia (MAT_274)")
    define("deck_said", "박스 계수", solver="dyna")
    define("deck_file", "완충재", extension="k")
    define("deck_bare", "사내 유전 표", extension="dat")
    db.commit()

    body = read(client, admin_headers)
    solvers = body["solvers"]
    # 기본 형식의 솔버는 아직 어느 목적에도 안 넣었어도 나온다.
    assert {"CST Studio Suite", "Ansys Electronics Desktop", "HFSS", "Feko"} <= set(solvers)
    assert len(solvers) == len(set(solvers)) and "ls dyna" not in solvers
    assert {
        key: fmt(body, key)["solver"]
        for key in (
            "deck_hfss",
            "deck_same",
            "deck_box",
            "deck_said",
            "deck_file",
            "deck_bare",
            "cst",
        )
    } == {
        "deck_hfss": "HFSS",
        "deck_same": "LS-DYNA",
        "deck_box": "LS-DYNA",
        "deck_said": "LS-DYNA",
        "deck_file": "LS-DYNA",
        # 모르면 미리 고르지 않는다. 목록에는 있다.
        "deck_bare": "",
        "cst": "CST Studio Suite",
    }
    assert "사내 유전 표" in solvers

    # 정의의 이름을 바꾸거나 지우면 목록도 따라간다.
    hfss.label = "HFSS 3D (유전)"
    db.commit()
    solvers = read(client, admin_headers)["solvers"]
    assert "HFSS 3D" in solvers and "HFSS" not in solvers
    body = classify(client, admin_headers, "deck_hfss", "hfss 3d", static="full")
    assert fmt(body, "deck_hfss")["solver"] == "HFSS 3D"


def test_목적을_더하고_새_솔버의_형식을_넣고_지운다(
    client: TestClient,
    db: Session,
    admin_headers: Headers,
    box: tuple[Material, PropertyCard],
) -> None:
    material, _ = box
    made = client.post(
        f"{URL}/purposes",
        json={"label": " 적재 압축 ", "hint": "쌓았을 때"},
        headers=admin_headers,
    )
    assert made.status_code == 201, made.text
    new = made.json()["purposes"][-1]
    assert (new["label"], new["builtin"], new["empty"]) == ("적재 압축", False, True)

    def shown() -> dict[str, dict[str, Any]]:
        rows = client.get("/api/fitting/purposes", headers=admin_headers).json()
        return {one["key"]: one for one in rows}

    # 고를 솔버가 없는 목적은 일반 화면에 안 선다.
    assert new["key"] not in shown()
    body = classify(client, admin_headers, XIA, "MARC", **{new["key"]: "full"})
    assert "MARC" in body["solvers"]
    solver = shown()[new["key"]]["solvers"][0]
    assert solver["label"] == "MARC"
    row = ask(client, admin_headers, material.id)[0]
    assert purpose(row, new["key"])["state"] == "ready"
    # 시험데이터 · 대체 재료 단계도 그 목적을 안다.
    asked = {"material_id": str(material.id), "purpose": new["key"]}
    data = client.get("/api/fitting/test-data", params=asked, headers=admin_headers)
    assert data.status_code == 200, data.text
    other = client.get(
        "/api/fitting/substitutes",
        params={**asked, "solver": solver["key"]},
        headers=admin_headers,
    )
    assert other.status_code == 200, other.text

    again = client.post(f"{URL}/purposes", json={"label": "적재압축"}, headers=admin_headers)
    assert again.status_code == 409
    gone = client.delete(f"{URL}/purposes/{new['key']}", headers=admin_headers)
    assert gone.status_code == 200 and new["key"] not in shown()
    row_left = db.scalar(select(PurposeFormat))
    assert row_left is not None
    db.refresh(row_left)
    assert new["key"] not in row_left.levels


def test_배포본의_목적은_고친_칸만_남고_숨길_수_있다(
    client: TestClient, db: Session, admin_headers: Headers
) -> None:
    now = read(client, admin_headers)["purposes"][1]
    kept = {name: now[name] for name in ("hint", "models", "basic_note", "plastic", "addon")}
    got = client.put(
        f"{URL}/purposes/drop", json={**kept, "label": "낙하충격"}, headers=admin_headers
    )
    assert got.status_code == 200, got.text
    row = db.scalar(select(PurposeSetting))
    assert row is not None and (row.label, row.hint, row.plastic) == ("낙하충격", None, None)

    client.put(
        f"{URL}/purposes/drop",
        json={**kept, "label": "낙하충격", "hidden": True},
        headers=admin_headers,
    )
    keys = [
        one["key"] for one in client.get("/api/fitting/purposes", headers=admin_headers).json()
    ]
    assert "drop" not in keys
    back = client.delete(f"{URL}/purposes/drop", headers=admin_headers).json()["purposes"][1]
    assert (back["label"], back["hidden"], back["changed"]) == ("낙하 · 충격", False, False)


def test_차례를_바꾼다(client: TestClient, admin_headers: Headers) -> None:
    keys = [one["key"] for one in read(client, admin_headers)["purposes"]]
    turned = ["drop", "static", *keys[2:]]
    got = client.put(f"{URL}/order", json={"keys": turned}, headers=admin_headers)
    assert got.status_code == 200, got.text
    shown = client.get("/api/fitting/purposes?addons=true", headers=admin_headers).json()
    assert [one["key"] for one in shown] == turned
    # 차례만 바꾼 것은 「고침」 이 아니다.
    assert not any(one["changed"] for one in got.json()["purposes"])
    short = client.put(f"{URL}/order", json={"keys": turned[:-1]}, headers=admin_headers)
    assert short.status_code == 409


def test_자료_관리자만_고치고_고친_일이_남는다(
    client: TestClient, db: Session, admin: User, admin_headers: Headers
) -> None:
    classify(client, admin_headers, "dyna", "LS-DYNA", static="full")
    entry = db.scalar(
        select(AuditEntry).where(AuditEntry.action == "purpose.format_classified")
    )
    assert entry is not None and "levels" in entry.changes

    admin.is_system_admin = False
    db.commit()
    assert client.get(URL, headers=admin_headers).status_code == 200
    for method, path, body in (
        ("POST", "/purposes", {"label": "새 목적"}),
        ("PUT", "/purposes/drop", {"label": "낙하"}),
        ("DELETE", "/purposes/drop", None),
        ("PUT", "/order", {"keys": ["drop"]}),
        ("PUT", "/formats/dyna", {"solver": "LS-DYNA", "levels": {}}),
        ("DELETE", "/formats/dyna", None),
    ):
        got = client.request(method, URL + path, json=body, headers=admin_headers)
        assert got.status_code == 403, f"{method} {path}: {got.text}"


def test_없는_형식과_목적은_거절한다(client: TestClient, admin_headers: Headers) -> None:
    body = {"solver": "LS-DYNA", "levels": {"static": "full"}}
    got = client.put(f"{URL}/formats/nope", json=body, headers=admin_headers)
    assert got.status_code == 404
    body["levels"] = {"nope": "full"}
    got = client.put(f"{URL}/formats/dyna", json=body, headers=admin_headers)
    assert got.status_code == 422


def test_등록한_형식이_읽는_항목란은_덱에_실린다고_말한다(
    client: TestClient, admin_headers: Headers, box: tuple[Material, PropertyCard]
) -> None:
    """박스 계수가 덱으로 나가는데 카드 화면이 「덱에 안 실림」 이라고 했다."""
    made = client.post(
        "/api/fitting/block-definitions",
        json={
            "key": "xia",
            "label": "박스 Xia 계수",
            "produces": [{"key": "s0", "label": "초기 항복", "si_unit": "Pa"}],
        },
        headers=admin_headers,
    )
    assert made.status_code == 201, made.text
    try:
        rows = client.get("/api/fitting/blocks", headers=admin_headers).json()
        assert next(one for one in rows if one["key"] == "xia")["in_deck"]
    finally:
        cards.uninstall("xia")
