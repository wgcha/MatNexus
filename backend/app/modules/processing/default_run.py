"""기본 처리 — **채택한 결과가 없는 시험**을 처리 화면이 처음 까는 단계로 돌려 본다(ADR 0105).

단계는 시험 종류의 기본 순서(`starters.json` — 화면의 `standard.ts` 와 같은 것이고 시험이
견준다)에 시편 규격의 처리 기본값(ADR 0062)을 덮은 것이다.

**하나라도 걸리면 저장하지 않는다.** 경고 · 실패한 단계는 사람이 볼 것이고(ADR 0076 · 0089),
여기는 볼 사람이 없는 길이다. 문제가 없어도 채택하지 않는다.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.accounts.models import User
from app.modules.materials.models import Specimen
from app.modules.processing import routes
from app.modules.processing.models import ProcessingResult
from app.modules.tests.models import Curve, TestRun
from app.shared import audit, curve_origins, result_staleness, specimen_size
from app.shared.errors import AppError
from matcore import processing, registry

STARTERS_FILE = Path(__file__).with_name("starters.json")


@functools.cache
def starters() -> dict[str, list[dict[str, Any]]]:
    """시험 종류 → 기본 순서. 없는 종류는 우리가 표준 순서를 모른다 — 지어내지 않는다."""
    found: dict[str, list[dict[str, Any]]] = json.loads(
        STARTERS_FILE.read_text(encoding="utf-8")
    )
    return found


def planned(test_type_key: str) -> tuple[frozenset[str], frozenset[str]] | None:
    """기본 처리가 낼 `(열, 값)` — 돌려 보기 전에 카드가 될 시험인지 가른다."""
    steps = starters().get(test_type_key)
    if steps is None:
        return None
    processing.load_builtin()
    plugins = [registry.get(one["plugin"]) for one in steps]
    return (
        frozenset(made.key for one in plugins for made in one.makes_columns),
        frozenset(made.key for one in plugins for made in one.makes_values),
    )


def steps_for(db: Session, run: TestRun, test_type_key: str) -> list[dict[str, Any]]:
    """이 시험의 기본 단계 — 옵션 기본값 → 기본 순서 → 시편 규격 차례로 덮는다(화면과 같다)."""
    processing.load_builtin()
    specimen = db.get(Specimen, run.specimen_id)
    standard = specimen_size.standard_of(db, specimen) if specimen is not None else None
    rules: dict[str, Any] = (standard.processing_defaults if standard else None) or {}
    return [
        {
            "plugin": one["plugin"],
            "options": {
                **{
                    spec.name: spec.default
                    for spec in registry.get(one["plugin"]).params
                    if spec.default is not None
                },
                **one["options"],
                **(rules.get(one["plugin"]) or {}),
            },
        }
        for one in starters()[test_type_key]
    ]


@dataclass(frozen=True)
class Attempt:
    """돌려 본 것 — 아직 저장 전."""

    run: TestRun
    steps: list[dict[str, Any]]
    done: tuple[processing.PipelineResult, Curve] | None
    problems: list[str]
    """사람이 볼 까닭. 비면 써도 된다."""


def attempt(db: Session, run: TestRun, test_type_key: str) -> Attempt:
    steps = steps_for(db, run, test_type_key)
    try:
        done = routes._run_pipeline(db, run, None, steps)
    except AppError as exc:
        return Attempt(run, steps, None, [exc.message])
    result = done[0]
    # 실패는 첫 단계만 댄다 — 뒤의 것은 대개 그 값이 없어 따라 멈춘 것이다.
    problems = [f"{one.label or one.plugin}: {one.message}" for one in result.failures[:1]]
    problems += [
        f"{one['label']}: {one['message']}" for one in routes._warnings_of(db, run, result)
    ]
    if not curve_origins.is_measured(run.curve_origin):
        problems.append(
            f"{curve_origins.LABEL}: {curve_origins.warning(str(run.curve_origin))}"
        )
    return Attempt(run, steps, done, problems)


def _same(db: Session, one: Attempt) -> ProcessingResult | None:
    """같은 단계 · 같은 계산 판으로 이미 낸 결과 — 부를 때마다 결과가 쌓이지 않게."""
    assert one.done is not None
    result, curve = one.done
    versions = [(stage.plugin, stage.version) for stage in result.stages]
    rows = db.scalars(
        select(ProcessingResult)
        .where(ProcessingResult.test_run_id == one.run.id)
        .where(ProcessingResult.source_curve_key == curve.key)
        .where(ProcessingResult.steps_hash == routes.steps_hash(one.steps))
        .order_by(ProcessingResult.created_at.desc())
    )
    return next(
        (
            row
            for row in rows
            if not row.failures
            and not row.warnings
            and [(stage["plugin"], stage["version"]) for stage in row.stages] == versions
            and not result_staleness.reasons(db, one.run, row)
        ),
        None,
    )


def store(db: Session, user: User, one: Attempt) -> ProcessingResult:
    """문제없는 결과를 **채택하지 않고** 남긴다. 커밋은 부르는 쪽이 한다."""
    assert one.done is not None and not one.problems
    same = _same(db, one)
    if same is not None:
        return same
    item = routes._store(db, one.run, None, one.steps, None, user, done=one.done)
    audit.record_by_client(
        db,
        action=audit.PROCESSING_RUN_BY_CLIENT,
        actor=user,
        target_table="processing_results",
        target_id=item.id,
        target_label=one.run.record_name,
        workspace_id=one.run.workspace_id,
        changes={"steps": len(one.steps), "recipe": None},
    )
    return item
