"""CAE 프로그램에 붙이는 플러그인 꾸러미 — HyperMesh(ADR 0098) · Ansys Mechanical(ADR 0099) ·
Abaqus/CAE(ADR 0100).

    GET /fitting/plugins/hypermesh    `hypermesh/` 폴더를 zip 으로
    GET /fitting/plugins/mechanical   `mechanical/MatNexus.py` 를 스크립트 하나로
    GET /fitting/plugins/abaqus       `abaqus_cae/` 폴더를 zip 으로

플러그인은 카드 형식을 만들지 않는다. `GET /fitting/cards/{id}/export` 를 받아 그
프로그램에 넘긴다 — 웹에서 받은 파일과 같은 내용이 들어간다.
"""

from __future__ import annotations

import io
import tokenize
import zipfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.modules.accounts.models import User
from app.shared.auth import current_user

router = APIRouter(prefix="/fitting", tags=["fitting"])

HYPERMESH_DIR = Path(__file__).with_name("hypermesh")
MECHANICAL_SCRIPT = Path(__file__).with_name("mechanical") / "MatNexus.py"
#: 폴더 이름이 `abaqus` 가 아닌 것은 Abaqus 가 주는 모듈 이름과 겹치지 않게 하려는 것이다.
ABAQUS_DIR = Path(__file__).with_name("abaqus_cae")

#: 이 서버의 주소. 받은 파일 안에 그대로 적히므로 주소에 쓰는 글자만 받는다.
ServerAddress = Annotated[
    str,
    Query(
        max_length=200,
        pattern=r"^https?://[A-Za-z0-9.\-\[\]:]+$",
        description="플러그인이 부를 이 서버의 주소. 화면이 제 주소를 준다.",
    ),
]


@router.get("/plugins/hypermesh")
def hypermesh_plugin(
    server: ServerAddress,
    _: User = Depends(current_user),
) -> Response:
    """플러그인 zip. **토큰은 싣지 않는다** — 받은 파일을 동료에게 넘기면 자격까지 넘어간다."""
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as pack:
        for path in sorted(HYPERMESH_DIR.iterdir()):
            pack.writestr(f"MatNexus/{path.name}", path.read_bytes())
        pack.writestr("MatNexus/server.conf", f"server={server}\n")
    return Response(
        content=made.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MatNexus_HyperMesh.zip"'},
    )


def ascii_source(source: str) -> str:
    """한글이 든 파이썬을 뜻이 같은 ASCII 로 — `u"..."` 는 `\\uXXXX` 로, 주석과 문서글은 뺀다.

    Mechanical 의 편집기가 파일을 어느 인코딩으로 읽을지 우리가 정할 수 없다. 한글 Windows 의
    CP949 로 읽히면 화면 글자가 깨지고, 주석 끝의 줄바꿈까지 삼켜 다음 줄이 사라질 수 있다.
    """
    lines = source.splitlines(keepends=True)
    found = [
        token
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type in (tokenize.STRING, tokenize.COMMENT) and not token.string.isascii()
    ]
    # 뒤에서부터 — 앞의 자리가 안 밀린다.
    for token in reversed(found):
        made = ""
        if token.type == tokenize.STRING:
            made = '""""""'
            if token.string.startswith("u"):
                made = token.string.encode("ascii", "backslashreplace").decode("ascii")
        (top, left), (bottom, right) = token.start, token.end
        head, tail = lines[top - 1][:left], lines[bottom - 1][right:]
        lines[top - 1 : bottom] = [head + made + tail]
    return "".join(line.rstrip() + "\n" for line in "".join(lines).splitlines())


@router.get("/plugins/mechanical")
def mechanical_plugin(
    server: ServerAddress,
    _: User = Depends(current_user),
) -> Response:
    """Ansys Mechanical 스크립트 하나. **토큰은 싣지 않는다**(HyperMesh 와 같다)."""
    text = ascii_source(MECHANICAL_SCRIPT.read_bytes().decode("utf-8").replace("\r\n", "\n"))
    before, after = text.split('\nSERVER = u""\n')
    return Response(
        content=f'{before}\nSERVER = u"{server}"\n{after}'.encode(),
        media_type="text/x-python",
        headers={"Content-Disposition": 'attachment; filename="MatNexus_Mechanical.py"'},
    )


@router.get("/plugins/abaqus")
def abaqus_plugin(
    server: ServerAddress,
    _: User = Depends(current_user),
) -> Response:
    """Abaqus/CAE 플러그인 zip. **토큰은 싣지 않는다**(HyperMesh 와 같다).

    파이썬은 ASCII 로 — Abaqus 2023 까지의 Python 2.7 과 그 뒤의 3.10 이 함께 읽는다.
    """
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as pack:
        for path in sorted(ABAQUS_DIR.glob("*.py")):
            text = ascii_source(path.read_bytes().decode("utf-8").replace("\r\n", "\n"))
            pack.writestr(f"MatNexus/{path.name}", text)
        pack.writestr("MatNexus/server.conf", f"server={server}\n")
    return Response(
        content=made.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MatNexus_Abaqus.zip"'},
    )
