"""Abaqus/CAE 플러그인 — 진짜 서버에 붙여 찾기부터 모델의 Materials 에 등록까지.

진짜 Abaqus 는 여기 없다. 여기서 지키는 것은 **조용히 틀리는 자리**다: Abaqus 가 모르는
키워드를 버려 반쪽 재료가 들어가는 것, 이미 있는 재료를 덮는 것, 절대온도 표가 섭씨 모델에
들어가는 것, 안 들어갔는데 등록했다고 하는 것.
"""

from __future__ import annotations

import io
import json
import sys
import tokenize
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import abaqus_mock as mock
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_bom_deck import make_card

from app.modules.fitting.plugin_routes import ABAQUS_DIR

PLUGIN = ("matnexus_core", "matnexus_kernel", "matnexus_plugin")


@pytest.fixture()
def unpacked(
    client: TestClient, admin_headers: dict[str, str], tmp_path: Path
) -> Iterator[tuple[mock.Mdb, mock.App, Any]]:
    """받은 zip 을 풀어 그대로 읽는다 — ASCII 로 바꾼 것이 도는지까지 본다."""
    got = client.get(
        "/api/fitting/plugins/abaqus",
        params={"server": "http://matnexus.local"},
        headers=admin_headers,
    )
    assert got.status_code == 200, got.text
    with zipfile.ZipFile(io.BytesIO(got.content)) as pack:
        pack.extractall(tmp_path)
    mdb = mock.Mdb()
    app = mock.install(mdb)
    sys.path.insert(0, str(tmp_path / "MatNexus"))
    try:
        import matnexus_plugin  # type: ignore[import-not-found]

        yield mdb, app, matnexus_plugin
    finally:
        sys.path.pop(0)
        for name in (*PLUGIN, *mock.NAMES):
            sys.modules.pop(name, None)


