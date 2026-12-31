"""저장 빈도가 높은 시험 파일 — 움직이기 전 몇 행이 0, 0, 0 이고 같은 변위가 여러 행 이어진다
(2026-12-31).

pkg_matfit 이 이런 파일을 못 읽었다(그쪽 PR 172). 여기서는 올리기 · 곡선 · 기본 처리가 앞의
0 이 없는 파일과 같은 값을 내는지 본다. 「역공학 처리」 는 `test_composite_inverse.py` 에 있다.

형상 · 재료값은 모두 지어낸 것이다.
"""

from __future__ import annotations

import uuid
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.modules.processing import default_run
from app.modules.tests import services as test_services
from app.modules.tests.definitions import ensure_builtin_test_types
from app.modules.tests.models import TestRun
from matcore.readers import profile

IDLE = 25
POINTS = 3000
#: 장비가 적는 변위 눈금(mm).
TICK = 0.001


def _curve(kind: str) -> tuple[Any, Any, str]:
    """(변위 mm, 하중 N, 변위 열 이름)."""
    if kind == "flexural":
        x = np.linspace(0, 2, POINTS)
        line, limit = 350.0 * x, 100.0
        return x, line / (1 + (line / limit) ** 4) ** 0.25 * (1 + 0.02 * x), "Deflection"
    if kind == "compression":
        x = np.linspace(0, 7, POINTS)
        return x, 20 * x / (1 + x) + 0.001 * x**5, "Standard travel"
    x = np.linspace(0, 10, POINTS)  # 표점 50 mm, 10 mm² — 200 GPa, 300 MPa 에서 항복
    line = 200e3 * (x / 50) * 10
    y = line / (1 + (line / 3000) ** 4) ** 0.25 * (1 + 1.2 * np.minimum(x / 50, 0.15))
    return x, y * (1 - 8 * np.maximum(x / 50 - 0.15, 0) ** 1.5), "Standard travel"


def _rows(kind: str, *, idle: bool) -> tuple[list[tuple[float, float, float]], str]:
    x, y, name = _curve(kind)
    x = np.round(x / TICK) * TICK
    still = np.zeros(IDLE if idle else 0)
    x, y = np.r_[still, x], np.r_[still, y]
    seconds = np.arange(len(x)) * 0.001
    return list(zip(seconds.tolist(), y.tolist(), x.tolist(), strict=True)), name


def _tra(kind: str, *, idle: bool) -> bytes:
    rows, name = _rows(kind, idle=idle)
    head = f'"Test time","Standard force","{name}"\n"s","N","mm"\n'
    return (head + "\n".join(f"{a:.3f},{b:.6g},{c:.3f}" for a, b, c in rows)).encode()


DIMENSIONS = {
    "tensile": {"gauge_length": 0.05, "width": 0.01, "thickness": 0.001, "area": 1e-5},
    "flexural": {"width": 0.01, "thickness": 0.0015, "span": 0.03},
    "compression": {"height": 0.01, "area": 4e-4},
}


def _run(
    client: TestClient, db: Session, headers: dict[str, str], kind: str, data: bytes
) -> TestRun:
    ensure_builtin_test_types(db)
    db.commit()
    material = client.post(
        "/api/materials",
        json={"family": "Metal", "category": "Sheet", "grade": f"IDLE-{uuid.uuid4().hex[:6]}"},
        headers=headers,
    ).json()
    sample = client.post(
        f"/api/materials/{material['id']}/samples", json={}, headers=headers
    ).json()
    specimen = client.post(
        f"/api/samples/{sample['id']}/specimens", json={"orientation": "NA"}, headers=headers
    ).json()
    created = client.post(
        "/api/test-runs",
        data={"specimen_id": specimen["id"], "test_type": kind, "conditions": "{}"},
        files={"file": ("idle.tra", data)},
        headers=headers,
    )
    assert created.status_code == 202, created.text
    run = db.get(TestRun, uuid.UUID(created.json()["id"]))
    assert run is not None
    assert test_services.parse_run(db, run.id) == "parsed", run.parse_error
    run.dimensions = DIMENSIONS[kind]
    db.commit()
    return run


@pytest.mark.parametrize("kind", ["tensile", "flexural", "compression"])
def test_앞이_0_이어도_곡선과_기본_처리가_같다(
    client: TestClient, db: Session, admin_headers: dict[str, str], kind: str
) -> None:
    found: list[dict[str, float]] = []
    for idle in (False, True):
        run = _run(client, db, admin_headers, kind, _tra(kind, idle=idle))
        axis = "deflection" if kind == "flexural" else "displacement"
        shown = client.get(
            f"/api/test-runs/{run.id}/curve",
            params={"x": axis, "y": "force"},
            headers=admin_headers,
        )
        assert shown.status_code == 200, shown.text
        points = shown.json()["points"]
        assert max(one[0] for one in points) == pytest.approx(_curve(kind)[0][-1] / 1e3)
        assert max(one[1] for one in points) == pytest.approx(_curve(kind)[1].max(), rel=1e-3)

        done = default_run.attempt(db, run, kind).done
        assert done is not None
        assert not done[0].failures
        found.append({one.key: one.value for one in done[0].scalars})
    assert found[1] == pytest.approx(found[0], rel=1e-6)


def test_장비_형식으로_읽는_CSV_도_앞의_0_을_버리지_않는다() -> None:
    rows, _ = _rows("flexural", idle=True)
    text = "Time,Load,Deflection\n(s),(N),(mm)\n" + "\n".join(
        f"{a:.3f},{b:.6g},{c:.3f}" for a, b, c in rows
    )
    parsed = profile.apply(
        {
            "match": {"extensions": [".csv"]},
            "columns": {"Load": {"channel": "force"}, "Deflection": {"channel": "deflection"}},
        },
        text.encode(),
    )
    [curve] = parsed.curves
    force = next(one for one in curve.channels if one.key == "force")
    assert len(force.values) == IDLE + POINTS
    assert force.values[: IDLE + 1] == (0.0,) * (IDLE + 1)
