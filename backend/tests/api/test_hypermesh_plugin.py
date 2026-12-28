"""HyperMesh 플러그인 — 꾸러미와, HyperMesh 를 흉내 낸 Tcl 에서 찾기부터 등록까지.

진짜 HyperMesh 는 여기 없다. 여기서 지키는 것은 **조용히 틀리는 자리**다: 웹에서 받는 파일과
다른 내용이 들어가는 것, 이미 있는 재료 · 곡선 번호를 덮는 것, 못 읽었는데 등록했다고 하는 것.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_bom_deck import make_card

from app.modules.fitting.plugin_routes import HYPERMESH_DIR

MOCK = Path(__file__).resolve().parents[1] / "hypermesh_mock.tcl"
TCLSH = shutil.which("tclsh")
needs_tcl = pytest.mark.skipif(TCLSH is None, reason="tclsh 가 없다")


def token(client: TestClient, headers: dict[str, str]) -> str:
    made = client.post(
        "/api/auth/tokens", json={"name": "HyperMesh", "read_only": True}, headers=headers
    )
    assert made.status_code == 201, made.text
    return str(made.json()["token"])


@pytest.fixture()
def address(client: TestClient) -> Iterator[str]:
    """같은 앱을 진짜 포트에 — 플러그인은 제 손으로 HTTP 를 부른다."""
    server = uvicorn.Server(
        uvicorn.Config(
            client.app, host="127.0.0.1", port=0, log_level="warning", lifespan="off"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    until = time.monotonic() + 15
    while not server.started and time.monotonic() < until:
        time.sleep(0.02)
    assert server.started
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(10)


def tcl(tmp_path: Path, script: str, home: Path = HYPERMESH_DIR) -> str:
    assert TCLSH is not None
    path = tmp_path / "run.tcl"
    path.write_text(
        "fconfigure stdout -encoding utf-8 -translation lf\n"
        f"source -encoding utf-8 {{{MOCK.as_posix()}}}\n"
        f"source {{{(home / 'init.tcl').as_posix()}}}\n" + script,
        encoding="utf-8",
        newline="\n",
    )
    done = subprocess.run(
        # 안 적으면 시스템 인코딩으로 읽어, 한글을 모르는 Windows 에서 견주는 글이 깨진다.
        [TCLSH, "-encoding", "utf-8", str(path)],
        capture_output=True,
        timeout=60,
        env={**os.environ, "APPDATA": str(tmp_path), "TEMP": str(tmp_path)},
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return done.stdout.decode("utf-8")


def connect(address: str, secret: str) -> str:
    return (
        f"dict set ::MatNexus::config server {address}\n"
        f"dict set ::MatNexus::config token {secret}\n"
    )


def test_꾸러미에_서버_주소가_적히고_토큰은_없다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    got = client.get(
        "/api/fitting/plugins/hypermesh",
        params={"server": "http://matnexus.local:8000"},
        headers=admin_headers,
    )
    assert got.status_code == 200, got.text
    with zipfile.ZipFile(io.BytesIO(got.content)) as pack:
        names = {name.removeprefix("MatNexus/") for name in pack.namelist()}
        assert {
            "extension.xml",
            "ribbon.xml",
            "init.tcl",
            "matnexus.png",
            "README.txt",
        } <= names
        assert pack.read("MatNexus/server.conf") == b"server=http://matnexus.local:8000\n"
    bad = client.get(
        "/api/fitting/plugins/hypermesh",
        params={"server": "http://a\ntoken=x"},
        headers=admin_headers,
    )
    assert bad.status_code == 422


@needs_tcl
def test_받은_꾸러미가_서버_주소를_읽으며_불러와진다(
    client: TestClient, admin_headers: dict[str, str], tmp_path: Path
) -> None:
    """소스 폴더에는 `server.conf` 가 없어, 그것을 읽다 멈추는 결함이 사내에서야 보였다."""
    got = client.get(
        "/api/fitting/plugins/hypermesh",
        params={"server": "http://matnexus.local:8030"},
        headers=admin_headers,
    )
    with zipfile.ZipFile(io.BytesIO(got.content)) as pack:
        pack.extractall(tmp_path)
    out = tcl(tmp_path, "puts [dict get $::MatNexus::config server]\n", tmp_path / "MatNexus")
    assert out == "http://matnexus.local:8030\n"


def test_HyperMesh_가_시스템_인코딩으로_읽는_파일은_ASCII_다() -> None:
    for name in ("init.tcl", "matnexus.tcl", "extension.xml", "ribbon.xml"):
        (HYPERMESH_DIR / name).read_bytes().decode("ascii")


def assert_same_radioss(web: str, got: str) -> None:
    """머리만 HyperMesh 가 읽는 꼴(이슈 9)이고, 재료 · 곡선 줄은 웹의 파일과 같다."""
    head, body = web.split("/UNIT/1\n")
    name, titles, units, rest = body.split("\n", 3)
    comments = head.splitlines()[1:]
    expected = [
        "#RADIOSS STARTER",
        *(f"##{line.lstrip('#')}" for line in [*comments, "/UNIT/1", name, titles, units]),
        "/BEGIN",
        "#Runname",
        "MatNexus",
        "#   Invers      Irun",
        "      2024         0",
        "#    Input_mass_unit   Input_length_unit     Input_time_unit",
        units,
        "#     Work_mass_unit    Work_length_unit      Work_time_unit",
        units,
    ]
    assert got.splitlines()[: len(expected)] == expected
    # 단위 블록이 없어졌으므로 그것을 가리키는 번호도 없다. 나머지는 한 글자도 안 다르다.
    kept = got.splitlines()[len(expected) :]
    changed = [
        (old, new) for old, new in zip(rest.splitlines(), kept, strict=True) if old != new
    ]
    assert changed and all(
        old == f"{new}/1" and old.startswith(("/MAT/", "/HEAT/MAT/")) for old, new in changed
    )


@needs_tcl
def test_모든_Radioss_형식의_머리를_HyperMesh_꼴로_바꾼다(tmp_path: Path) -> None:
    heads = ["/MAT/LAW1/7/1", "/MAT/LAW36/7/1", "/MAT/LAW42/7/1", "/HEAT/MAT/7/1"]
    rows = [f"{unit:>20}" * 3 for unit in ("Mg", "kg")]
    for index, (head, row) in enumerate((h, r) for h in heads for r in rows):
        web = (
            f"#RADIOSS STARTER\n# 재료 A\n/UNIT/1\nMNX\n#  MU_M\n{row}\n"
            f"{head}\nA/1\n#  RHO_I\n 1.0\n/FUNCT/7\n 0 1\n/END\n"
        )
        source = tmp_path / f"{index}.rad"
        source.write_bytes(web.encode())
        got = tcl(
            tmp_path,
            f"set f [open {{{source.as_posix()}}} rb]\nset data [read $f]\nclose $f\n"
            "fconfigure stdout -translation binary\n"
            "puts -nonewline [::MatNexus::hypermesh_radioss $data]\n",
        )
        assert_same_radioss(web, got)


@needs_tcl
@pytest.mark.parametrize(
    ("profile", "solver", "key", "reader"),
    [
        ("OptiStruct {}", "optistruct", "optistruct_plastic", r"#optistruct\optistruct"),
        ("RadiossBlock Radioss2026", "openradioss", "openradioss", r"#radioss\radiossblk"),
    ],
)
def test_찾아서_등록하면_웹과_같은_파일이_들어간다(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    address: str,
    tmp_path: Path,
    profile: str,
    solver: str,
    key: str,
    reader: str,
) -> None:
    _, card = make_card(db)
    out = tcl(
        tmp_path,
        connect(address, token(client, admin_headers))
        + f"set ::hm::profile {{{profile}}}\n"
        + "set ::hm::mats {1 5}\nset ::hm::curves {6 71 800}\n"
        + """
