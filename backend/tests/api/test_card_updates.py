"""모델에 넣은 카드가 지금도 맞나 — `POST /fitting/card-updates` 와 세 플러그인(ADR 0101).

여기서 지키는 것은 **틀린 안심**이다: 새 카드가 있거나 사용 중지됐는데 최신이라고 하는 것,
알려 준 새 카드와 다시 등록하면 들어가는 카드가 다른 것.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import mechanical_mock
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_abaqus_plugin import pick, press, unpacked, window  # noqa: F401
from test_bom_deck import make_card
from test_hypermesh_plugin import address, connect, needs_tcl, tcl, token  # noqa: F401
from test_mechanical_plugin import plugin as mechanical
from test_mechanical_plugin import put, server  # noqa: F401

from app.modules.fitting.models import PropertyCard


def revise(db: Session, card: PropertyCard, **given: Any) -> PropertyCard:
    """같은 재료의 새 카드 — 탄성계수 205 → 210 GPa, 첫 점 440 → 455 MPa."""
    blocks = copy.deepcopy(card.blocks)
    blocks["elastic"]["values"]["youngs_modulus"] = 210e9
    blocks["table"]["rows"][0]["true_stress"] = 455e6
    fields: dict[str, Any] = {
        "label": "재시험 TD",
        "status": "published",
        "blocks": blocks,
        "updated_at": datetime.now(UTC) + timedelta(minutes=1),
    }
    made = PropertyCard(material_id=card.material_id, **{**fields, **given})
    db.add(made)
    db.commit()
    return made


def ask(
    client: TestClient, headers: dict[str, str], code: str, key: str = "abaqus", **more: Any
) -> dict[str, Any]:
    got = client.post(
        "/api/fitting/card-updates",
        json={"items": [{"card_code": code, "format": key}], **more},
        headers=headers,
    )
    assert got.status_code == 200, got.text
    (one,) = got.json()
    return dict(one)


def test_새_카드가_없으면_최신이다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, card = make_card(db)
    got = ask(client, admin_headers, card.code)
    assert (got["state"], got["alert"], got["latest_code"]) == ("current", False, card.code)


def test_새_카드의_바뀐_값을_고른_단위로_적는다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    material, card = make_card(db)
    new = revise(db, card)
    got = ask(client, admin_headers, card.code)
    assert (got["state"], got["alert"], got["latest_code"]) == ("newer", True, new.code)
    assert got["material_name"] == material.record_name
    assert new.code in got["message"] and "재시험 TD" in got["message"]
    text = "\n".join(got["changes"])
    assert "205000 → 210000 MPa" in text
    assert "첫 점 440 → 455 MPa" in text and "끝 점" not in text
    si = "\n".join(ask(client, admin_headers, card.code, units="si")["changes"])
    assert "2.05e+11 → 2.1e+11 Pa" in si
    # 안 바뀐 값은 안 적는다.
    assert len(got["changes"]) == 2


@pytest.mark.parametrize("key", ["abaqus", "ansys_plastic", "dyna", "openradioss"])
def test_솔버에_들어가는_값이_같으면_알리지_않는다(
    client: TestClient, db: Session, admin_headers: dict[str, str], key: str
) -> None:
    _, card = make_card(db)
    revise(db, card, blocks=copy.deepcopy(card.blocks))
    got = ask(client, admin_headers, card.code, key)
    assert (got["state"], got["alert"], got["changes"]) == ("same", False, [])


def test_확정_카드를_넣었으면_새_초안은_알리지_않는다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, card = make_card(db)
    revise(db, card, status="draft")
    assert ask(client, admin_headers, card.code)["state"] == "current"


def test_방향이_다른_카드와_그_형식이_안_나오는_카드는_새_카드가_아니다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, card = make_card(db)
    revise(db, card, orientation="TD")
    revise(db, card, blocks={"elastic": card.blocks["elastic"]})
    assert ask(client, admin_headers, card.code)["state"] == "current"


def test_사용_중지된_카드는_대신할_것이_있든_없든_알린다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, card = make_card(db)
    card.status = "deprecated"
    db.commit()
    got = ask(client, admin_headers, card.code)
    assert (got["state"], got["alert"], got["latest_code"]) == ("stopped", True, None)
    new = revise(db, card)
    got = ask(client, admin_headers, card.code)
    assert (got["state"], got["latest_code"]) == ("stopped", new.code)
    assert "사용 중지" in got["message"] and got["changes"]


def test_모르는_카드가_섞여도_나머지는_답한다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    _, card = make_card(db)
    got = client.post(
        "/api/fitting/card-updates",
        json={
            "items": [
                {"card_code": "C-999999", "format": "abaqus"},
                {"card_code": card.code, "format": "abaqus"},
                {"card_code": card.code, "format": "gone"},
            ]
        },
        headers=admin_headers,
    )
    states = [(one["state"], one["alert"]) for one in got.json()]
    assert states == [("unknown", True), ("current", False), ("unknown", True)]


def test_알려_준_새_카드가_다시_찾으면_나오는_카드다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    material, card = make_card(db)
    for minutes in (3, 1, 2):
        revise(
            db,
            card,
            label=str(minutes),
            updated_at=datetime.now(UTC) + timedelta(minutes=minutes),
        )
    found = client.post(
        "/api/fitting/purpose-readiness",
        json={"material_ids": [str(material.id)]},
        headers=admin_headers,
    ).json()
    offered = {
        made["card_code"]
        for purpose in found[0]["purposes"]
        for solver in purpose["solvers"]
        for made in solver["formats"]
        if made["key"] == "abaqus"
    }
    assert offered == {ask(client, admin_headers, card.code)["latest_code"]}


# ── 플러그인 ──


@needs_tcl
def test_HyperMesh_모델에_남긴_번호로_견준다(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    address: str,  # noqa: F811
    tmp_path: Path,
) -> None:
    _, card = make_card(db)
    add = """
