"""플러그인 셋이 함께 쓰는 `common.conf`(ADR 0109).

여기서 지키는 것은 **조용히 틀리는 자리**다: 한 서버의 토큰이 다른 서버로 가는 것, 단위를
바꿨을 뿐인데 예전 토큰이 사라지는 것, 한 프로그램이 적은 파일을 다른 프로그램이 못 읽는 것.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_hypermesh_plugin import TCLSH, needs_tcl

from app.modules.fitting.plugin_routes import ABAQUS_DIR, HYPERMESH_DIR, MECHANICAL_SCRIPT

OWN = {
    "hypermesh": "hypermesh.conf",
    "mechanical": "mechanical.conf",
    "abaqus": "abaqus.conf",
}
KEYS = ("server", "token", "units", "purpose")


class Program:
    """한 프로그램의 설정 읽기 · 저장. HyperMesh 는 Tcl 이라 부를 때마다 새로 띄운다."""

    def __init__(self, name: str, home: Path) -> None:
        self.name, self.home = name, home
        self.folder = home / "MatNexus"

    def python(self) -> Any:
        path = (
            MECHANICAL_SCRIPT if self.name == "mechanical" else ABAQUS_DIR / "matnexus_core.py"
        )
        spec = importlib.util.spec_from_file_location(f"settings_{self.name}", path)
        assert spec is not None and spec.loader is not None
        made: Any = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(made)
        return made

    def tcl(self, script: str) -> str:
        assert TCLSH is not None
        path = self.home / "run.tcl"
        core = (HYPERMESH_DIR / "core.tcl").as_posix()
        path.write_text(
            f"namespace eval ::MatNexus {{variable home {{{self.home.as_posix()}}}}}\n"
            f"source -encoding utf-8 {{{core}}}\n{script}",
            encoding="utf-8",
        )
        done = subprocess.run(
            [TCLSH, "-encoding", "utf-8", str(path)],
            capture_output=True,
            timeout=60,
            env={**os.environ, "APPDATA": str(self.home)},
            check=False,
        )
        assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
        return done.stdout.decode("utf-8")

    def load(self) -> dict[str, str]:
        if self.name == "hypermesh":
            script = "".join(f"puts [dict get $::MatNexus::config {key}]\n" for key in KEYS)
            return dict(zip(KEYS, self.tcl(script).splitlines(), strict=True))
        return dict(self.python().load_config())

    def save(self, call: str, **changed: str) -> None:
        if self.name == "hypermesh":
            script = "".join(
                f"dict set ::MatNexus::config {key} {{{value}}}\n"
                for key, value in changed.items()
            )
            self.tcl(script + f"::MatNexus::{call}\n")
            return
        plugin = self.python()
        getattr(plugin, call)({**plugin.load_config(), **changed})

    def write(self, name: str, text: str) -> None:
        self.folder.mkdir(exist_ok=True)
        (self.folder / name).write_bytes(text.encode("utf-8"))

    def read(self, name: str) -> bytes:
        path = self.folder / name
        return path.read_bytes() if path.exists() else b""


@pytest.fixture(params=[pytest.param("hypermesh", marks=needs_tcl), "mechanical", "abaqus"])
def program(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Program:
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return Program(request.param, tmp_path)


def test_설정에서_저장하면_함께_쓰는_파일에_적고_제_파일의_토큰은_지운다(
    program: Program,
) -> None:
    own = OWN[program.name]
    program.write(own, "server=http://old\ntoken=mnx_pat_old\nunits=mm\npurpose=static\n")
    program.save("save_connection", server="http://new:8010", token="mnx_pat_new")
    assert program.read("common.conf") == b"server=http://new:8010\ntoken=mnx_pat_new\n"
    assert program.read(own) == b"units=mm\npurpose=static\n"
    assert program.load() == {
        "server": "http://new:8010",
        "token": "mnx_pat_new",
        "units": "mm",
        "purpose": "static",
    }


def test_함께_쓰는_파일이_이기고_단위는_제_파일의_것이다(program: Program) -> None:
    program.write(OWN[program.name], "server=http://old\ntoken=mnx_pat_old\nunits=mm\n")
    # 메모장으로 고친 파일 · 주석 · 모르는 키 · 뒤에 붙은 /api/.
    program.write(
        "common.conf",
        "\ufeffserver = http://new:8010/api/\r\n# 메모\r\nmore=1\r\ntoken=mnx_pat_new \r\n",
    )
    got = program.load()
    assert (got["server"], got["token"], got["units"]) == (
        "http://new:8010",
        "mnx_pat_new",
        "mm",
    )


@pytest.mark.parametrize("half", ["token=mnx_pat_new\n", "server=http://new\ntoken=\n"])
def test_반쪽인_파일은_섞지_않고_제_예전_파일을_쓴다(program: Program, half: str) -> None:
    program.write(OWN[program.name], "server=http://old\ntoken=mnx_pat_old\n")
    program.write("common.conf", half)
    got = program.load()
    assert (got["server"], got["token"]) == ("http://old", "mnx_pat_old")


def test_단위만_바꾸면_예전_토큰이_남고_함께_쓰는_파일은_안_생긴다(program: Program) -> None:
    own = OWN[program.name]
    program.write(own, "server=http://old\ntoken=mnx_pat_old\nunits=mm\n")
    program.save("save_config", units="si")
    assert program.read(own) == b"server=http://old\ntoken=mnx_pat_old\nunits=si\n"
    assert program.read("common.conf") == b""


def test_토큰이_비면_함께_쓰는_파일을_건드리지_않는다(program: Program) -> None:
    program.write("common.conf", "server=http://a\ntoken=mnx_pat_a\n")
    program.save("save_connection", token="")
    assert program.read("common.conf") == b"server=http://a\ntoken=mnx_pat_a\n"


@pytest.mark.parametrize(
    ("given", "want"),
    [
        ("http://api", "http://api"),
        ("http://api/api/", "http://api"),
        ("https://hub/matnexus/", "https://hub/matnexus"),
    ],
)
def test_서버_주소는_끝의_api_만_뗀다(program: Program, given: str, want: str) -> None:
    program.write("common.conf", f"server={given}\ntoken=mnx_pat_a\n")
    assert program.load()["server"] == want


def test_토큰이_안_통하면_그새_바뀐_공통_토큰으로_한_번만_더_부른다(program: Program) -> None:
    """다른 프로그램에서 토큰을 새로 넣었는데 켜져 있던 창이 옛 토큰을 들고 있는 경우."""
    program.write("common.conf", "server=http://a\ntoken=mnx_pat_old\n")
    if program.name == "hypermesh":
        new = (program.folder / "common.conf").as_posix()
        out = program.tcl(
            "set ::asked {}\n"
            "proc ::MatNexus::fetch_http {url token body} {\n"
            "    lappend ::asked $token\n"
            '    return [list [expr {$token eq "mnx_pat_new" ? 200 : 401}] ok]\n'
            "}\n"
            "package provide http 2.9\n"
            "puts [catch {::MatNexus::fetch /x}]\n"
            f"set f [open {{{new}}} w]\nputs $f server=http://a\nputs $f token=mnx_pat_new\n"
            "close $f\nputs [::MatNexus::fetch /x]\nputs $::asked\n"
        )
        assert out.splitlines() == ["1", "ok", "mnx_pat_old mnx_pat_old mnx_pat_new"]
        return
    plugin = program.python()
    asked = []

    def send(url: str, token: str, body: str | None) -> tuple[int, str]:
        asked.append(token)
        return (200, json.dumps("ok")) if token == "mnx_pat_new" else (401, "{}")

    server = plugin.Server(plugin.load_config(), send)
    with pytest.raises(plugin.Problem):
        server.fetch("/x")
    program.write("common.conf", "server=http://a\ntoken=mnx_pat_new\n")
    assert server.read("/x") == "ok"
    assert asked == ["mnx_pat_old", "mnx_pat_old", "mnx_pat_new"]
