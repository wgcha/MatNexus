"""CAE 프로그램에 붙이는 플러그인 꾸러미 — 지금은 HyperMesh 하나(ADR 0098).

    GET /fitting/plugins/hypermesh    `hypermesh/` 폴더를 zip 으로

플러그인은 카드 형식을 만들지 않는다. `GET /fitting/cards/{id}/export` 를 받아 HyperMesh 의
가져오기 명령에 넘긴다 — 웹에서 받은 파일과 같은 내용이 들어간다.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Response

from app.modules.accounts.models import User
from app.shared.auth import current_user

router = APIRouter(prefix="/fitting", tags=["fitting"])

HYPERMESH_DIR = Path(__file__).with_name("hypermesh")


@router.get("/plugins/hypermesh")
def hypermesh_plugin(
    server: str = Query(
        max_length=200,
        pattern=r"^https?://[A-Za-z0-9.\-\[\]:]+$",
        description="플러그인이 부를 이 서버의 주소. 화면이 제 주소를 준다.",
    ),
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
