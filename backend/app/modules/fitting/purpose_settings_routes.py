"""사용목적과 카드 분류를 고치는 창구 — 관리 모드의 「사용목적 관리」(ADR 0108).

    GET    /fitting/purpose-settings                   목적 전부(숨긴 것까지)와 형식의 분류
    POST   /fitting/purpose-settings/purposes          목적을 더한다
    PUT    /fitting/purpose-settings/purposes/{key}    고친다 · 숨긴다
    DELETE /fitting/purpose-settings/purposes/{key}    처음 값으로(더한 목적이면 지운다)
    PUT    /fitting/purpose-settings/order             화면의 차례
    PUT    /fitting/purpose-settings/formats/{key}     형식 하나를 분류한다
    DELETE /fitting/purpose-settings/formats/{key}     처음 분류로

보기는 누구나, 고치기는 자료 관리자다. **처음 값과 같은 칸은 저장하지 않는다** — 저장하면
다음 배포가 그 칸을 바꿔도 이 서버만 옛 값을 든다.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.modules.accounts.models import User
from app.modules.fitting import purposes, renderers
from app.modules.fitting.models import ExportProfile, PurposeFormat, PurposeSetting
from app.shared import audit, litdeck, permissions
from app.shared.auth import current_user
from app.shared.deckmap import twin_of
from app.shared.errors import AppError, Conflict, NotFound
from matcore import cards, export

router = APIRouter(prefix="/fitting/purpose-settings", tags=["fitting"])

FIELDS = ("label", "hint", "models", "basic_note", "plastic", "addon")

#: 분류할 것이 아닌 형식 — 솔버가 읽는 파일이 아니다.
NOT_DECKS = {"json"}

#: 솔버를 알려 주는 확장자. `inp` · `dat` 은 여러 솔버가 써서 뺀다.
_TELLING = set(litdeck.SOLVER_OF_EXTENSION) - {"inp", "dat"}

WHAT = "사용목적 설정"


class PurposeIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    label: str = Field(min_length=1, max_length=60)
    hint: str = Field(default="", max_length=200)
    models: str = Field(default="", max_length=200)
    basic_note: str = Field(default="", max_length=200)
    plastic: bool = True
    """소성이 있어야 하는 목적 — 탄성만 나오는 시험(굽힘)으로 카드를 만들지 않는다."""
    addon: bool = False
    """구조 재료에 덧붙이는 카드의 목적 — CAE 플러그인에는 주지 않는다."""
    hidden: bool = False


class PurposeSettingOut(BaseModel):
    key: str
    label: str
    hint: str
    models: str
    basic_note: str
    plastic: bool
    addon: bool
    hidden: bool
    builtin: bool
    """배포본에 든 목적 — 지울 수 없고 숨길 수만 있다."""
    changed: bool
    """배포본의 값에서 고친 것이 있나(차례는 빼고)."""
    empty: bool
    """고를 솔버가 없다 — 형식을 분류해 넣기 전에는 일반 화면에 안 선다."""


class PurposeSettingFormatOut(BaseModel):
    key: str
    label: str
    builtin: bool
    """배포본의 형식인가. 아니면 화면에서 등록한 정의다."""
    requires: list[str]
    """카드에 이것이 다 있어야 이 형식으로 나온다 — **분류가 맞는지 보는 근거다.**"""
    solver: str
    """솔버 이름. 분류 전이면 형식 이름에서 짐작한 것이고, 못 하면 빈 글자다."""
    levels: dict[str, purposes.Level]
    """`{목적 key: full | basic}`. 비면 분류하지 않은 것이다."""
    changed: bool


class PurposeSettingsOut(BaseModel):
    purposes: list[PurposeSettingOut]
    formats: list[PurposeSettingFormatOut]
    solvers: list[str]
    """고를 수 있는 솔버 이름들 — 목적 표의 것과 해석용 물성 정의에 있는 것."""


class PurposeOrderIn(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=200)


class PurposeFormatIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    solver: str = Field(min_length=1, max_length=60)
    """솔버 이름. 있는 이름이면 그 솔버에, 없으면 새 솔버를 세운다."""
    levels: dict[str, Literal["full", "basic", "off"]]
    """목적마다의 분류. 안 보낸 목적은 「안 씀」 이다."""


Classified = dict[str, tuple[purposes.SolverDef, dict[str, purposes.Level]]]


def _classification(table: list[purposes.PurposeDef]) -> Classified:
    """형식 → (솔버, 목적마다의 분류)."""
    out: Classified = {}
    for purpose in table:
        for solver in purpose.solvers:
            for key in solver.full:
                out.setdefault(key, (solver, {}))[1][purpose.key] = "full"
            for key in solver.basic:
                out.setdefault(key, (solver, {}))[1].setdefault(purpose.key, "basic")
    return out


def _plain(text: str) -> str:
    return "".join(one for one in text.casefold() if one.isalnum())


def _contained(text: str, names: list[tuple[str, str]]) -> str:
    """이름에 솔버가 들어 있으면 그것. 긴 이름 먼저 — `openradioss` 가 `radioss` 를 품는다."""
    text = _plain(text)
    for key, label in sorted(names, key=lambda one: -len(one[1])):
        if _plain(label) in text or (key.isalnum() and key in text):
            return label
    return ""


def _stated(label: str, solver: str, names: list[tuple[str, str]]) -> str:
    """정의가 **말한** 솔버 — 적어 둔 `solver`, 없으면 이름의 괄호 앞(「HFSS (유전)」).

    괄호 앞이 솔버라는 것은 내보내기 메뉴의 묶음과 같은 규칙이다(`formatGroups.ts`).
    이미 있는 솔버면 그 이름으로 맞춘다 — `dyna` 와 `LS-DYNA` 가 둘로 서지 않게.
    """
    said = solver.strip() or (label.split(" (", 1)[0].strip() if " (" in label else "")
    known = {_plain(text): name for key, name in names for text in (key, name)}
    return known.get(_plain(said), said)[:60]


@dataclass(frozen=True)
class _Solvers:
    names: list[tuple[str, str]]
    """고를 수 있는 솔버 `(key, 이름)`. 목적 표의 것이 앞이다."""
    of: dict[str, str]
    """형식마다 짐작한 솔버 이름. 못 하면 빈 글자다."""


def _solver_names(
    db: Session, table: list[purposes.PurposeDef], targets: dict[str, export.Renderer]
) -> _Solvers:
    """목적 표의 솔버와 **해석용 물성 정의에 있는 솔버 전부.**

    전에는 목적 표가 쓰는 것만 줘서, 등록한 정의의 솔버(HFSS …)와 아직 어느 목적에도 안 넣은
    기본 형식의 솔버(CST …)를 고를 수 없었다. 꺼 둔 정의도 센다 — 켜기 전에 정할 수 있게.
    """
    shipped = purposes.resolve(purposes.load(), targets)
    names = list({**_solvers(shipped), **_solvers(table)}.items())
    stated: dict[str, str] = {}

    def add(name: str) -> None:
        if name not in {one for _, one in names}:
            names.append((purposes.solver_key_of(name), name))

    builtin = {one.key for one in export.list_renderers()}
    for one in targets.values():
        if one.key in builtin and (found := _stated(one.label, one.solver, names)):
            stated[one.key] = found
            add(found)
    known = list(names)
    loose: list[tuple[str, str, str]] = []
    for row in db.scalars(
        select(ExportProfile)
        .where(ExportProfile.deleted_at.is_(None))
        .order_by(ExportProfile.key)
    ):
        # 기본 형식의 정의판은 같은 솔버다 — 켜 두었을 때만 센다(분류할 형식이다).
        if row.key not in targets and twin_of(row.key) is not None:
            continue
        solver = str(row.definition.get("solver") or "")
        found = _stated(row.label, solver, names)
        if not found:
            loose.append((row.key, row.label, str(row.definition.get("extension") or "")))
            continue
        # 「LS-DYNA 박스 Xia (MAT_274)」 는 LS-DYNA 다. 「ANSYS HFSS (유전)」 처럼 아닐 수도
        # 있어 괄호 앞 전체도 목록에 남긴다.
        stated[row.key] = ("" if solver.strip() else _contained(found, known)) or found
        add(found)
    # 솔버를 따로 말하지 않은 이름은 **다 모은 뒤에** 견준다. 끝내 모르면 이름 전체도 고를 수
    # 있게 두되(내보내기 메뉴가 그렇게 묶는다) 미리 골라 두지는 않는다.
    whole: list[tuple[str, str]] = []
    for key, label, extension in loose:
        found = _contained(f"{key} {label}", names)
        ending = extension.lower().lstrip(".")
        if not found and ending in _TELLING:
            found = dict(names).get(litdeck.SOLVER_OF_EXTENSION[ending], "")
        stated[key] = found
        if not found:
            whole.append((purposes.solver_key_of(label[:60]), label[:60]))
    return _Solvers(names=[*names, *whole], of=stated)


def _targets(db: Session) -> dict[str, export.Renderer]:
    cards.load_builtin()
    return {one.key: one for one in renderers.all_renderers(db) if one.key not in NOT_DECKS}


def _solvers(table: list[purposes.PurposeDef]) -> dict[str, str]:
    return {solver.key: solver.label for one in table for solver in one.solvers}


def _settings(db: Session) -> PurposeSettingsOut:
    targets = _targets(db)
    shipped = {one.key: one for one in purposes.load()}
    rows = {one.key: one for one in db.scalars(select(PurposeSetting))}
    every = purposes.everything(db, targets)
    table = [one for one, _ in every]
    solvers = _solver_names(db, table, targets)
    placed = _classification(table)
    moved = set(db.scalars(select(PurposeFormat.format_key)))
    builtin = {one.key for one in export.list_renderers()}
    return PurposeSettingsOut(
        purposes=[
            PurposeSettingOut(
                key=one.key,
                label=one.label,
                hint=one.hint,
                models=one.models,
                basic_note=one.basic_note,
                plastic=one.plastic,
                addon=one.addon,
                hidden=hidden,
                builtin=one.key in shipped,
                changed=hidden
                or (
                    one.key in rows
                    and any(getattr(rows[one.key], name) is not None for name in FIELDS)
                ),
                empty=not one.solvers and not one.unsupported,
            )
            for one, hidden in every
        ],
        formats=[
            PurposeSettingFormatOut(
                key=one.key,
                label=one.label,
                builtin=one.key in builtin,
                requires=list(export.requires_labels(one)),
                solver=(
                    placed[one.key][0].label
                    if one.key in placed
                    else solvers.of.get(one.key, "")
                ),
                levels=placed[one.key][1] if one.key in placed else {},
                changed=one.key in moved,
            )
            for one in targets.values()
        ],
        solvers=sorted({name for _, name in solvers.names}, key=str.casefold),
    )


def _known(db: Session, key: str) -> purposes.PurposeDef:
    found = next(
        (one for one, _ in purposes.everything(db, _targets(db)) if one.key == key), None
    )
    if found is None:
        raise NotFound("MNX-FITTING-0056", "그런 사용목적이 없습니다.")
    return found


def _record(db: Session, user: User, label: str, changes: dict[str, Any]) -> None:
    audit.record(
        db,
        action=audit.PURPOSE_CHANGED,
        actor=user,
        target_table="purpose_settings",
        target_id=None,
        target_label=label,
        changes=changes,
    )


def _unique(db: Session, label: str, key: str | None) -> None:
    """이름이 같은 목적 둘은 고르는 사람이 가를 길이 없다. 숨긴 것과도 견준다."""
    for one, _ in purposes.everything(db, _targets(db)):
        if one.key != key and _plain(one.label) == _plain(label):
            raise Conflict("MNX-FITTING-0060", f"「{one.label}」 목적이 이미 있습니다.")


@router.get("", response_model=PurposeSettingsOut)
def read_purpose_settings(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> PurposeSettingsOut:
    """목적 전부와, 지금 쓸 수 있는 형식마다의 분류. 분류하지 않은 형식은 `levels` 가 빈다."""
    return _settings(db)


@router.post("/purposes", response_model=PurposeSettingsOut, status_code=201)
def add_purpose(
    payload: PurposeIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> PurposeSettingsOut:
    """목적을 더한다. 형식을 분류해 넣기 전에는 일반 화면에 안 선다."""
    permissions.require_steward(user, code="MNX-FITTING-0059", what=WHAT)
    _unique(db, payload.label, None)
    db.add(PurposeSetting(key=f"purpose_{uuid.uuid4().hex[:8]}", **payload.model_dump()))
    _record(db, user, payload.label, {"created": True})
    db.commit()
    return _settings(db)


@router.put("/purposes/{key}", response_model=PurposeSettingsOut)
def change_purpose(
    key: str,
    payload: PurposeIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> PurposeSettingsOut:
    permissions.require_steward(user, code="MNX-FITTING-0059", what=WHAT)
    before = _known(db, key)
    _unique(db, payload.label, key)
    row = db.get(PurposeSetting, key)
    was = {
        **{name: getattr(before, name) for name in FIELDS},
        "hidden": bool(row and row.hidden),
    }
    if row is None:
        row = PurposeSetting(key=key)
        db.add(row)
    shipped = next((one for one in purposes.load() if one.key == key), None)
    for name in FIELDS:
        value = getattr(payload, name)
        same = shipped is not None and getattr(shipped, name) == value
        setattr(row, name, None if same else value)
    row.hidden = payload.hidden
    _record(db, user, payload.label, audit.diff(was, payload.model_dump()))
    db.commit()
    return _settings(db)


@router.delete("/purposes/{key}", response_model=PurposeSettingsOut)
def reset_purpose(
    key: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> PurposeSettingsOut:
    """배포본의 목적은 처음 값으로(차례는 그대로), 화면에서 더한 목적은 지운다."""
    permissions.require_steward(user, code="MNX-FITTING-0059", what=WHAT)
    label = _known(db, key).label
    row = db.get(PurposeSetting, key)
    builtin = any(one.key == key for one in purposes.load())
    if row is not None and builtin:
        for name in FIELDS:
            setattr(row, name, None)
        row.hidden = False
    elif row is not None:
        db.delete(row)
        for one in db.scalars(select(PurposeFormat)):
            one.levels = {name: value for name, value in one.levels.items() if name != key}
    _record(db, user, label, {"reset" if builtin else "deleted": True})
    db.commit()
    return _settings(db)


@router.put("/order", response_model=PurposeSettingsOut)
def order_purposes(
    payload: PurposeOrderIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> PurposeSettingsOut:
    """화면의 차례. 숨긴 것까지 전부 보낸다."""
    permissions.require_steward(user, code="MNX-FITTING-0059", what=WHAT)
    known = [one.key for one, _ in purposes.everything(db, _targets(db))]
    if sorted(payload.keys) != sorted(known):
        raise Conflict(
            "MNX-FITTING-0061", "그사이 목적이 늘거나 줄었습니다. 새로 고친 뒤 다시 하세요."
        )
    rows = {one.key: one for one in db.scalars(select(PurposeSetting))}
    for at, key in enumerate(payload.keys):
        row = rows.get(key)
        if row is None:
            row = PurposeSetting(key=key)
            db.add(row)
        row.sort_order = at
    _record(db, user, "차례", audit.diff({"order": known}, {"order": payload.keys}))
    db.commit()
    return _settings(db)


def _record_format(
    db: Session, user: User, target: export.Renderer, before: Any, after: Any
) -> None:
    audit.record(
        db,
        action=audit.PURPOSE_FORMAT_CLASSIFIED,
        actor=user,
        target_table="purpose_formats",
        target_id=None,
        target_label=f"{target.label} ({target.key})",
        changes=audit.diff(before, after),
    )


def _now(classified: Classified, key: str) -> dict[str, Any]:
    if key not in classified:
        return {"solver": None, "levels": {}}
    solver, levels = classified[key]
    return {"solver": solver.label, "levels": levels}


def _table(db: Session, targets: dict[str, export.Renderer]) -> list[purposes.PurposeDef]:
    return [one for one, _ in purposes.everything(db, targets)]


@router.put("/formats/{key}", response_model=PurposeSettingsOut)
def classify_format(
    key: str,
    payload: PurposeFormatIn,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> PurposeSettingsOut:
    """형식 하나를 분류한다 — 박스의 Xia 계수처럼 등록한 형식이 일반 화면에 서는 길."""
    permissions.require_steward(user, code="MNX-FITTING-0059", what=WHAT)
    targets = _targets(db)
    if key not in targets:
        raise NotFound(
            "MNX-FITTING-0062", "그런 형식이 없습니다. 꺼 두었거나 지운 형식입니다."
        )
    table = _table(db, targets)
    known = [one.key for one in table]
    strange = sorted(set(payload.levels) - set(known))
    if strange:
        raise AppError(
            "MNX-FITTING-0063", f"그런 사용목적이 없습니다: {', '.join(strange)}", status=422
        )
    shipped = purposes.resolve(purposes.load(), targets)
    names = {
        _plain(label): (solver_key, label)
        # 먼저 적은 것이 이긴다 — 목적 표의 key 를 지킨다.
        for solver_key, label in reversed(_solver_names(db, table, targets).names)
    }
    solver_key, solver_label = names.get(
        _plain(payload.solver), (purposes.solver_key_of(payload.solver), payload.solver)
    )
    levels = {one: payload.levels.get(one, "off") for one in known}
    used: dict[str, Any] = {one: level for one, level in levels.items() if level != "off"}

    row = db.get(PurposeFormat, key)
    origin = _classification(shipped).get(key)
    if used == (origin[1] if origin else {}) and (
        not used or (origin is not None and origin[0].key == solver_key)
    ):
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(
            PurposeFormat(
                format_key=key,
                solver_key=solver_key,
                solver_label=solver_label,
                levels=levels,
            )
        )
    else:
        row.solver_key, row.solver_label, row.levels = solver_key, solver_label, levels
    _record_format(
        db,
        user,
        targets[key],
        _now(_classification(table), key),
        {"solver": solver_label, "levels": used},
    )
    db.commit()
    return _settings(db)


@router.delete("/formats/{key}", response_model=PurposeSettingsOut)
def reset_format(
    key: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> PurposeSettingsOut:
    """배포본의 분류로 되돌린다. 화면에서 등록한 형식이면 분류하지 않은 것이 된다."""
    permissions.require_steward(user, code="MNX-FITTING-0059", what=WHAT)
    targets = _targets(db)
    row = db.get(PurposeFormat, key)
    if row is not None:
        before = _now(_classification(_table(db, targets)), key)
        db.delete(row)
        db.flush()
        if key in targets:
            after = _now(_classification(_table(db, targets)), key)
            _record_format(db, user, targets[key], before, after)
        db.commit()
    return _settings(db)
