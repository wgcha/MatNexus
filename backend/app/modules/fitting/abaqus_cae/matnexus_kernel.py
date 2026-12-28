# -*- coding: utf-8 -*-
"""MatNexus for Abaqus/CAE - 커널 쪽. 받은 파일을 Abaqus 가 읽게 하고, 확인한 뒤 고른 모델에 넣는다."""

import json
import os

import matnexus_core as core
from abaqus import mdb, session

#: 가져오기가 잠깐 만드는 모델의 이름. 끝나면 지운다.
SCRATCH = "MatNexus_import"

#: 임시 모델에만 두는 요소 하나. 메시가 없으면 등록할 때마다 가져오기가 「Empty part PART-1」 경고 셋을
#: 낸다(2026-12-28, 이슈 9). 재료만 복사하고 임시 모델은 지우므로 사람의 모델에는 안 들어간다.
MESH = u"""*NODE
1, 0., 0., 0.
2, 1., 0., 0.
3, 0., 1., 0.
4, 0., 0., 1.
*ELEMENT, TYPE=C3D4
1, 1, 2, 3, 4
"""


def register(database, path, model_name, name):
    """`path` 의 재료 하나를 `model_name` 모델에 `name` 으로. 확인이 끝나기 전에는 그 모델을 안 건드린다.

    어느 카드인지 재료의 설명에 남았으면 True. 안 남아도 값은 맞으므로 등록은 그대로 둔다.
    """
    if model_name not in database.models.keys():
        raise core.Problem(u"No such model: %s" % core.plain(model_name))
    model = database.models[model_name]
    if name.lower() in [key.lower() for key in model.materials.keys()]:
        raise core.Problem(
            u"Model %s already has a material named %s. Change the material name and try again."
            % (core.plain(model_name), core.plain(name))
        )
    with open(path, "rb") as handle:
        text = handle.read().decode("ascii")
    zero = getattr(model, "absoluteZero", None)
    if core.uses_kelvin(text) and zero is not None and abs(zero) > 1e-6:
        raise core.Problem(
            u"The temperatures of this card are in K, but the Absolute zero of the model is %s. "
            u"It cannot be added to a Celsius model." % zero
        )
    scratch, count = SCRATCH, 1
    while scratch in database.models.keys():
        count += 1
        scratch = "%s_%d" % (SCRATCH, count)
    whole = os.path.join(os.path.dirname(path), "import.inp")
    core.write_text(whole, MESH + text)
    try:
        database.ModelFromInputFile(name=scratch, inputFileName=whole)
        materials = database.models[scratch].materials
        # 가져오기가 이름을 대문자로 바꿀 수 있다. 재료가 하나뿐이라 이름으로 찾지 않는다.
        if len(materials.keys()) != 1:
            raise core.Problem(u"Abaqus read no material from the received file.")
        source = materials[list(materials.keys())[0]]
        wrong = core.differences(text, source)
        if wrong:
            raise core.Problem(
                u"What Abaqus read differs from the received file: %s. Nothing was added."
                % u", ".join(wrong)
            )
        model.Material(name=name, objectToCopy=source)
        wrong = core.differences(text, model.materials[name])
        if wrong:
            del model.materials[name]
            raise core.Problem(
                u"The copied material differs from the received file: %s. Nothing was added."
                % u", ".join(wrong)
            )
        return describe(model.materials[name], text)
    finally:
        if scratch in database.models.keys():
            del database.models[scratch]


def describe(material, text):
    """재료 앞의 주석 한 줄이 설명이 됐는지 보고, 아니면 적는다. 나중에 최신 카드와 견줄 손잡이다."""
    if core.origin(getattr(material, "description", "")):
        return True
    try:
        material.setValues(description=str(text.split("\n")[0].lstrip("* ")))
        return core.origin(material.description) is not None
    except Exception:
        return False


def shown():
    """지금 화면과 거기 떠 있는 것."""
    try:
        view = session.viewports[session.currentViewportName]
        return view, view.displayedObject
    except Exception:
        return None, None


def run(folder):
    """GUI 가 부르는 하나. `request.json` 을 읽고 `result.json` 을 남긴다.

    예외를 GUI 로 그대로 던지지 않는다 - 한글이 든 예외(Abaqus · 경로)가 두 프로세스 사이에서 깨진다.
    """
    result = {"error": None, "marked": False}
    view, before = shown()
    try:
        with open(os.path.join(folder, "request.json"), "rb") as handle:
            asked = json.loads(handle.read().decode("utf-8"))
        result["marked"] = register(
            mdb,
            os.path.join(folder, "material.inp"),
            core.native(asked["model"]),
            str(asked["name"]),
        )
    except Exception as error:
        result["error"] = core.said(error)
    try:
        # 가져오기가 화면을 임시 모델로 옮겼으면 되돌린다.
        if view is not None and view.displayedObject != before:
            view.setValues(displayedObject=before)
    except Exception as error:
        result["view"] = core.said(error)
    core.write_text(os.path.join(folder, "result.json"), core.plain(json.dumps(result)))
