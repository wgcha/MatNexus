"""Ansys Mechanical 플러그인 — 진짜 서버에 붙여 찾기부터 바디에 등록까지.

진짜 Mechanical 은 여기 없다. 여기서 지키는 것은 **조용히 틀리는 자리**다: 웹에서 받는 파일과
다른 내용이 들어가는 것, 남의 재료 번호를 덮는 것, `*END` 가 남아 나머지 입력이 버려지는 것,
단위계 · 온도가 어긋난 채 들어가는 것, 안 들어갔는데 등록했다고 하는 것.
"""

from __future__ import annotations

import ast
import importlib.util
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import mechanical_mock as mock
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_bom_deck import make_card

from app.modules.fitting.plugin_routes import MECHANICAL_SCRIPT


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("matnexus_mechanical", MECHANICAL_SCRIPT)
    assert spec is not None and spec.loader is not None
    made = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(made)
    return made


plugin: Any = _load()


def _program(source: str) -> str:
    """문서글을 뺀 구문 나무."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
            and ast.get_docstring(node, clean=False) is not None
        ):
            node.body = node.body[1:]
    return ast.dump(tree)


@pytest.fixture(autouse=True)
def _whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    yield
    mock.Snippet.broken = False


@pytest.fixture()
def server(client: TestClient, admin_headers: dict[str, str]) -> Any:
    """읽기 전용 토큰으로 부르는 플러그인의 서버. 통신만 시험 클라이언트로 바꿨다."""
    made = client.post(
        "/api/auth/tokens", json={"name": "Ansys", "read_only": True}, headers=admin_headers
    )
    assert made.status_code == 201, made.text

    def send(url: str, token: str, body: str | None) -> tuple[int, str]:
        path = url.removeprefix("http://matnexus.local")
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        got = client.request(
            "GET" if body is None else "POST", path, content=body, headers=headers
        )
        return got.status_code, got.content.decode("utf-8")

    config = {"server": "http://matnexus.local/", "token": made.json()["token"]}
    return plugin.Server(config, send)


def put(server: Any, api: Any, solver: str, key: str, count: int = 1) -> tuple[str, list[Any]]:
    host = plugin.Mechanical(api)
    row = server.search("SGARC")[0]
    found = next(one for one in plugin.choices(row, solver, "") if one["key"] == key)
    bodies = host.bodies()[:count]
    said = plugin.register(server, host, row, found, solver, "mm_n_tonne", bodies)
    return str(said), bodies


def web(client: TestClient, headers: dict[str, str], card: Any, key: str, mid: int) -> str:
    got = client.get(
        f"/api/fitting/cards/{card.id}/export",
        params={"format": key, "units": "mm_n_tonne", "mid": mid},
        headers=headers,
    )
    assert got.status_code == 200, got.text
    return str(got.content.decode("utf-8"))


def test_스크립트에_서버_주소가_적히고_토큰은_없다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    path = "/api/fitting/plugins/mechanical"
    got = client.get(path, params={"server": "http://mnx:8000"}, headers=admin_headers)
    assert got.status_code == 200, got.text
    # 편집기가 어느 인코딩으로 읽어도 같은 프로그램이다 — ASCII 이고, 뜻은 원본과 같다.
    text = got.content.decode("ascii")
    original = MECHANICAL_SCRIPT.read_bytes().decode("utf-8")
    assert _program(text) == _program(
        original.replace('SERVER = u""', 'SERVER = u"http://mnx:8000"')
    )
    bad = client.get(path, params={"server": 'http://a"\nx=1'}, headers=admin_headers)
    assert bad.status_code == 422


def test_APDL_은_재료_번호_한_줄만_matid_로_바뀐다(
    client: TestClient, db: Session, admin_headers: dict[str, str], server: Any
) -> None:
    _, card = make_card(db)
    said, bodies = put(server, mock.api(), "ansys", "ansys_plastic", count=2)
    assert "바디 2개" in said
    want = web(client, admin_headers, card, "ansys_plastic", 1).splitlines()
    for body in bodies:
        (snippet,) = body.Children
        got = snippet.Input.splitlines()
        changed = [(a, b) for a, b in zip(want, got, strict=True) if a != b]
        assert changed == [("MNX_MAT = 1", "MNX_MAT = matid")]


def test_LS_DYNA_는_KEYWORD_와_END_만_빠지고_바디마다_번호가_다르다(
    client: TestClient, db: Session, admin_headers: dict[str, str], server: Any
) -> None:
    _, card = make_card(db)
    api = mock.api("LSDYNA", "nmm")
    _, bodies = put(server, api, "dyna", "dyna", count=2)
    for body, mid in zip(bodies, (90001, 90002), strict=True):
        (snippet,) = body.Children
        got = snippet.Input.splitlines()
        want = web(client, admin_headers, card, "dyna", mid).splitlines()
        assert got[0].startswith("*MAT_")
        assert "*END" not in got and got[-1].strip()
        assert sorted(got) == sorted(x for x in want if x not in ("*KEYWORD", "*END"))
        # 자료 줄과 키워드의 차례는 그대로다.
        assert [x for x in got if x[0] != "$"] == [
            x for x in want if x[0] != "$" and x not in ("*KEYWORD", "*END")
        ]
    # 다시 넣으면 새 번호를 쓰고, 앞의 것은 지우지 않고 끈다.
    said, _ = put(server, api, "dyna", "dyna")
    assert "1개는 껐습니다" in said
    old, new = bodies[0].Children
    assert (old.Suppressed, new.Suppressed) == (True, False)
    assert "90003" in new.Input


def test_곡선_번호가_남은_자리는_다시_안_쓴다() -> None:
    api = mock.api("LSDYNA", "nmm")
    host = plugin.Mechanical(api)
    host.bodies()[2].AddCommandSnippet().Input = "*DEFINE_CURVE\n   9000101\n"
    assert host.free_mids(2) == [90002, 90003]
    # 억제한 바디의 번호도 — 다시 켜면 겹친다.
    host.bodies()[2].Suppressed = True
    assert len(host.bodies()) == 2
    assert host.free_mids(1) == [90002]


def test_사람이_넣은_Commands_와_열_재료는_안_끈다(db: Session, server: Any) -> None:
    make_card(db)
    api = mock.api()
    body = plugin.Mechanical(api).bodies()[0]
    mine = body.AddCommandSnippet()
    mine.Name, mine.Input = "My commands", "TBDELE,ALL,matid"
    thermal = body.AddCommandSnippet()
    thermal.Name, thermal.Input = "MatNexus X [ansys_thermal]", "MP,KXX,matid,1"
    put(server, api, "ansys", "ansys_elastic")
    put(server, api, "ansys", "ansys_plastic")
    assert [one.Suppressed for one in body.Children] == [False, False, True, False]


def test_넣은_글이_바뀌거나_솔버가_다르면_남기지_않는다(db: Session, server: Any) -> None:
    make_card(db)
    api = mock.api()
    mock.Snippet.broken = True
    with pytest.raises(plugin.Problem) as caught:
        put(server, api, "ansys", "ansys_plastic")
    assert "받은 파일과 다릅니다" in caught.value.text
    assert plugin.Mechanical(api).bodies()[0].Children == []
    with pytest.raises(plugin.Problem, match=r"."):
        put(server, api, "dyna", "dyna")


def test_토큰이_틀리면_다시_발급하라고_한다(server: Any) -> None:
    server.config["token"] = "mnx_pat_wrong"
    with pytest.raises(plugin.Problem) as caught:
        server.search("")
    assert "토큰이 유효하지" in caught.value.text
    assert "mnx_pat" not in "".join(plugin.LOG)


def test_절대온도_카드는_섭씨_모델에_안_들어간다() -> None:
    text = "MNX_MAT = 1\nTBDELE,ALL,MNX_MAT\nMPTEMP\nMPTEMP,1,293.15\n"

    class Canned:
        def deck(self, *_: object) -> str:
            return text

    row, found = {"material_name": "PC"}, {"key": "ansys_temperature"}

    def run(temperature: str) -> str:
        host = plugin.Mechanical(mock.api(temperature=temperature))
        bodies = host.bodies()[:1]
        return str(plugin.register(Canned(), host, row, found, "ansys", "mm_n_tonne", bodies))

    with pytest.raises(plugin.Problem) as caught:
        run("Celsius")
    assert "Kelvin" in caught.value.text
    assert "등록했습니다" in run("Kelvin")


@pytest.mark.parametrize(
    "line",
    [
        "MPTEMP,1,293.15",
        "TBTEMP,293.15",
        "MP,REFT,MNX_MAT,293.15",
        "TB,SHIFT,MNX_MAT,1,3,WLF",
        "TB,CREEP,MNX_MAT,1,4,8",
        "TB,RATE,MNX_MAT,,,ANAND",
    ],
)
def test_온도가_든_명령을_안다(line: str) -> None:
    assert plugin.ABSOLUTE.search("MP,EX,MNX_MAT,1\n" + line)


def test_온도가_없는_명령은_안_막는다() -> None:
    assert not plugin.ABSOLUTE.search("MPTEMP\nTB,RATE,MNX_MAT,,,PERZYNA\nMP,EX,MNX_MAT,1")


@pytest.mark.parametrize(
    ("name", "solver", "triple"),
    [
        ("StandardNMM", "ansys", ("tonne", "mm", "s")),
        ("ConsistentNMM", "ansys", ("tonne", "mm", "s")),
        ("StandardNMMton", "ansys", ("tonne", "mm", "s")),
        ("StandardKNMS", "ansys", ("tonne", "mm", "s")),
        ("StandardMKS", "ansys", ("kg", "m", "s")),
        ("StandardUMKS", "ansys", None),
        ("StandardBIN", "ansys", None),
        ("nmm", "dyna", ("tonne", "mm", "s")),
        ("mks", "dyna", ("kg", "m", "s")),
        ("μmks", "dyna", None),
        ("mm,ms,kg", "dyna", ("kg", "mm", "ms")),
    ],
)
def test_모델의_단위계(name: str, solver: str, triple: tuple[str, str, str] | None) -> None:
    assert plugin.unit_triple(name, solver) == triple


def test_단위계는_솔버가_읽는_자리에서_읽는다() -> None:
    api = mock.api("Mechanical APDL", "StandardMKS")
    host = plugin.Mechanical(api)
    assert (host.solver(), host.units("ansys")) == ("ansys", ["StandardMKS"])
    settings = api.DataModel.Project.Model.Analyses[0].AnalysisSettings
    settings.SolverUnits, settings.SolverUnitSystem = "Manual", "ConsistentNMM"
    assert host.units("ansys") == ["ConsistentNMM"]
    dyna = plugin.Mechanical(mock.api("LS-DYNA", "mks"))
    assert (dyna.solver(), dyna.units("dyna")) == ("dyna", ["mks"])


def test_고른_바디는_트리와_화면에서_읽는다() -> None:
    api = mock.api()
    host = plugin.Mechanical(api)
    cover, rib, plate = host.bodies()
    api.DataModel.Tree.ActiveObjects = [rib.Parent]
    assert host.picked() == [rib.ObjectId, plate.ObjectId]
    api.DataModel.Tree.ActiveObjects = []
    api.SelectionManager.CurrentSelection.Ids = [cover.GetGeoBody().Id]
    assert host.picked() == [cover.ObjectId]
