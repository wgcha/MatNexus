"""역공학 한 건을 준비하고, 돌리고, 결과로 등록한다(ADR 0110).

    readiness   이 시험을 돌릴 수 있나 — 값이 어디서 왔고 무엇이 모자라나
    create      기록을 만든다(대기)
    claim_next  워커가 집는다 — 멈춘 워커의 것도 다시 집는다
    execute     돌리고, 합격 기준에 들면 처리 결과 한 벌을 등록한다

**계산은 `matcore.inverse` 가 부르는 matfit 이 한다.** 여기는 등록된 값을 모으고 결과를 적는다.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PureWindowsPath
from typing import Any

import numpy as np
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.modules.composite import law as law_book
from app.modules.composite.models import ACTIVE, InverseRun
from app.modules.materials.models import Material, Sample, Specimen
from app.modules.processing.models import ProcessingResult
from app.modules.tests.models import TestRun, TestType
from app.shared import curvedata, filestore, specimen_size
from app.shared.errors import AppError, NotFound
from matcore import curves, runtime
from matcore.inverse import engine, launch, three_point
from matcore.parsers import Channel

logger = logging.getLogger(__name__)

TEST_TYPE = "flexural"

#: 심장 박동이 이만큼 없으면 그 워커는 죽은 것으로 본다. 도는 동안은 2초마다 뛴다.
STALE_AFTER = timedelta(minutes=5)
MAX_ATTEMPTS = 3
#: 판정에 보는 인장 시험 수 — 최근 것부터.
MAX_TENSILE = 5

PLUGIN = "inverse.three_point_bend"
LABEL = "역공학 처리 (3점 굽힘)"

#: 계수의 이름과 단위.
COEFFICIENTS: dict[str, tuple[str, str, str | None]] = {
    "static_e": ("탄성계수 E", "Pa", "stress"),
    "swift_k": ("K", "Pa", "stress"),
    "swift_e0": ("ε₀", "1", None),
    "swift_n": ("n", "1", None),
    "sigma_y": ("초기 항복 응력", "Pa", "stress"),
    "hs_sat": ("포화 응력", "Pa", "stress"),
    "hs_m": ("m", "1", None),
    "hs_p": ("p", "1", None),
}


@dataclass(frozen=True)
class Input:
    key: str
    label: str
    value: float | None
    si_unit: str
    dimension: str | None
    source: str | None
    kept_in: str = "test"

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "value": self.value,
            "si_unit": self.si_unit,
            "dimension": self.dimension,
            "source": self.source,
            "kept_in": self.kept_in,
        }


#: 시편 치수 — 규격 칸의 이름과 같다. 빠진 값은 이 시험의 치수(`TestRun.dimensions`)에 적는다.
_SIZES = {
    "width": "시편 폭",
    "thickness": "시편 두께",
    "span": "지지 스팬",
    "total_length": "시편 전체 길이",
}
#: 롤러 — 시험 조건의 이름과 같다(`tests.definitions`).
_ROLLERS = {"support_radius": "받침 롤러 반지름", "nose_radius": "누름 롤러 반지름"}
#: 재료 값. 물어서 받은 것은 이 실행에만 적는다 — 재료의 값은 재료 화면에서 근거와 함께 적는다.
_MATERIAL = {
    "density": ("밀도", "kg/m3", "density"),
    "poisson_ratio": ("포아송비", "1", None),
}


def material_of(db: Session, run: TestRun) -> Material | None:
    specimen = db.get(Specimen, run.specimen_id)
    sample = db.get(Sample, specimen.sample_id) if specimen else None
    return db.get(Material, sample.material_id) if sample else None


def is_flexural(db: Session, run: TestRun) -> bool:
    kind = db.get(TestType, run.test_type_id)
    return kind is not None and kind.key == TEST_TYPE


def solver_problem() -> str | None:
    """이 서버가 해석을 돌릴 수 있는가. 못 돌리면 까닭."""
    settings = get_settings()
    if settings.inverse_solver == "lsdyna":
        if settings.inverse_solver_command or not settings.inverse_solver_exe:
            return None
        return launch.problem(settings.inverse_solver_exe, settings.inverse_solver_mpiexec)
    if settings.inverse_solver == "mock" and settings.app_env != "production":
        return None
    return (
        "이 서버에 해석 프로그램(LS-DYNA)이 연결되어 있지 않습니다 — 시스템 관리자가 "
        "INVERSE_SOLVER 를 설정해야 합니다."
    )


def gather(db: Session, run: TestRun) -> tuple[list[Input], str | None]:
    """`(넣을 값, 못 돌리는 까닭)`. **등록된 값을 먼저 쓴다** — 없는 칸만 화면이 묻는다."""
    specimen = db.get(Specimen, run.specimen_id)
    if specimen is None:
        return [], "이 시험의 시편을 찾을 수 없습니다."
    sizes = specimen_size.sizes_of(db, specimen, run.dimensions or {})
    found = {one.key: one for one in sizes.items if one.value and one.value > 0}
    if found.get("load_span"):
        return [], "4점 굽힘은 아직 역공학으로 돌리지 않습니다 — 3점 굽힘만 됩니다."

    inputs = [
        Input(
            key,
            label,
            found[key].value if key in found else None,
            "m",
            "length",
            curvedata.SIZE_SOURCES.get(found[key].source) if key in found else None,
        )
        for key, label in _SIZES.items()
    ]
    conditions = run.conditions or {}
    for key, label in _ROLLERS.items():
        value = conditions.get(key)
        known = float(value) if isinstance(value, int | float) and value > 0 else None
        inputs.append(
            Input(
                key,
                label,
                known,
                "m",
                "length",
                "시험 조건" if known else None,
            )
        )
    inputs += _material_inputs(db, run, specimen)
    return inputs, None


def _material_inputs(db: Session, run: TestRun, specimen: Specimen) -> list[Input]:
    """밀도와 포아송비 — 시료에서 잰 값 → 재료의 기본 칸 → 재료에 적은 물성(시험 온도의 것)."""
    sample = db.get(Sample, specimen.sample_id)
    material = db.get(Material, sample.material_id) if sample else None
    known: dict[str, tuple[float, str]] = {}
    for one in curvedata.declared_scalars(db, run):
        known[one.key.removeprefix("declared_")] = (one.value, one.label)
    if material and material.poisson_ratio:
        known["poisson_ratio"] = (material.poisson_ratio, "재료 기본 정보")
    if material and material.density_si:
        known["density"] = (material.density_si, "재료 기본 정보")
    if sample and sample.density_si:
        known["density"] = (sample.density_si, "시료 실측")
    return [
        Input(
            key,
            label,
            known[key][0] if key in known else None,
            unit,
            dimension,
            known[key][1] if key in known else None,
            "run",
        )
        for key, (label, unit, dimension) in _MATERIAL.items()
    ]


def _flexural_modulus(db: Session, run: TestRun) -> float | None:
    """채택한 처리 결과의 굽힘 탄성률 — 탐색을 시작할 값."""
    row = db.get(ProcessingResult, run.adopted_result_id) if run.adopted_result_id else None
    for one in row.scalars if row else []:
        if one.get("key") == "flexural_modulus" and float(one.get("value") or 0) > 0:
            return float(one["value"])
    return None


@dataclass(frozen=True)
class Measured:
    curve_key: str
    deflection: list[float]
    force: list[float]
    crosshead: bool
    """처짐계가 없어 크로스헤드 변위를 썼다."""


def measured_of(db: Session, run: TestRun, curve_key: str | None = None) -> Measured:
    frame, curve = curvedata.load_frame(db, run, curve_key)

    def usable(name: str) -> bool:
        column = frame.columns.get(name)
        return column is not None and int(np.isfinite(column).sum()) >= 10

    if not usable("force"):
        raise three_point.InverseError("하중 채널이 없습니다.")
    channel = next((one for one in ("deflection", "displacement") if usable(one)), None)
    if channel is None:
        raise three_point.InverseError("처짐이나 크로스헤드 변위 채널이 없습니다.")
    x, y = frame.columns[channel], frame.columns["force"]
    keep = np.isfinite(x) & np.isfinite(y)
    return Measured(
        curve.key, x[keep].tolist(), y[keep].tolist(), crosshead=channel != "deflection"
    )


def setup_of(
    values: Mapping[str, float],
    measured: Measured,
    law: str,
    modulus: float | None,
    starts: Mapping[str, float] | None = None,
) -> three_point.Setup:
    return three_point.Setup(
        law=law,
        deflection=measured.deflection,
        force=measured.force,
        width=values["width"],
        thickness=values["thickness"],
        total_length=values["total_length"],
        span=values["span"],
        support_radius=values["support_radius"],
        nose_radius=values["nose_radius"],
        density=values["density"],
        poisson_ratio=values["poisson_ratio"],
        youngs_modulus=modulus,
        starts=dict(starts or {}),
    )


def _material_name(db: Session, run: TestRun) -> str:
    material = material_of(db, run)
    return material.record_name if material else ""


def _tensile_curves(db: Session, run: TestRun) -> list[law_book.TensileCurve]:
    """같은 재료의 채택한 인장 결과 — 경화의 모양을 곧바로 보여 주므로 판정에 먼저 쓴다."""
    material = material_of(db, run)
    if material is None:
        return []
    rows = db.execute(
        select(TestRun.record_name, ProcessingResult.storage_path, ProcessingResult.columns)
        .join(ProcessingResult, ProcessingResult.id == TestRun.adopted_result_id)
        .join(TestType, TestType.id == TestRun.test_type_id)
        .join(Specimen, Specimen.id == TestRun.specimen_id)
        .join(Sample, Sample.id == Specimen.sample_id)
        .where(
            Sample.material_id == material.id,
            TestType.key == "tensile",
            TestRun.deleted_at.is_(None),
        )
        .order_by(TestRun.created_at.desc())
        .limit(MAX_TENSILE)
    ).all()
    found = []
    for name, path, columns in rows:
        if not {"strain_true_plastic", "stress_true"} <= set(columns or []):
            continue
        read = curves.read_columns(filestore.read_bytes(path))
        pairs = [
            (float(a), float(b))
            for a, b in zip(read["strain_true_plastic"], read["stress_true"], strict=True)
            if a is not None and b is not None
        ]
        if pairs:
            x, y = zip(*pairs, strict=True)
            found.append(law_book.TensileCurve(name, x, y))
    return found


@dataclass(frozen=True)
class Readiness:
    inputs: list[Input]
    problem: str | None
    verdict: law_book.Verdict | None


def _judge(
    db: Session, run: TestRun, measured: Measured, values: Mapping[str, float]
) -> law_book.Verdict | None:
    if not {"span", "width", "thickness"} <= values.keys():
        return None
    return law_book.judge(
        deflection=measured.deflection,
        force=measured.force,
        span=values["span"],
        width=values["width"],
        thickness=values["thickness"],
        youngs_modulus=_flexural_modulus(db, run),
        tensile=_tensile_curves(db, run),
        material_name=_material_name(db, run),
    )


def readiness(db: Session, run: TestRun) -> Readiness:
    inputs, problem = gather(db, run)
    problem = problem or solver_problem()
    if problem:
        return Readiness(inputs, problem, None)
    try:
        measured = measured_of(db, run)
    except (NotFound, three_point.InverseError) as exc:
        return Readiness(inputs, str(getattr(exc, "message", exc)), None)
    values = {one.key: one.value for one in inputs if one.value is not None}
    return Readiness(inputs, None, _judge(db, run, measured, values))


def active_run(db: Session, test_run_id: uuid.UUID) -> InverseRun | None:
    return db.scalar(
        select(InverseRun).where(
            InverseRun.test_run_id == test_run_id, InverseRun.status.in_(ACTIVE)
        )
    )


def _bad(code: str, message: str) -> AppError:
    return AppError(code, message, status=422)


def create(
    db: Session,
    run: TestRun,
    *,
    law: str | None,
    given: Mapping[str, float],
    user_id: uuid.UUID,
) -> InverseRun:
    """기록을 만든다. **커밋은 호출부가 한다.**

    물어서 받은 롤러 반지름과 시편 치수는 **이 시험에 적는다** — 다음에는 안 묻는다. 이미
    등록된 값은 덮지 않는다.
    """
    material = material_of(db, run)
    if material is None or not is_flexural(db, run):
        raise _bad("MNX-COMPOSITE-0002", "3점 굽힘 시험에서만 돌릴 수 있습니다.")
    ready = readiness(db, run)
    if ready.problem:
        raise _bad("MNX-COMPOSITE-0003", ready.problem)

    unknown = sorted(set(given) - {one.key for one in ready.inputs})
    if unknown:
        raise _bad("MNX-COMPOSITE-0004", f"모르는 값입니다: {', '.join(unknown)}")
    inputs = [
        Input(
            one.key,
            one.label,
            float(given[one.key]),
            one.si_unit,
            one.dimension,
            "직접 입력",
            one.kept_in,
        )
        if one.value is None and one.key in given
        else one
        for one in ready.inputs
    ]
    missing = [one.label for one in inputs if one.value is None]
    if missing:
        raise _bad("MNX-COMPOSITE-0005", f"값이 더 필요합니다: {', '.join(missing)}")
    values = {one.key: float(one.value or 0) for one in inputs}
    _check(values)

    measured = measured_of(db, run)
    # 시편 치수를 방금 받았으면 화면이 물어볼 때는 판정할 수 없었다 — 채운 값으로 다시 본다.
    verdict = ready.verdict or _judge(db, run, measured, values)
    chosen: tuple[str, ...]
    reasons: tuple[str, ...]
    if law:
        chosen, source, reasons = (law,), "person", ("사람이 골랐습니다.",)
    elif verdict:
        chosen, source, reasons = verdict.laws, "expert", verdict.reasons
    else:
        raise _bad("MNX-COMPOSITE-0006", "경화식을 골라야 합니다.")

    try:
        # 못 돌릴 곡선(곧은 직선 · 점 모자람)은 줄을 서기 전에 거절한다.
        for one in chosen:
            three_point.estimate(setup_of(values, measured, one, None))
    except three_point.InverseError as exc:
        raise _bad("MNX-COMPOSITE-0007", str(exc)) from exc

    typed = {one.key: one.value for one in inputs if one.source == "직접 입력"}
    rollers = {key: value for key, value in typed.items() if key in _ROLLERS}
    sizes = {key: float(value or 0) for key, value in typed.items() if key in _SIZES}
    if rollers:
        run.conditions = {**(run.conditions or {}), **rollers}
    if sizes:
        run.dimensions = {**(run.dimensions or {}), **sizes}

    modulus = _flexural_modulus(db, run)
    if modulus:
        inputs.append(
            Input(
                "youngs_modulus",
                "탄성계수 시작값",
                modulus,
                "Pa",
                "stress",
                "채택한 처리 결과의 굽힘 탄성률",
                "run",
            )
        )
    facts = engine.source()
    item = InverseRun(
        material_id=material.id,
        test_run_id=run.id,
        curve_key=measured.curve_key,
        procedure=three_point.PROCEDURE,
        laws=list(chosen),
        law_source=source,
        law_reasons=list(reasons),
        law_verdict=(
            {
                **verdict.record,
                "starts": {key: dict(value) for key, value in verdict.starts.items()},
            }
            if verdict
            else None
        ),
        inputs=[one.as_dict() for one in inputs],
        solver=get_settings().inverse_solver,
        engine={"version": facts["version"], "commit": facts["commit"]},
        jobs_total=sum(three_point.evaluations(one) for one in chosen),
        created_by_id=user_id,
    )
    db.add(item)
    db.flush()
    return item


def _check(values: Mapping[str, float]) -> None:
    """단위를 잘못 넣은 값을 거른다 — 몇 시간 돈 뒤에 알게 되면 늦다."""
    lengths = (*_SIZES, *_ROLLERS)
    if any(not 0 < values[key] < 1 for key in lengths):
        raise _bad("MNX-COMPOSITE-0008", "치수는 0보다 크고 1 m 보다 작아야 합니다.")
    if values["total_length"] <= values["span"]:
        raise _bad("MNX-COMPOSITE-0008", "시편 전체 길이는 지지 스팬보다 길어야 합니다.")
    if values["span"] <= 2 * (values["support_radius"] + values["nose_radius"]):
        raise _bad("MNX-COMPOSITE-0008", "롤러가 스팬에 비해 너무 큽니다.")
    if not 0 < values["poisson_ratio"] <= 0.49:
        raise _bad("MNX-COMPOSITE-0008", "포아송비는 0보다 크고 0.49 를 넘지 않아야 합니다.")
    if not 100 <= values["density"] <= 30000:
        raise _bad("MNX-COMPOSITE-0008", "밀도는 100 ~ 30000 kg/m³ 이어야 합니다.")


# --- 워커 ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def claim_next(db: Session, *, worker_id: str) -> InverseRun | None:
    """돌릴 것 하나를 집는다. **멈춘 워커의 것도 집는다** — 서버가 재시작되면 이어서 돈다."""
    item = db.scalar(
        select(InverseRun)
        .where(
            or_(
                InverseRun.status == "queued",
                and_(
                    InverseRun.status == "running",
                    InverseRun.heartbeat_at < _now() - STALE_AFTER,
                ),
            )
        )
        .order_by(InverseRun.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if item is None:
        return None
    item.status = "running"
    item.attempts += 1
    item.worker_id = worker_id
    item.heartbeat_at = _now()
    item.started_at = item.started_at or _now()
    db.commit()
    return item


def work_dir(run_id: uuid.UUID) -> Path:
    settings = get_settings()
    root = settings.inverse_work_dir or settings.filestore_dir.parent / "inverse"
    return root / str(run_id)


def _solver(item: InverseRun) -> three_point.Solver:
    """이 실행의 해석 프로그램. **코어 수는 처음 돌 때의 것을 끝까지 쓴다.**

    MPP 는 코어 수가 바뀌면 나눈 자리와 더하는 차례가 바뀌어 하중이 조금 달라진다 — 도중에
    바뀌면 후보끼리의 비교가 흔들린다. 서버가 다시 떠서 이어 돌 때 설정이 달라졌을 수 있다.
    """
    settings = get_settings()
    if item.solver == "lsdyna" and "ncpu" not in item.engine:
        named = settings.inverse_solver_command or settings.inverse_solver_exe
        item.engine = {
            **item.engine,
            "ncpu": settings.inverse_solver_ncpu,
            "executable": PureWindowsPath(named).name or "run_lsdyna_mpp.bat",
        }
    return three_point.Solver(
        kind=item.solver,
        command=settings.inverse_solver_command,
        executable=settings.inverse_solver_exe,
        mpiexec=settings.inverse_solver_mpiexec,
        memory=settings.inverse_solver_memory,
        ncpu=item.engine.get("ncpu", settings.inverse_solver_ncpu),
        parallel=settings.inverse_solver_parallel,
    )


def trial_of(outcome: three_point.Outcome) -> dict[str, Any]:
    """실행 기록에 남길 모양."""

    def pair(found: tuple[tuple[float, ...], tuple[float, ...]]) -> dict[str, list[float]]:
        return {"x": list(found[0]), "y": list(found[1])}

    return {
        "law": outcome.law,
        "status": outcome.status,
        "message": outcome.message,
        "jobs_done": outcome.jobs_done,
        "coefficients": [
            {
                "key": key,
                "label": COEFFICIENTS[key][0],
                "value": value,
                "si_unit": COEFFICIENTS[key][1],
                "dimension": COEFFICIENTS[key][2],
            }
            for key, value in outcome.coefficients.items()
        ],
        "metrics": [dict(one) for one in outcome.metrics],
        "r2": outcome.r2,
        "tested_strain": outcome.tested_strain,
        "measured": pair(outcome.measured),
        "simulated": pair(outcome.simulated),
        "hardening": pair((outcome.strain, outcome.stress)),
    }


def execute(db: Session, item: InverseRun) -> None:
    """돌리고 끝을 적는다. 예외는 부르는 쪽(워커)이 `fail` 로 적는다."""
    run = db.get(TestRun, item.test_run_id)
    if run is None:
        raise RuntimeError("시험이 사라졌습니다.")
    values = {one["key"]: float(one["value"]) for one in item.inputs}
    modulus = values.pop("youngs_modulus", None)
    measured = measured_of(db, run, item.curve_key)
    starts = (item.law_verdict or {}).get("starts") or {}

    solver = _solver(item)
    outcomes: list[three_point.Outcome] = []
    before = 0
    for law in item.laws:

        def tick(done: int, before: int = before) -> bool:
            item.heartbeat_at = _now()
            item.jobs_done = before + done
            db.commit()
            db.refresh(item, ["cancel_requested"])
            return item.cancel_requested

        outcome = three_point.run(
            work_dir(item.id) / law,
            setup_of(values, measured, law, modulus, starts.get(law)),
            solver,
            tick,
        )
        outcomes.append(outcome)
        before += outcome.jobs_done
        if outcome.status == "cancelled":
            break

    item.trials = [trial_of(one) for one in outcomes]
    item.jobs_done = before
    item.finished_at = _now()
    passed = [one for one in outcomes if one.status == "passed"]
    if outcomes[-1].status == "cancelled":
        item.status = "cancelled"
    elif passed:
        best = best_of(passed)
        item.result_id = _register(db, item, run, best, measured).id
        item.status = "done"
    else:
        item.status = (
            "blocked" if any(one.status == "blocked" for one in outcomes) else "failed"
        )
        item.message = " ".join(dict.fromkeys(one.message for one in outcomes if one.message))
    db.commit()


def fail(db: Session, item: InverseRun, error: str, *, final: bool = False) -> None:
    """못 돌았다. 다시 해 볼 만하면 줄로 되돌린다 — 같은 폴더에서 이어서 돈다."""
    if final or item.attempts >= MAX_ATTEMPTS or item.cancel_requested:
        item.status = "cancelled" if item.cancel_requested else "failed"
        item.finished_at = _now()
        item.message = error
    else:
        item.status = "queued"
        item.message = f"다시 시도합니다 — {error}"
    db.commit()


def best_of(passed: list[three_point.Outcome]) -> three_point.Outcome:
    """등록할 식 하나. 차이가 작으면 먼저 돌린 식(전문가가 유리하다고 본 것)을 지킨다."""
    best = passed[0]
    for one in passed[1:]:
        if one.error < best.error - law_book.TIE_PERCENT:
            best = one
    return best


def _register(
    db: Session,
    item: InverseRun,
    run: TestRun,
    best: three_point.Outcome,
    measured: Measured,
) -> ProcessingResult:
    """맞춘 곡선을 그 시험의 처리 결과로 등록한다. **채택은 사람이 한다.**

    열 이름은 인장 처리가 내는 것과 같다(`strain_true_plastic` · `stress_true`) — 카드의 소성
    블록이 그 이름을 읽으므로, 채택하면 카드 · 덱까지 지금 있는 길 그대로 간다.
    """
    law = three_point.LAWS[best.law]
    adopted = (
        db.get(ProcessingResult, run.adopted_result_id) if run.adopted_result_id else None
    )
    # 시험마다 대표 결과는 하나다. 채택을 이 결과로 바꿔도 굽힘 강도 · 굽힘 탄성률이 사라지지
    # 않게 앞의 값을 함께 싣는다.
    carried = [
        dict(one)
        for one in (adopted.scalars if adopted else [])
        if one.get("key") != "youngs_modulus"
    ]
    warnings = [
        {
            "source": "step",
            "label": LABEL,
            "message": "실제 LS-DYNA 로 정확도를 확인한 기록이 아직 없습니다(검증 전).",
        }
    ]
    if item.solver == "mock":
        warnings.append(
            {
                "source": "step",
                "label": LABEL,
                "message": "가상 솔버로 돈 결과입니다 — 재료의 값이 아닙니다.",
            }
        )
    if launch.is_single(item.engine.get("executable", "")):
        warnings.append(
            {
                "source": "step",
                "label": LABEL,
                "message": "단정밀도 LS-DYNA 로 풀었습니다 — 계산 스텝이 수십만 번을 "
                "넘는 해석이라 배정밀도와 한 번 견줘 봐야 합니다.",
            }
        )
    if measured.crosshead:
        warnings.append(
            {
                "source": "step",
                "label": LABEL,
                "message": "처짐계 값이 없어 크로스헤드 변위로 맞췄습니다 — 장비 처짐만큼 "
                "탄성계수가 낮게 나옵니다.",
            }
        )
    if best.tested_strain is not None and best.strain[-1] > best.tested_strain:
        warnings.append(
            {
                "source": "step",
                "label": LABEL,
                "message": f"시험에서 표면이 겪은 변형률은 {best.tested_strain:.1%} 입니다 — "
                f"그 너머({best.strain[-1]:.0%} 까지)는 {law} 식을 늘인 것입니다.",
            }
        )
    data = curves.to_parquet(
        channels=[
            Channel("strain_true_plastic", "진소성변형률", "1", best.strain),
            Channel("stress_true", "진응력", "Pa", best.stress),
        ]
    )
    stored = filestore.write_bytes(
        data, relative_dir=f"processing/{run.id}", filename=f"{uuid.uuid4().hex}.parquet"
    )
    options = {
        "law": best.law,
        "inverse_run_id": str(item.id),
        **{one["key"]: one["value"] for one in item.inputs},
    }
    errors = " · ".join(
        f"{'강성' if one['name'] == 'stiffness' else '최대 하중'} {one['error_pct']:.1f} %"
        for one in best.metrics
        if one["error_pct"] is not None
    )
    result = ProcessingResult(
        test_run_id=run.id,
        source_curve_key=item.curve_key,
        recipe_label=f"{LABEL} · {law}",
        steps_snapshot=[],
        stages=[
            {
                "index": 0,
                "plugin": PLUGIN,
                "label": LABEL,
                "version": f"matfit {item.engine['version']} ({item.engine['commit'][:7]})",
                "options": options,
                "notes": [
                    f"{law} 식으로 {best.jobs_done}번 해석해 맞췄습니다. 오차: {errors}.",
                    "계수: "
                    + ", ".join(
                        f"{COEFFICIENTS[key][0]} = {value:.5g}"
                        f"{'' if COEFFICIENTS[key][1] == '1' else ' ' + COEFFICIENTS[key][1]}"
                        for key, value in best.coefficients.items()
                    ),
                    *(
                        [f"해석: {item.engine['executable']} · {item.engine['ncpu']}코어."]
                        if "executable" in item.engine
                        else []
                    ),
                    *(["앞서 채택한 결과의 값을 함께 실었습니다."] if carried else []),
                ],
                "warnings": [one["message"] for one in warnings],
            }
        ],
        scalars=[
            *carried,
            {
                "key": "youngs_modulus",
                "label": "탄성계수 (역공학)",
                "value": best.youngs_modulus,
                "si_unit": "Pa",
                "dimension": "stress",
            },
        ],
        warnings=[
            *(
                {
                    "source": "test",
                    "label": "시험 점검",
                    "message": str(one.get("message", "")),
                }
                for one in run.checks or []
            ),
            *warnings,
        ],
        runtime=runtime.manifest(),
        storage_path=stored.relative_path,
        row_count=len(best.strain),
        sha256=stored.sha256,
        byte_size=stored.size,
        columns=["strain_true_plastic", "stress_true"],
        created_by_id=item.created_by_id,
    )
    db.add(result)
    db.flush()
    return result
