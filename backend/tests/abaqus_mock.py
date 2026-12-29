"""흉내 낸 Abaqus/CAE — 플러그인이 쓰는 이름과, 입력 파일을 읽어 재료 객체를 만드는 커널.

플러그인의 읽기(`matnexus_core.blocks`)를 빌려 쓰지 않는다.
같은 코드가 만들고 견주면 틀려도 통과한다.
"""

from __future__ import annotations

import copy
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

#: 키워드 → 재료 속성. Abaqus Scripting Reference 의 Material object.
WHERE = {
    "DENSITY": "density",
    "ELASTIC": "elastic",
    "PLASTIC": "plastic",
    "RATE DEPENDENT": "plastic.rateDependent",
    "POTENTIAL": "plastic.potential",
    "EXPANSION": "expansion",
    "SPECIFIC HEAT": "specificHeat",
    "CONDUCTIVITY": "conductivity",
    "HYPERELASTIC": "hyperelastic",
    "VISCOELASTIC": "viscoelastic",
    "TRS": "viscoelastic.trs",
}
FORMULAS = ("NEO HOOKE", "MOONEY-RIVLIN", "YEOH", "OGDEN", "POLYNOMIAL")


class Material(SimpleNamespace):
    description = ""

    def setValues(self, description: str) -> None:
        self.description = description


class Model:
    def __init__(self, zero: float | None = None) -> None:
        self.materials: dict[str, Any] = {}
        self.absoluteZero = zero

    def Material(self, name: str, objectToCopy: Any) -> None:
        self.materials[name] = copy.deepcopy(objectToCopy)


class Mdb:
    """`drop` 에 적은 키워드는 경고만 하고 버린다 — 진짜 가져오기가 모르는 키워드에 하는 일."""

    def __init__(self) -> None:
        self.models: dict[str, Any] = {"Model-1": Model()}
        self.drop: set[str] = set()
        self.read: str = ""
        self.warnings: list[str] = []
        #: 재료 앞의 주석을 설명으로 옮기나(Abaqus/CAE User's Guide 가 그렇다고 한다).
        self.describes = True

    def ModelFromInputFile(self, name: str, inputFileName: str) -> Any:
        whole = Path(inputFileName).read_bytes().decode("ascii")
        # 재료 앞에 메시가 올 수 있다. `read` 는 재료(와 그 앞의 주석)부터다.
        at = min(x for x in (whole.find("**"), whole.find("*MATERIAL")) if x >= 0)
        mesh, self.read = whole[:at], whole[at:]
        if "*NODE\n" not in mesh or "*ELEMENT," not in mesh:
            self.warnings.append("Empty part PART-1.")
        model = Model()
        parts: list[tuple[str, dict[str, str], list[tuple[float, ...]]]] = []
        for line in self.read.splitlines():
            if line.startswith("**"):
                continue
            if line.startswith("*"):
                head, *rest = [one.strip() for one in line[1:].split(",")]
                given = {one.split("=")[0]: one.partition("=")[2] for one in rest}
                parts.append((head, given, []))
            else:
                parts[-1][2].append(
                    tuple(float(one or 0) for one in line.rstrip(",").split(","))
                )
        assert parts[0][0] == "MATERIAL"
        made = Material()
        if self.describes:
            made.description = self.read.splitlines()[0].lstrip("* ")
        for head, given, rows in parts[1:]:
            if head in self.drop:
                continue
            *path, last = WHERE[head].split(".")
            owner = made
            for step in path:
                owner = getattr(owner, step)
            if "RATE" in given:
                rows = [(*row, float(given["RATE"])) for row in rows]
                if hasattr(owner, last):
                    getattr(owner, last).table += tuple(rows)
                    continue
            kind = next(
                (one for one in FORMULAS if one in given), given.get("TYPE", "ISOTROPIC")
            )
            setattr(
                owner,
                last,
                SimpleNamespace(
                    table=tuple(rows),
                    type=kind.replace(" ", "_").replace("-", "_"),
                    moduli=given.get("MODULI", "LONG_TERM"),
                    hardening=given.get("HARDENING", "ISOTROPIC"),
                    definition=given.get("DEFINITION", "WLF"),
                    zero=float(given.get("ZERO", 0)),
                    domain="TIME" if "TIME" in given else "FREQUENCY",
                    time=given.get("TIME", ""),
                ),
            )
        # 가져오기는 이름을 대문자로 바꾸기도 한다.
        model.materials[parts[0][1]["NAME"].upper()] = made
        self.models[name] = model
        return model