set rows [::MatNexus::search SGARC]
set solver [::MatNexus::model_solver]
set format [lindex [::MatNexus::choices [lindex $rows 0] $solver ""] 0]
puts "$solver [dict get $format key]"
puts [::MatNexus::register [lindex $rows 0] $format $solver mm_n_tonne]
puts $::hm::mats
lassign [lindex $::hm::calls 0] reader data
puts $reader
set f [open [file join $::env(TEMP) got.bin] wb]
puts -nonewline $f $data
close $f
""",
    ).splitlines()
    assert out[0] == f"{solver} {key}"
    # 6 은 곡선이, 7 은 71(재료 7 의 표 자리)이, 8 은 800(재료 8 의 함수 자리)이 막는다.
    assert "재료 번호 9" in out[1] and "다릅니다" not in out[1]
    assert out[2] == "1 5 9"
    assert out[3] == reader
    web = client.get(
        f"/api/fitting/cards/{card.id}/export",
        params={"format": key, "units": "mm_n_tonne", "mid": 9},
        headers=admin_headers,
    )
    got = (tmp_path / "got.bin").read_bytes()
    if solver == "openradioss":
        assert_same_radioss(web.content.decode(), got.decode())
        return
    assert got == web.content


@needs_tcl
def test_못_읽은_파일을_등록했다고_하지_않는다(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    address: str,
    tmp_path: Path,
) -> None:
    make_card(db)
    out = tcl(
        tmp_path,
        connect(address, token(client, admin_headers))
        + """
