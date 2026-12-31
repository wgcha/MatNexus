"""역공학 처리 — **굽힘시험의 단추 하나에서 카드까지**(ADR 0110).

준비    등록된 치수 · 롤러 · 재료 값을 모으고, 없는 것만 묻는다
등록    합격 기준에 들면 그 시험의 처리 결과 한 벌이 생긴다 — 채택은 사람이 한다
사슬    채택 → 경화식을 맞출 수 있는 묶음 → 카드 → MAT_024 덱. 카드 코드는 그대로다
되살리기 워커가 죽으면 다른 워커가 이어받는다

형상 · 재료값은 모두 지어낸 것이다. 해석은 matfit 의 가상 솔버로 돈다.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.modules.composite import law as law_book
from app.modules.composite import services, worker
from app.modules.composite.models import InverseRun
from app.modules.processing.models import ProcessingResult
from app.modules.tests import services as test_services
from app.modules.tests.definitions import ensure_builtin_test_types
from app.modules.tests.models import TestRun, TestType
from matcore.inverse import three_point

SPAN, WIDTH, THICK = 0.030, 0.010, 0.0015
ROLLERS = {"support_radius": 0.002, "nose_radius": 0.002}
URL = "/api/composite/inverse-runs"


def _tra(*, straight: bool = False, fast: bool = False) -> bytes:
    """처짐계가 있는 3점 굽힘 파일 — 탄성 70 GPa 로 오르다 눕는다. `fast` 는 저장 빈도가 높은
    기록 — 앞 30행이 0 이고 0.001 mm 눈금이라 같은 처짐이 이어진다."""
    x = np.linspace(0, 0.002, 4000 if fast else 200)
    slope = 4 * 70e9 * WIDTH * THICK**3 / SPAN**3
    limit = 1.4 * 2 * 150e6 * WIDTH * THICK**2 / (3 * SPAN)
    y = slope * x
    if not straight:
        y = y / (1 + (y / limit) ** 4) ** 0.25 * (1 + 20 * x)
    if fast:
        x = np.r_[np.zeros(30), np.round(x / 1e-6) * 1e-6]
        y = np.r_[np.zeros(30), y]
    rows = "\n".join(
        f"{b:.8g},{a * 1.02e3:.8g},{a * 1e3:.8g}" for a, b in zip(x, y, strict=True)
    )
    return (
        '"Flexural strength",1,"MPa"\n'
        '"Standard force","Standard travel","Deflection"\n'
        '"N","mm","mm"\n' + rows + "\n"
    ).encode()


@pytest.fixture(autouse=True)
def solver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """가상 솔버를 켠다. matfit 이 쓰는 폴더도 시험 폴더로 돌린다."""
    settings = get_settings()
    monkeypatch.setattr(settings, "inverse_solver", "mock")
    monkeypatch.setattr(settings, "inverse_work_dir", tmp_path / "inverse")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    for name in ("SETTINGS", "LIBRARY", "MACHINE_PROFILE"):
        monkeypatch.setenv(f"AP_PKG_MATFIT_{name}", "")


def _bend(
    client: TestClient,
    db: Session,
    headers: dict[str, str],
    *,
    data: bytes | None = None,
    dimensions: dict[str, float] | None = None,
    material: dict[str, Any] | None = None,
) -> str:
    ensure_builtin_test_types(db)
    db.commit()
    made = client.post(
        "/api/materials",
        json={
            "family": "Metal",
            "category": "Sheet",
            "grade": f"BEND-{uuid.uuid4().hex[:6]}",
            "poisson_ratio": 0.33,
            "density": 2700,
            **(material or {}),
        },
        headers=headers,
    )
    assert made.status_code == 201, made.text
    sample = client.post(
        f"/api/materials/{made.json()['id']}/samples", json={}, headers=headers
    ).json()
    specimen = client.post(
        f"/api/samples/{sample['id']}/specimens", json={"orientation": "NA"}, headers=headers
    )
    assert specimen.status_code == 201, specimen.text
    created = client.post(
        "/api/test-runs",
        data={
            "specimen_id": specimen.json()["id"],
            "test_type": "flexural",
            "conditions": "{}",
        },
        files={"file": ("bend.tra", data or _tra())},
        headers=headers,
    )
    assert created.status_code == 202, created.text
    run_id = str(created.json()["id"])
    assert test_services.parse_run(db, uuid.UUID(run_id)) == "parsed"
    run = db.get(TestRun, uuid.UUID(run_id))
    assert run is not None
    run.dimensions = (
        {"width": WIDTH, "thickness": THICK, "span": SPAN, "total_length": 0.050}
        if dimensions is None
        else dimensions
    )
    db.commit()
    return run_id


def _ready(client: TestClient, headers: dict[str, str], run_id: str) -> dict[str, Any]:
    got = client.get(f"{URL}/readiness", params={"test_run_id": run_id}, headers=headers)
    assert got.status_code == 200, got.text
    return dict(got.json())


def _start(
    client: TestClient, headers: dict[str, str], run_id: str, **body: Any
) -> dict[str, Any]:
    made = client.post(
        URL,
        json={"test_run_id": run_id, "law": "swift", "inputs": ROLLERS, **body},
        headers=headers,
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


def _refused(
    client: TestClient, headers: dict[str, str], run_id: str, **body: Any
) -> tuple[str, str]:
    got = client.post(
        URL,
        json={"test_run_id": run_id, "law": "swift", "inputs": ROLLERS, **body},
        headers=headers,
    )
    assert got.status_code >= 400, got.text
    return got.json()["error"]["code"], got.json()["error"]["message"]


class Test준비:
    def test_등록된_값은_출처와_함께_오고_롤러만_비어_있다(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        ready = _ready(client, admin_headers, _bend(client, db, admin_headers))
        assert ready["applies"] and ready["problem"] is None
        inputs = {one["key"]: one for one in ready["inputs"]}
        assert inputs["span"]["value"] == pytest.approx(SPAN)
        assert inputs["span"]["source"] == "이 시험 파일"
        assert inputs["density"]["value"] == pytest.approx(2700)
        assert [key for key, one in inputs.items() if one["value"] is None] == list(ROLLERS)
        assert [one["key"] for one in ready["laws"]] == ["swift", "hs"]
        # 재료 전문가가 곡선을 보고 식을 고르고 까닭을 말한다.
        assert ready["suggested_laws"] and ready["law_reasons"]
        assert ready["simulated_solver"] is True

    def test_굽힘이_아니면_단추가_없다(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        run_id = _bend(client, db, admin_headers)
        run = db.get(TestRun, uuid.UUID(run_id))
        tensile = db.scalar(select(TestType).where(TestType.key == "tensile"))
        assert run is not None and tensile is not None
        run.test_type_id = tensile.id
        db.commit()
        assert _ready(client, admin_headers, run_id)["applies"] is False

    def test_4점_굽힘은_까닭을_말한다(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        run_id = _bend(
            client,
            db,
            admin_headers,
            dimensions={"width": WIDTH, "thickness": THICK, "span": SPAN, "load_span": 0.01},
        )
        assert "3점 굽힘만" in _ready(client, admin_headers, run_id)["problem"]

    def test_솔버가_없으면_꺼진다(
        self,
        client: TestClient,
        db: Session,
        admin_headers: dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        run_id = _bend(client, db, admin_headers)
        monkeypatch.setattr(get_settings(), "inverse_solver", "off")
        assert "LS-DYNA" in _ready(client, admin_headers, run_id)["problem"]
        assert _refused(client, admin_headers, run_id)[0] == "MNX-COMPOSITE-0003"

    def test_운영에서는_가상_솔버가_안_켜진다(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """가상 솔버의 값이 카드로 나가면 그럴듯한 엉터리다."""
        monkeypatch.setattr(get_settings(), "app_env", "production")
        assert services.solver_problem() is not None


class Test시작:
    def test_롤러를_넣으면_시험에_남아_다음에는_안_묻는다(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        run_id = _bend(client, db, admin_headers)
        made = _start(client, admin_headers, run_id)
        assert (made["status"], made["law_source"]) == ("queued", "person")
        assert made["geometry_source"] == "specimen"
        assert made["engine_version"] and len(made["engine_commit"]) == 40
        ready = _ready(client, admin_headers, run_id)
        assert ready["active_run_id"] == made["id"]
        assert all(one["value"] is not None for one in ready["inputs"])

    def test_등록된_값은_덮지_않는다(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        run_id = _bend(client, db, admin_headers)
        made = _start(client, admin_headers, run_id, inputs={**ROLLERS, "width": 0.5})
        assert next(one for one in made["inputs"] if one["key"] == "width")[
            "value"
        ] == pytest.approx(WIDTH)

    def test_못_돌릴_것은_줄을_서기_전에_거절한다(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        run_id = _bend(client, db, admin_headers)
        code, said = _refused(client, admin_headers, run_id, inputs={})
        assert code == "MNX-COMPOSITE-0005" and "받침 롤러 반지름" in said
        in_mm = {"support_radius": 2.0, "nose_radius": 2.0}
        assert _refused(client, admin_headers, run_id, inputs=in_mm)[0] == "MNX-COMPOSITE-0008"
        assert db.get(TestRun, uuid.UUID(run_id)).conditions == {}  # type: ignore[union-attr]

        straight = _bend(client, db, admin_headers, data=_tra(straight=True))
        code, said = _refused(client, admin_headers, straight)
        assert code == "MNX-COMPOSITE-0007" and "항복" in said

    def test_같은_시험은_한_번에_하나만(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        run_id = _bend(client, db, admin_headers)
        first = _start(client, admin_headers, run_id)
        assert _refused(client, admin_headers, run_id)[0] == "MNX-COMPOSITE-0010"
        stopped = client.post(f"{URL}/{first['id']}/cancel", headers=admin_headers)
        assert stopped.json()["status"] == "cancelled"
        _start(client, admin_headers, run_id)
        again = client.post(f"{URL}/{first['id']}/cancel", headers=admin_headers)
        assert again.json()["error"]["code"] == "MNX-COMPOSITE-0012"

    def test_판정이_없으면_사람이_골라야_한다(
        self,
        client: TestClient,
        db: Session,
        admin_headers: dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(law_book, "judge", lambda **_: None)
        run_id = _bend(client, db, admin_headers)
        assert _ready(client, admin_headers, run_id)["suggested_laws"] == []
        assert _refused(client, admin_headers, run_id, law=None)[0] == "MNX-COMPOSITE-0006"

    def test_치수를_방금_받았으면_그_값으로_판정한다(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        run_id = _bend(
            client, db, admin_headers, dimensions={"thickness": THICK, "span": SPAN}
        )
        assert _ready(client, admin_headers, run_id)["suggested_laws"] == []
        typed = {**ROLLERS, "width": WIDTH, "total_length": 0.050}
        made = _start(client, admin_headers, run_id, law=None, inputs=typed)
        assert made["law_source"] == "expert" and made["law_reasons"]

    def test_판정이_있으면_그_식과_까닭을_남긴다(
        self,
        client: TestClient,
        db: Session,
        admin_headers: dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """식 · 까닭 · 판정 원문이 실행 기록에 남는다."""
        verdict = law_book.Verdict(
            laws=("hs", "swift"),
            reasons=("기울기가 눕습니다.",),
            starts={"hs": {"hs_p": 0.7}},
            record={"trend": "converging"},
        )
        monkeypatch.setattr(law_book, "judge", lambda **_: verdict)
        run_id = _bend(client, db, admin_headers)
        assert _ready(client, admin_headers, run_id)["suggested_laws"] == ["hs", "swift"]
        made = _start(client, admin_headers, run_id, law=None)
        assert made["laws"] == ["hs", "swift"]
        assert (made["law_source"], made["law_reasons"]) == ("expert", ["기울기가 눕습니다."])
        assert made["jobs_total"] == 90
        saved = db.get(InverseRun, uuid.UUID(made["id"]))
        assert saved is not None and saved.law_verdict is not None
        assert saved.law_verdict["trend"] == "converging"
        assert saved.law_verdict["starts"]["hs"] == {"hs_p": 0.7}


class Test끝까지:
    def test_단추에서_LS_DYNA_덱까지(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        run_id = _bend(client, db, admin_headers)
        # 앞서 한 손계산 처리 — 굽힘 강도 · 탄성률을 채택해 둔다.
        steps = [
            {
                "plugin": "flexural.engineering",
                "options": {
                    "support_span": "@specimen_span",
                    "width": "@specimen_width",
                    "thickness": "@specimen_thickness",
                },
            },
            {"plugin": "flexural.modulus", "options": {"method": "chord"}},
        ]
        stored = client.post(
            "/api/processing/results",
            json={"test_run_id": run_id, "steps": steps},
            headers=admin_headers,
        )
        assert stored.status_code == 201, stored.text
        client.post(
            f"/api/processing/results/{stored.json()['id']}/adopt", headers=admin_headers
        )

        made = _start(client, admin_headers, run_id)
        assert worker.run_once(db) is True
        done = client.get(f"{URL}/{made['id']}", headers=admin_headers).json()
        assert done["status"] == "done", done["message"]
        [trial] = done["trials"]
        assert trial["status"] == "passed"
        assert len(trial["measured"]["x"]) > 10 and len(trial["simulated"]["x"]) > 10
        assert {one["key"] for one in trial["coefficients"]} == {
            "static_e",
            "swift_k",
            "swift_e0",
            "swift_n",
        }
        assert any(one["key"] == "youngs_modulus" for one in done["inputs"])

        result = db.get(ProcessingResult, uuid.UUID(done["result_id"]))
        assert result is not None
        values = {one["key"]: one["value"] for one in result.scalars}
        # 굽힘 처리의 값이 함께 있어야 채택을 바꿔도 등가 E 카드가 안 끊긴다.
        assert {"youngs_modulus", "flexural_modulus"} <= values.keys()
        assert any("검증 전" in one["message"] for one in result.warnings)
        assert any("가상 솔버" in one["message"] for one in result.warnings)
        run = db.get(TestRun, uuid.UUID(run_id))
        assert run is not None and str(run.adopted_result_id) == stored.json()["id"]
        listed = client.get(
            f"/api/processing/results?test_run_id={run_id}", headers=admin_headers
        )
        assert listed.status_code == 200, listed.text
        assert "역공학 처리" in listed.text

        adopted = client.post(
            f"/api/processing/results/{done['result_id']}/adopt",
            params={"confirm_warnings": True},
            headers=admin_headers,
        )
        assert adopted.status_code == 200, adopted.text
        stats = client.get(
            f"/api/statistics/materials/{done['material_id']}", headers=admin_headers
        ).json()
        [group] = stats["groups"]
        assert group["fittable"] is True and group["fit_blocks"] == ["hardening"]
        card = client.post(
            "/api/fitting/cards",
            json={
                "material_id": done["material_id"],
                "test_type_key": "flexural",
                "orientation": "NA",
                "label": "역공학",
            },
            headers=admin_headers,
        )
        assert card.status_code == 201, card.text
        deck = client.get(
            f"/api/fitting/cards/{card.json()['id']}/export",
            params={"format": "dyna"},
            headers=admin_headers,
        )
        assert deck.status_code == 200, deck.text
        assert "*MAT_PIECEWISE_LINEAR_PLASTICITY" in deck.text or "*MAT_024" in deck.text

    def test_앞이_0_인_파일도_끝까지_맞춘다(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        run_id = _bend(client, db, admin_headers, data=_tra(fast=True))
        ready = _ready(client, admin_headers, run_id)
        assert ready["problem"] is None and ready["suggested_laws"]
        made = _start(client, admin_headers, run_id)
        assert worker.run_once(db) is True
        done = client.get(f"{URL}/{made['id']}", headers=admin_headers).json()
        assert done["status"] == "done", done["message"]
        assert max(done["trials"][0]["measured"]["x"]) == pytest.approx(0.002, rel=0.01)

    def test_기준_밖이면_등록하지_않고_비교는_남긴다(
        self,
        client: TestClient,
        db: Session,
        admin_headers: dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        out = three_point.Outcome(
            status="blocked",
            law="swift",
            message="하중-처짐 오차가 기준을 넘었습니다.",
            jobs_done=40,
            coefficients={"static_e": 7e10},
            youngs_modulus=7e10,
            strain=(0.0, 1.0),
            stress=(1e8, 2e8),
            measured=((0.0, 1e-3), (0.0, 10.0)),
            simulated=((0.0, 1e-3), (0.0, 13.0)),
            metrics=(
                {
                    "name": "max_load",
                    "observed": 10.0,
                    "simulated": 13.0,
                    "si_unit": "N",
                    "error_pct": 30.0,
                },
            ),
        )
        monkeypatch.setattr(three_point, "run", lambda *_a, **_k: out)
        made = _start(client, admin_headers, _bend(client, db, admin_headers))
        assert worker.run_once(db) is True
        got = client.get(f"{URL}/{made['id']}", headers=admin_headers).json()
        assert (got["status"], got["result_id"]) == ("blocked", None)
        assert got["trials"][0]["simulated"]["y"] == [0.0, 13.0]
        assert "기준" in got["message"]


def _passed(law: str, error: float) -> three_point.Outcome:
    return three_point.Outcome("passed", law, metrics=({"error_pct": error},))


def test_식_둘의_차이가_작으면_전문가가_먼저_꼽은_것을_지킨다() -> None:
    """Hockett-Sherby 는 계수가 하나 많아 늘 조금은 더 잘 맞는다."""
    assert services.best_of([_passed("swift", 5.0), _passed("hs", 4.0)]).law == "swift"
    assert services.best_of([_passed("swift", 9.0), _passed("hs", 4.0)]).law == "hs"


def test_곡선을_곧바로_판정에_넘긴다() -> None:
    """멈추지 않고 오르는 인장 곡선 — 인장을 먼저 보고, 시작값은 matfit 단위로 온다."""
    strain = np.linspace(0.002, 0.3, 80)
    tensile = law_book.TensileCurve(
        "인장", strain.tolist(), (600e6 * (0.01 + strain) ** 0.25).tolist()
    )
    x = np.linspace(0, 0.002, 200)
    found = law_book.judge(
        deflection=x.tolist(),
        force=(1e5 * x).tolist(),
        span=SPAN,
        width=WIDTH,
        thickness=THICK,
        youngs_modulus=None,
        tensile=[tensile],
    )
    assert found is not None and found.laws[0] == "swift"
    assert found.starts["swift"]["swift_k"] == pytest.approx(600, rel=0.05)
    assert found.record["evidence"]


class Test워커:
    def test_할_일이_없으면_쉰다(self, db: Session) -> None:
        assert worker.run_once(db) is False

    def test_실패하면_세_번까지_다시_한다(
        self,
        client: TestClient,
        db: Session,
        admin_headers: dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def broken(*_a: Any, **_k: Any) -> None:
            raise RuntimeError("디스크가 찼습니다")

        monkeypatch.setattr(three_point, "run", broken)
        made = _start(client, admin_headers, _bend(client, db, admin_headers))
        seen = []
        for _ in range(3):
            assert worker.run_once(db) is True
            seen.append(client.get(f"{URL}/{made['id']}", headers=admin_headers).json())
        assert [one["status"] for one in seen] == ["queued", "queued", "failed"]
        assert "디스크가 찼습니다" in seen[-1]["message"]
        assert worker.run_once(db) is False

    def test_멈춘_워커의_것을_이어받는다(
        self, client: TestClient, db: Session, admin_headers: dict[str, str]
    ) -> None:
        made = _start(client, admin_headers, _bend(client, db, admin_headers))
        first = services.claim_next(db, worker_id="a")
        assert first is not None and str(first.id) == made["id"]
        assert services.claim_next(db, worker_id="b") is None  # 살아 있으면 안 뺏는다
        first.heartbeat_at = datetime.now(UTC) - timedelta(minutes=10)
        db.commit()
        again = services.claim_next(db, worker_id="b")
        assert again is not None and again.worker_id == "b" and again.attempts == 2

    def test_도는_중에_멈추면_취소로_끝난다(
        self,
        client: TestClient,
        db: Session,
        admin_headers: dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        made = _start(client, admin_headers, _bend(client, db, admin_headers))

        def run(_work: Path, setup: three_point.Setup, _solver: Any, tick: Any) -> Any:
            assert tick(3) is False
            stopped = client.post(f"{URL}/{made['id']}/cancel", headers=admin_headers)
            assert stopped.json()["cancel_requested"] is True
            assert stopped.json()["jobs_done"] == 3
            assert tick(4) is True
            return three_point.Outcome("cancelled", setup.law, "사람이 멈췄습니다.", 4)

        monkeypatch.setattr(three_point, "run", run)
        assert worker.run_once(db) is True
        got = client.get(f"{URL}/{made['id']}", headers=admin_headers).json()
        assert (got["status"], got["can_cancel"]) == ("cancelled", False)


def test_목록은_상태와_시험으로_거른다(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    run_id = _bend(client, db, admin_headers)
    made = _start(client, admin_headers, run_id)
    _start(client, admin_headers, _bend(client, db, admin_headers))

    def ids(**params: Any) -> list[str]:
        got = client.get(URL, params=params, headers=admin_headers)
        assert got.status_code == 200, got.text
        return [one["id"] for one in got.json()["items"]]

    assert len(ids()) == 2 == len(ids(status="active"))
    assert ids(test_run_id=run_id) == [made["id"]]
    assert ids(status="done") == []
    assert client.get(URL, params={"status": "?"}, headers=admin_headers).status_code == 422


def test_실행_파일과_MPI_가_안_맞으면_단추가_까닭을_말한다(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exe = tmp_path / "ls-dyna_mpp_s_R17_impi2019.exe"
    mpi = tmp_path / "Microsoft MPI" / "mpiexec.exe"
    mpi.parent.mkdir()
    exe.touch()
    mpi.touch()
    settings = get_settings()
    monkeypatch.setattr(settings, "inverse_solver", "lsdyna")
    monkeypatch.setattr(settings, "inverse_solver_exe", str(exe))
    monkeypatch.setattr(settings, "inverse_solver_mpiexec", str(mpi))
    said = _ready(client, admin_headers, _bend(client, db, admin_headers))["problem"]
    assert "Intel MPI 용" in said


def test_코어_수와_실행_파일은_처음_돌_때의_것을_끝까지_쓴다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """이어서 도는 사이에 설정이 바뀌어도 한 역추정 안에서는 같은 코어 수여야 한다."""
    settings = get_settings()
    monkeypatch.setattr(settings, "inverse_solver_exe", r"D:\dyna\ls-dyna_mpp_s_R17_msmpi.exe")
    monkeypatch.setattr(settings, "inverse_solver_ncpu", 4)
    item = InverseRun(solver="lsdyna", engine={"version": "0", "commit": "0"})
    assert services._solver(item).ncpu == 4
    monkeypatch.setattr(settings, "inverse_solver_ncpu", 8)
    assert services._solver(item).ncpu == 4
    assert item.engine["executable"] == "ls-dyna_mpp_s_R17_msmpi.exe"