@pytest.fixture()
def window(
    client: TestClient,
    admin_headers: dict[str, str],
    unpacked: tuple[mock.Mdb, mock.App, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    """읽기 전용 토큰을 넣고 연 창. 통신만 시험 클라이언트로 바꿨다."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    made = client.post(
        "/api/auth/tokens", json={"name": "Abaqus", "read_only": True}, headers=admin_headers
    )
    assert made.status_code == 201, made.text

    def send(url: str, token: str, body: str | None) -> tuple[int, str]:
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        path = url.removeprefix("http://matnexus.local")
        got = client.request(
            "GET" if body is None else "POST", path, content=body, headers=headers
        )
        return got.status_code, got.content.decode("utf-8")

    _, app, _ = unpacked
    (button,) = app.buttons
    opened = button["object"].getFirstDialog()
    assert opened.config["server"] == "http://matnexus.local"
    opened.config["token"] = made.json()["token"]
    opened.server.send = send
    return opened


def press(window: Any, message: int) -> None:
    assert window.handlers[message](window, None, 0, None) == 1


def pick(window: Any, key: str) -> None:
    """SGARC440 을 찾아 고르고 그 형식을 고른다."""
    window.show()
    window.query.setText("SGARC")
    press(window, window.ID_FIND)
    window.list.at = 0
    press(window, window.ID_ROW)
    window.format.at = [one["key"] for one in window.offered].index(key)
    press(window, window.ID_FORMAT)


def rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line and not line.startswith("**")]


def test_꾸러미는_ASCII_이고_토큰이_없다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    path = "/api/fitting/plugins/abaqus"
    got = client.get(path, params={"server": "https://mnx:8000"}, headers=admin_headers)
    with zipfile.ZipFile(io.BytesIO(got.content)) as pack:
        files = {name: pack.read(name).decode("ascii") for name in pack.namelist()}
    assert sorted(files) == [
        "MatNexus/matnexus_core.py",
        "MatNexus/matnexus_kernel.py",
        "MatNexus/matnexus_plugin.py",
        "MatNexus/server.conf",
    ]
    assert files["MatNexus/server.conf"] == "server=https://mnx:8000\n"
    bad = client.get(path, params={"server": 'http://a"\nx=1'}, headers=admin_headers)
    assert bad.status_code == 422


def test_웹에서_받는_파일이_이름만_바뀌어_모델에_들어간다(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    unpacked: tuple[mock.Mdb, mock.App, Any],
    window: Any,
) -> None:
    _, card = make_card(db)
    mdb, _, _ = unpacked
    pick(window, "abaqus")
    assert window.add.on
    press(window, window.ID_ADD)
    assert "Added: " in window.status.text.replace("\n", " "), window.status.text
    web = client.get(
        f"/api/fitting/cards/{card.id}/export",
        params={"format": "abaqus", "units": "mm_n_tonne"},
        headers=admin_headers,
    )
    want, got = rows(web.content.decode("utf-8")), rows(mdb.read)
    assert got[0] == "*MATERIAL, NAME=" + window.name.text
    assert got[1:] == want[1:]
    # 재료 앞의 한 줄이 Abaqus 재료의 설명이 된다.
    assert mdb.read.startswith("** MatNexus ") and "format abaqus" in mdb.read
    # 임시 모델에 메시가 없으면 Abaqus 가 「Empty part」 경고를 낸다(이슈 9).
    assert mdb.warnings == []
    # 임시 모델은 안 남는다.
    assert list(mdb.models) == ["Model-1"]
    assert list(mdb.models["Model-1"].materials) == [window.name.text]


def test_같은_이름의_재료는_안_덮는다(
    db: Session, unpacked: tuple[mock.Mdb, mock.App, Any], window: Any
) -> None:
    make_card(db)
    mdb, _, _ = unpacked
    pick(window, "abaqus")
    # Abaqus 입력 파일은 대소문자를 안 가린다.
    mdb.models["Model-1"].materials[window.name.text.lower()] = "mine"
    press(window, window.ID_ADD)
    assert "already has a material" in window.status.text
    assert list(mdb.models["Model-1"].materials.values()) == ["mine"]
    window.name.setText("SGARC440_v2")
    press(window, window.ID_ADD)
    assert "SGARC440_v2" in mdb.models["Model-1"].materials


def test_Abaqus_가_버린_키워드가_있으면_등록하지_않는다(
    db: Session, unpacked: tuple[mock.Mdb, mock.App, Any], window: Any
) -> None:
    make_card(db)
    mdb, _, _ = unpacked
    mdb.drop = {"PLASTIC"}
    pick(window, "abaqus")
    press(window, window.ID_ADD)
    assert "*PLASTIC" in window.status.text and "Added" not in window.status.text
    assert list(mdb.models) == ["Model-1"]
    assert mdb.models["Model-1"].materials == {}


def test_커널이_답하지_않으면_등록했다고_하지_않는다(
    db: Session,
    unpacked: tuple[mock.Mdb, mock.App, Any],
    window: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_card(db)
    _, _, plugin = unpacked
    monkeypatch.setattr(plugin, "sendCommand", lambda _: None)
    pick(window, "abaqus")
    press(window, window.ID_ADD)
    assert "did not answer" in window.status.text


@pytest.mark.parametrize("name", ["1st", "재료", "a b", "a.b", "", "x" * 81])
def test_Abaqus_가_못_받는_이름은_막는다(
    unpacked: tuple[mock.Mdb, mock.App, Any], name: str
) -> None:
    _, _, plugin = unpacked
    with pytest.raises(plugin.core.Problem, match=r"starts with a letter"):
        plugin.register("*MATERIAL, NAME=x\n*DENSITY\n1.,\n", "Model-1", name, "")


def test_섭씨_모델에는_온도가_든_카드를_안_넣는다(
    unpacked: tuple[mock.Mdb, mock.App, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    mdb, _, plugin = unpacked
    mdb.models["C"] = mock.Model(-273.15)
    mdb.models["K"] = mock.Model(0.0)
    text = (
        "*MATERIAL, NAME=x\n*ELASTIC, TYPE=ISOTROPIC\n2.1E5, 0.3, 293.15\n1.7E5, 0.3, 673.15\n"
    )
    with pytest.raises(plugin.core.Problem) as caught:
        plugin.register(text, "C", "Steel", "")
    assert "Celsius" in caught.value.text
    assert mdb.models["C"].materials == {}
    plugin.register(text, "K", "Steel", "")
    assert "Steel" in mdb.models["K"].materials


def test_토큰이_틀리면_다시_발급하라고_하고_기록에_안_남긴다(
    unpacked: tuple[mock.Mdb, mock.App, Any], window: Any
) -> None:
    _, _, plugin = unpacked
    window.config["token"] = "mnx_pat_wrong"
    window.show()
    assert "token is not valid" in window.status.text
    assert "mnx_pat" not in plugin.report(window.config)
    assert json.dumps(plugin.core.LOG)


def test_한글을_못_보이는_Windows_에서도_열고_등록한다(
    db: Session,
    unpacked: tuple[mock.Mdb, mock.App, Any],
    window: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """이슈 9 — 영문 Windows 의 Abaqus 2022 는 한글 이름표를 받지 못하고 창이 안 열렸다."""
    make_card(db)
    mdb, _, plugin = unpacked
    monkeypatch.setattr(plugin.core, "CODEC", "cp1252")
    pick(window, "abaqus")
    press(window, window.ID_ADD)
    assert "Added: " in window.status.text.replace("\n", " "), window.status.text
    # 못 보이는 이름은 `?` 가 아니라 key 로 — 무엇을 고르는지 알아야 한다.
    assert window.purpose.items == ["All", "static", "drop", "vibration", "thermal", "forming"]
    assert window.format.items[0].startswith("abaqus")
    # 솔버가 읽는 줄은 하나도 안 빠진다.
    assert [x for x in window.file.items if not x.startswith("**")] == rows(window.text)
    press(window, window.ID_CHECK)
    everything = [
        *(window.status.text, window.warn.text),
        *(*window.list.items, *window.format.items, *window.units.items, *window.file.items),
        *window.checked.lines.items,
    ]
    assert all(plugin.core.fits(one) for one in everything)
    window.query.setText("??")
    press(window, window.ID_FIND)
    assert "cannot pass Korean" in window.status.text
    assert mdb.models["Model-1"].materials


def test_창에_적는_글은_ASCII_다() -> None:
    """한글 이름표가 다시 들어오면 위의 PC 에서 `?` 로 보인다."""
    for path in ABAQUS_DIR.glob("*.py"):
        for token in tokenize.generate_tokens(io.StringIO(path.read_text("utf-8")).readline):
            if token.type == tokenize.STRING and not token.string.startswith('"""'):
                assert token.string.isascii(), (path.name, token.start, token.string)