set row [lindex [::MatNexus::search ""] 0]
set format [lindex [::MatNexus::choices $row optistruct ""] 0]
set ::hm::broken 1
puts [catch {::MatNexus::register $row $format optistruct mm_n_tonne} why]
puts [string match "*재료를 만들지 못했습니다*파일 > 가져오기*" $why]
set ::hm::profile {Abaqus Standard3D}
puts [catch {::MatNexus::register $row $format optistruct mm_n_tonne} why]
puts $why
dict set ::MatNexus::config token mnx_pat_wrong
puts [catch {::MatNexus::search ""} why]
puts [string match "*토큰이 유효하지*" $why]
puts [string match "*mnx_pat_*" [::MatNexus::report]]
""",
    ).splitlines()
    assert out == ["1", "1", "1", "지금 모델의 솔버와 다른 카드입니다.", "1", "1", "0"]


@needs_tcl
def test_https_는_curl_로_부르고_토큰을_명령줄에_안_싣는다(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    address: str,
    tmp_path: Path,
) -> None:
    if shutil.which("curl") is None:
        pytest.skip("curl 이 없다")
    material, _ = make_card(db)
    secret = token(client, admin_headers)
    body = f'{{"material_ids":["{material.id}"]}}'
    out = tcl(
        tmp_path,
        f"set got [::MatNexus::fetch_curl {address}/api/fitting/purpose-readiness {secret} "
        f"{{{body}}}]\n"
        "puts [lindex $got 0]\n"
        "set row [lindex [::MatNexus::json "
        "[encoding convertfrom utf-8 [lindex $got 1]]] 0]\n"
        "puts [dict get $row material_name]\n",
    ).splitlines()
    assert out == ["200", "SGARC440_-_1.2"]


def test_읽는_법이_적힌_솔버는_전부_있는_솔버다() -> None:
    """`readers.tcl` 의 이름이 `purposes.json` 의 솔버 key 와 어긋나면 등록이 막힌다."""
    from app.modules.fitting import purposes

    text = (HYPERMESH_DIR / "readers.tcl").read_text(encoding="utf-8")
    # 엔진 파일을 읽지 않는다(2026-12-28 요청). 끝의 빈칸이 없으면 HyperMesh 가 못 알아본다.
    assert '"~D01_OPTION 0 "' in text
    named = {line.split()[1] for line in text.splitlines() if line.startswith("set ")}
    assert named == {"optistruct", "openradioss"}
    assert named <= {solver.key for one in purposes.load() for solver in one.solvers}