set row [lindex [::MatNexus::search ""] 0]
set format [lindex [::MatNexus::choices $row optistruct ""] 0]
puts [::MatNexus::register $row $format optistruct mm_n_tonne]
"""
    begin = connect(address, token(client, admin_headers)) + "set ::hm::mats {5}\n"
    out = tcl(
        tmp_path,
        begin
        + "puts [::MatNexus::check_text [::MatNexus::check mm_n_tonne]]\n"
        + add
        + "puts $::hm::meta\nputs [::MatNexus::check_text [::MatNexus::check mm_n_tonne]]\n",
    )
    assert "등록한 MatNexus 재료가 없습니다" in out
    assert f"6 {{MatNexus {{{card.code} optistruct_plastic}}}}" in out
    assert "모두 바꿀 것이 없습니다" in out and "안 나옵니다" not in out

    new = revise(db, card)
    out = tcl(
        tmp_path,
        begin + f"set ::hm::mats {{6 7}}\nset ::hm::names {{6 STEEL}}\n"
        f"set ::hm::meta {{6 {{MatNexus {{{card.code} optistruct_plastic}}}}"
        f" 7 {{MatNexus {{{new.code} optistruct_plastic}}}}}}\n"
        + "set found [::MatNexus::check mm_n_tonne]\n"
        + "puts [::MatNexus::alerts $found]\nputs [::MatNexus::check_text $found]\n",
    )
    assert out.startswith("1\n재료 2종 중 1종을 확인하세요.")
    assert "모델의 재료: 6 STEEL" in out and "205000 → 210000 MPa" in out
    # 메타데이터가 안 남는 판이면 등록은 하되 그렇다고 말한다.
    out = tcl(tmp_path, begin + "set ::hm::forget 1\n" + add)
    assert "등록했습니다" in out and "안 나옵니다" in out


@pytest.mark.parametrize(
    ("solver", "units", "key"),
    [("ansys", "StandardNMM", "ansys_plastic"), ("dyna", "nmm", "dyna")],
)
def test_Mechanical_은_지금_켜진_Commands_만_견준다(
    db: Session,
    server: Any,  # noqa: F811
    solver: str,
    units: str,
    key: str,
) -> None:
    _, card = make_card(db)
    api = mechanical_mock.api("LSDYNA" if solver == "dyna" else "ANSYS", units)
    host = mechanical.Mechanical(api)
    put(server, api, solver, key, count=2)
    used = host.registered()
    assert used == [("Cover", card.code, key), ("Rib", card.code, key)]
    new = revise(db, card)
    (one,) = mechanical.check(server, used, "mm_n_tonne")
    assert one["where"] == ["Cover", "Rib"] and one["latest_code"] == new.code
    lines = mechanical.check_lines([one], "바디")
    assert lines[0] == "재료 1종 중 1종을 확인하세요."
    assert "  바디: Cover, Rib" in lines
    # 한 바디에 다시 등록하면 그 바디의 앞엣것은 꺼져 안 나온다. 볼 것이 있는 재료가 앞이다.
    put(server, api, solver, key, count=1)
    assert sorted(host.registered()) == [("Cover", new.code, key), ("Rib", card.code, key)]
    found = mechanical.check(server, host.registered(), "mm_n_tonne")
    assert [(x["card_code"], x["alert"]) for x in found] == [
        (card.code, True),
        (new.code, False),
    ]


@pytest.mark.parametrize("describes", [True, False])
def test_Abaqus_는_재료의_설명으로_견준다(
    db: Session,
    unpacked: Any,  # noqa: F811
    window: Any,  # noqa: F811
    describes: bool,
) -> None:
    _, card = make_card(db)
    mdb, _, plugin = unpacked
    mdb.describes = describes
    # CI 는 영문 Windows 라 「→」 를 못 보인다. 다 보이는 PC 부터 본다.
    plugin.core.CODEC = "utf-8"
    pick(window, "abaqus")
    press(window, window.ID_ADD)
    assert "could not be kept" not in window.status.text
    where = "Model-1 / " + window.name.text
    assert plugin.registered() == [(where, card.code, "abaqus")]
    press(window, window.ID_CHECK)
    assert "are up to date" in window.checked.lines.items[0]

    revise(db, card)
    window.show()
    assert window.check.text == "Check model materials (1)"
    window.checked.on_again(None, 0, None)
    shown = "\n".join(window.checked.lines.items)
    assert where in shown and "205000 → 210000 MPa" in shown
    # 한글을 못 보이는 Windows — 새 카드가 무엇인지는 영어로 남는다(이슈 9).
    plugin.core.CODEC = "cp1252"
    window.checked.on_again(None, 0, None)
    shown = "\n".join(window.checked.lines.items)
    assert "A newer card with different values exists: C-" in shown
    assert plugin.core.fits(shown)


def test_견주지_못해도_찾기는_된다(
    db: Session,
    unpacked: Any,  # noqa: F811
    window: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_card(db)
    _, _, plugin = unpacked

    def broken() -> None:
        raise RuntimeError("no model")

    monkeypatch.setattr(plugin, "registered", broken)
    window.show()
    assert window.rows and "1 material(s)" in window.status.text
    press(window, window.ID_CHECK)
    assert "no model" in window.status.text