class Widget:
    """창 부품 하나 — 글자 · 목록 · 켜짐만 든다."""

    ID_LAST = 100
    ID_ACTIVATE = 1
    DISMISS = 1

    def __init__(self, *args: Any) -> None:
        self.args = args
        self.text = ""
        self.items: list[str] = []
        self.at = -1
        self.on = True
        self.handlers: dict[int, Callable[..., int]] = {}

    def getText(self) -> str:
        return self.text

    def setText(self, text: str) -> None:
        self.text = text

    def clearItems(self) -> None:
        self.items, self.at = [], -1

    def appendItem(self, text: str) -> None:
        self.items.append(text)

    def setCurrentItem(self, at: int) -> None:
        self.at = at

    def getCurrentItem(self) -> int:
        return self.at

    def getSingleSelection(self) -> int:
        return self.at

    def enable(self) -> None:
        self.on = True

    def disable(self) -> None:
        self.on = False

    def show(self) -> None: ...
    def hide(self) -> None: ...
    def create(self) -> None: ...
    def showModal(self, owner: Any) -> None: ...


class App:
    def __init__(self) -> None:
        self.buttons: list[dict[str, Any]] = []

    def getAFXMainWindow(self) -> App:
        return self

    def getPluginToolset(self) -> App:
        return self

    def registerGuiMenuButton(self, **given: Any) -> None:
        self.buttons.append(given)

    def getVersionNumbers(self) -> tuple[int, int, int]:
        return (2024, 1, 0)

    def beginWaitCursor(self) -> None: ...
    def endWaitCursor(self) -> None: ...


def install(mdb: Mdb) -> App:
    """플러그인이 import 하는 네 모듈을 세운다. 치우는 것은 부른 쪽이 한다."""
    app = App()

    def fxmapfunc(target: Widget, _: int, message: int, method: Any) -> None:
        target.handlers[message] = method

    def send(command: str) -> None:
        exec(command, {})

    gui: dict[str, Any] = {
        "getAFXApp": lambda: app,
        "sendCommand": send,
        "getCurrentContext": lambda: {"modelName": "Model-1"},
        "showAFXInformationDialog": lambda *_: None,
        "FXMAPFUNC": fxmapfunc,
        "SEL_COMMAND": 0,
    }
    for name in [
        "AFXDialog",
        "AFXDataDialog",
        "AFXForm",
        "AFXMode",
        "AFXTextField",
        "AFXComboBox",
        "AFXList",
        "FXButton",
        "FXLabel",
        "FXVerticalFrame",
        "FXHorizontalFrame",
    ]:
        # 플러그인의 창이 이것을 물려받는다 — 이름마다 다른 클래스여야 한다.
        gui[name] = type(name, (Widget,), {})
    for name in [
        "LAYOUT_FILL_X",
        "LAYOUT_FILL_Y",
        "AFXTEXTFIELD_STRING",
        "DIALOG_ACTIONS_SEPARATOR",
        "DECOR_RESIZE",
        "JUSTIFY_LEFT",
        "FRAME_SUNKEN",
        "FRAME_THICK",
        "LIST_BROWSESELECT",
        "HSCROLLING_ON",
    ]:
        gui[name] = 0
    view = SimpleNamespace(displayedObject=None)
    session = SimpleNamespace(viewports={"V": view}, currentViewportName="V")
    modules: dict[str, dict[str, Any]] = {
        "abaqus": {"mdb": mdb, "session": session},
        "kernelAccess": {"mdb": mdb},
        "abaqusConstants": {"ALL": "ALL"},
        "abaqusGui": gui,
    }
    for module, names in modules.items():
        made = ModuleType(module)
        made.__dict__.update(names)
        sys.modules[module] = made
    return app


NAMES = ("abaqus", "kernelAccess", "abaqusConstants", "abaqusGui")
