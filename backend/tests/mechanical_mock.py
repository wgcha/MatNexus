"""Ansys Mechanical 의 자리 — 플러그인이 부르는 것만(이름은 `ansys-mechanical-stubs`)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


class Thing:
    count = 0

    def __init__(
        self, category: str, name: str, children: Iterable[Any] = (), **more: Any
    ) -> None:
        Thing.count += 1
        self.ObjectId = Thing.count
        self.DataModelObjectCategory = category
        self.Name = name
        self.Children = list(children)
        self.Suppressed = False
        for child in self.Children:
            child.Parent = self
        self.__dict__.update(more)

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(name)


class Snippet(Thing):
    #: Mechanical 이 넣은 글을 바꿔 버리는 판.
    broken = False

    def __init__(self, body: Body, target: str) -> None:
        Thing.__init__(self, "CommandSnippet", "Commands", SolverTarget=target)
        self.body = body
        self._input = "!   Commands inserted into this file"

    @property
    def Input(self) -> str:
        return self._input

    @Input.setter
    def Input(self, text: str) -> None:
        self._input = text.replace("\n", "\r\n")[: 40 if Snippet.broken else None]

    def Delete(self) -> None:
        self.body.Children.remove(self)


class Body(Thing):
    target = "ANSYS"

    def __init__(self, name: str) -> None:
        Thing.__init__(self, "Body", name)

    def GetGeoBody(self) -> Thing:
        return Thing("GeoBody", self.Name, Id=1000 + self.ObjectId)

    def AddCommandSnippet(self) -> Snippet:
        made = Snippet(self, self.target)
        self.Children.append(made)
        return made


def analysis(solver: str, units: str = "StandardNMM") -> Thing:
    """`units` — APDL 은 활성 단위계를 따르고, LS-DYNA 는 해석 설정의 Unit System 칸이다."""
    settings = Thing("AnalysisSettings", "Analysis Settings", SolverUnits="ActiveSystem")
    field = Thing(
        "Property", "Unit System", Caption="Unit System", ValueString=units, Value=units
    )
    return Thing(
        "Analysis",
        "Static Structural",
        SolverName=solver,
        AnalysisSettings=settings,
        Solver=Thing("Solver", "Solver", Properties=[field]),
    )


def api(
    solver: str = "ANSYS", units: str = "StandardNMM", temperature: str = "Celsius"
) -> Thing:
    """파트 둘 · 바디 셋."""
    parts = [
        Thing("Part", "Cover", [Body("Cover")]),
        Thing("Part", "Bracket", [Body("Rib"), Body("Plate")]),
    ]
    geometry = Thing("Geometry", "Geometry", parts)
    if "DYNA" in solver:
        for part in parts:
            for body in part.Children:
                body.target = "LSDYNA"
    model = Thing("Model", "Model", Geometry=geometry, Analyses=[analysis(solver, units)])
    return Thing(
        "ExtAPI",
        "ExtAPI",
        DataModel=Thing(
            "DataModel",
            "DataModel",
            Project=Thing("Project", "Project", Model=model),
            Tree=Thing("Tree", "Tree", ActiveObjects=[]),
        ),
        SelectionManager=Thing(
            "SelectionManager", "", CurrentSelection=Thing("Selection", "", Ids=[])
        ),
        Application=Thing(
            "Application",
            "",
            ActiveUnitSystem=units,
            ActiveMetricTemperatureUnit=temperature,
        ),
    )
