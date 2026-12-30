# -*- coding: utf-8 -*-
"""MatNexus for Abaqus/CAE (시험판) - 재료를 찾아 고른 모델의 Materials 에 등록한다.

이 폴더를 통째로 `abaqus_plugins` 아래에 두면 Plug-ins 메뉴에 「MatNexus」 가 생긴다. Abaqus/CAE 는
`*_plugin.py` 를 GUI 프로세스에서 읽는다. 모델은 커널 프로세스에만 있어, 받은 파일을 임시 폴더에 두고
`matnexus_kernel.run` 을 부른다.
"""

import abaqusGui
from abaqusConstants import ALL
from abaqusGui import *  # noqa: F403
from kernelAccess import mdb

# 위의 `*` 가 같은 이름을 덮지 못하게 그 뒤에 부른다.
import json
import os
import shutil
import sys
import tempfile
import time

import matnexus_core as core

#: 임시 폴더를 두는 날수. Abaqus 의 복구(.rec · .jnl)가 그 파일을 다시 읽을 수 있어 바로 안 지운다.
KEEP_DAYS = 7
TEMP_PREFIX = "MatNexus_abaqus_"

FILL_X = LAYOUT_FILL_X
FILL = LAYOUT_FILL_X | LAYOUT_FILL_Y
#: 한글 입력기를 받는 글상자. 없는 판도 있다.
TYPED = AFXTEXTFIELD_STRING | getattr(abaqusGui, "AFXTEXTFIELD_IME", 0)



def say(text):
    """창에 적을 글. 이 Windows 가 못 보이는 글자는 `?` 가 된다 - 글자 때문에 창이 멈추지 않는다."""
    return core.native(core.fit(text))


def work_folder():
    """커널에 넘길 파일을 둘 새 폴더. 경로에 한글이 있으면 가져오기가 못 열 수 있어 피한다."""
    base = core.plain(tempfile.gettempdir())
    if [one for one in base if ord(one) > 127]:
        base = core.plain(os.environ.get("PUBLIC") or base)
    for name in os.listdir(base):
        path = os.path.join(base, name)
        if name.startswith(TEMP_PREFIX) and os.path.isdir(path):
            if time.time() - os.path.getmtime(path) > KEEP_DAYS * 86400:
                shutil.rmtree(path, ignore_errors=True)
    return tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=base)


def register(text, model, name, about):
    """받은 글을 커널에 넘긴다. 커널이 못 넣었으면 그 까닭을 `Problem` 으로.

    카드 번호가 재료의 설명에 남았는지를 돌려준다.
    """
    if not core.NAME.match(name):
        raise core.Problem(
            u"A material name starts with a letter and holds only letters, digits, _ and - "
            u"(80 at most)."
        )
    folder = work_folder()
    core.write_text(os.path.join(folder, "material.inp"), core.snippet(text, name, about))
    asked = {"model": model, "name": name}
    core.write_text(os.path.join(folder, "request.json"), core.plain(json.dumps(asked)))
    # 경로는 어느 Python 에서든 ASCII 로 적는다. 커널이 여는 이름과 같아야 한다.
    path = core.native(folder)
    shown = ascii(path) if sys.version_info[0] > 2 else repr(path)  # noqa: F821
    sendCommand("import matnexus_kernel; matnexus_kernel.run(%s)" % shown)
    answer = os.path.join(folder, "result.json")
    if not os.path.exists(answer):
        raise core.Problem(u"The Abaqus kernel did not answer. See the message area.")
    with open(answer, "rb") as handle:
        result = json.loads(handle.read().decode("utf-8"))
    if result.get("view"):
        core.note(u"view: %s" % result["view"])
    if result["error"]:
        raise core.Problem(result["error"])
    core.note(u"registered %s -> %s, marked %s" % (name, model, result["marked"]))
    return result["marked"]


def registered():
    """열린 모델들에서 플러그인이 넣은 재료: `[(모델 / 재료, 카드 번호, 형식), ...]`."""
    out = []
    for model in mdb.models.keys():
        materials = mdb.models[model].materials
        for name in materials.keys():
            found = core.origin(getattr(materials[name], "description", ""))
            if found:
                out.append((u"%s / %s" % (core.plain(model), core.plain(name)),) + found)
    return out


def report(config):
    """문의할 때 보낼 글. 토큰은 싣지 않는다."""
    lines = [u"Python: %s" % sys.version.replace("\n", " "), u"Server: %s" % config["server"]]
    try:
        lines.append(u"Abaqus: %s" % u"%s.%s-%s" % tuple(getAFXApp().getVersionNumbers()))
    except Exception:
        pass
    return u"\r\n".join(lines + core.LOG) + u"\r\n"


class Settings(AFXDialog):
    """서버 주소와 토큰."""

    ID_SAVE, ID_REPORT = range(AFXDialog.ID_LAST, AFXDialog.ID_LAST + 2)

    def __init__(self, owner):
        AFXDialog.__init__(
            self, owner, say(u"MatNexus settings"), self.DISMISS, DIALOG_ACTIONS_SEPARATOR
        )
        self.owner = owner
        config = owner.config
        page = FXVerticalFrame(self, FILL)
        self.server = AFXTextField(page, 50, say(u"Server address"), None, 0, AFXTEXTFIELD_STRING)
        self.server.setText(say(config["server"]))
        self.token = AFXTextField(page, 50, say(u"Token"), None, 0, AFXTEXTFIELD_STRING)
        hint = u"Issue a token on the Abaqus page of the MatNexus web. HyperMesh and Ansys share it."
        if config["token"]:
            hint = u"A token is saved. Paste a new one only to replace it."
        FXLabel(page, say(hint))
        line = FXHorizontalFrame(page)
        FXButton(line, say(u"Save and connect"), None, self, self.ID_SAVE)
        FXButton(line, say(u"Open log"), None, self, self.ID_REPORT)
        FXMAPFUNC(self, SEL_COMMAND, self.ID_SAVE, Settings.on_save)
        FXMAPFUNC(self, SEL_COMMAND, self.ID_REPORT, Settings.on_report)

    def on_save(self, sender, sel, ptr):
        config = self.owner.config
        config["server"] = core.clean_server(core.plain(self.server.getText()))
        config["token"] = core.plain(self.token.getText()).strip() or config["token"]
        self.hide()
        self.owner.run(self.owner.save_and_connect)
        return 1

    def on_report(self, sender, sel, ptr):
        path = core.config_path("abaqus-log.txt")
        try:
            core.write_text(path, report(self.owner.config))
            os.startfile(path)
        except Exception as error:
            core.note(u"report: %s" % core.said(error))
            showAFXInformationDialog(self, say(u"The log was saved: %s" % core.plain(path)))
        return 1


class Check(AFXDialog):
    """모델에 넣은 재료를 최신 카드와 견준 결과."""

    ID_AGAIN = AFXDialog.ID_LAST

    def __init__(self, owner):
        AFXDialog.__init__(
            self,
            owner,
            say(u"Check model materials"),
            self.DISMISS,
            DIALOG_ACTIONS_SEPARATOR | DECOR_RESIZE,
        )
        self.owner = owner
        page = FXVerticalFrame(self, FILL)
        self.lines = owner.framed_list(page, 18, 0)
        FXLabel(page, say(core.HINT))
        FXButton(page, say(u"Refresh"), None, self, self.ID_AGAIN)
        FXMAPFUNC(self, SEL_COMMAND, self.ID_AGAIN, Check.on_again)

    def fill(self, lines):
        self.lines.clearItems()
        for line in lines:
            self.lines.appendItem(say(line or u" "))

    def on_again(self, sender, sel, ptr):
        try:
            self.fill(core.check_lines(self.owner.look(), u"Model / material"))
        except Exception as error:
            core.note(u"check: %s" % core.said(error))
            self.fill([core.said(error)])
        return 1


class Window(AFXDataDialog):
    """창 하나: 찾기 -> 재료 고르기 -> 받을 파일 확인 -> 등록. 떠 있어도 Abaqus/CAE 를 막지 않는다."""

    (
        ID_FIND,
        ID_SETUP,
        ID_PURPOSE,
        ID_UNITS,
        ID_ROW,
        ID_FORMAT,
        ID_FILE,
        ID_ADD,
        ID_CHECK,
    ) = range(AFXDataDialog.ID_LAST, AFXDataDialog.ID_LAST + 9)

    def __init__(self, form):
        AFXDataDialog.__init__(
            self, form, "MatNexus", self.DISMISS, DIALOG_ACTIONS_SEPARATOR | DECOR_RESIZE
        )
        self.config = core.load_config()
        self.server = core.Server(self.config)
        self.purposes, self.basic_notes, self.systems = [], {}, []
        self.rows, self.shown_rows, self.offered, self.models = [], [], [], []
        self.text = u""
        self.setup = None
        self.checked = None

        page = FXVerticalFrame(self, FILL)
        top = FXHorizontalFrame(page, FILL_X)
        self.query = AFXTextField(top, 50, say(u"Material / product"), self, self.ID_FIND, TYPED)
        FXButton(top, say(u"Find"), None, self, self.ID_FIND)
        self.check = FXButton(top, say(u"Check model materials"), None, self, self.ID_CHECK)
        FXButton(top, say(u"Settings"), None, self, self.ID_SETUP)
        pick = FXHorizontalFrame(page, FILL_X)
        self.purpose = AFXComboBox(pick, 18, 8, say(u"Purpose"), self, self.ID_PURPOSE)
        self.units = AFXComboBox(pick, 26, 8, say(u"Units"), self, self.ID_UNITS)

        self.list = self.framed_list(page, 9, self.ID_ROW)
        self.format = AFXComboBox(page, 60, 8, say(u"Card"), self, self.ID_FORMAT)
        self.warn = FXLabel(page, " \n ", None, JUSTIFY_LEFT | FILL_X)
        self.file = self.framed_list(page, 9, self.ID_FILE)

        foot = FXHorizontalFrame(page, FILL_X)
        self.model = AFXComboBox(foot, 18, 8, say(u"Model"))
        self.name = AFXTextField(foot, 30, say(u"Material name"), None, 0, AFXTEXTFIELD_STRING)
        self.add = FXButton(foot, say(u"Add to model"), None, self, self.ID_ADD)
        self.status = FXLabel(page, " \n ", None, JUSTIFY_LEFT | FILL_X)

        for message, method in (
            (self.ID_FIND, Window.on_find),
            (self.ID_SETUP, Window.on_setup),
            (self.ID_PURPOSE, Window.on_purpose),
            (self.ID_UNITS, Window.on_units),
            (self.ID_ROW, Window.on_row),
            (self.ID_FORMAT, Window.on_format),
            (self.ID_ADD, Window.on_add),
            (self.ID_CHECK, Window.on_check),
        ):
            FXMAPFUNC(self, SEL_COMMAND, message, method)

    def framed_list(self, page, lines, message):
        frame = FXVerticalFrame(
            page, FILL | FRAME_SUNKEN | FRAME_THICK, 0, 0, 0, 0, 0, 0, 0, 0
        )
        return AFXList(frame, lines, self, message, LIST_BROWSESELECT | HSCROLLING_ON | FILL)

    # ── 한 걸음씩 ──

    def show(self):
        AFXDataDialog.show(self)
        if self.config["server"] and self.config["token"]:
            self.run(self.connect)
        else:
            self.refresh()
            self.on_setup(None, 0, None)

    def run(self, step):
        """한 걸음. 실패하면 까닭을 아래 줄에 적는다 - 창은 닫히지 않는다."""
        getAFXApp().beginWaitCursor()
        self.add.disable()
        try:
            step()
        except Exception as error:
            core.note(u"error: %s" % core.said(error))
            self.tell(core.said(error))
        finally:
            getAFXApp().endWaitCursor()
            self.refresh()

    def refresh(self):
        if self.text and self.models:
            self.add.enable()
        else:
            self.add.disable()

    def tell(self, text):
        self.write(self.status, text)

    def write(self, label, text):
        """이름표에. 한 줄에 다 안 들어가는 글이라 접는다."""
        lines, line = [], u""
        for word in text.split(u" "):
            if line and len(line) + len(word) > 70:
                lines.append(line)
                line = u""
            line += (u" " if line else u"") + word
        label.setText(say(u"\n".join(lines + [line]) or u" "))

    def fill(self, box, names, at):
        box.clearItems()
        for name in names:
            box.appendItem(say(name))
        if names:
            box.setCurrentItem(at)

    def chosen(self, box, table):
        at = box.getCurrentItem() if table else -1
        return table[at] if 0 <= at < len(table) else None

    def row(self):
        at = self.list.getSingleSelection() if self.shown_rows else -1
        return self.shown_rows[at] if 0 <= at < len(self.shown_rows) else None

    def save_and_connect(self):
        core.save_connection(self.config)
        self.connect()

    def connect(self):
        self.tell(u"Connecting...")
        purposes = self.server.read("/fitting/purposes")
        systems = self.server.read("/fitting/unit-systems")
        self.basic_notes = dict((one["key"], one["basic_note"]) for one in purposes)
        self.purposes = [u""] + [one["key"] for one in purposes]
        kept = self.config["purpose"] if self.config["purpose"] in self.purposes else u""
        self.fill(
            self.purpose,
            [u"All"] + [core.shown(one["label"], one["key"]) for one in purposes],
            self.purposes.index(kept),
        )
        keys = [one["key"] for one in systems]
        wanted = self.config["units"]
        if wanted not in keys:
            wanted = [one["key"] for one in systems if one["is_default"]][0]
        self.fill(self.units, [core.shown(one["label"], one["key"]) for one in systems], keys.index(wanted))
        self.systems = systems
        self.find()
        try:
            self.look()
        except Exception as error:
            # 못 봐도 찾기와 등록은 막지 않는다 - 단추에 수가 안 붙을 뿐이다.
            core.note(u"check: %s" % core.said(error))

    def look(self):
        """모델의 재료를 최신 카드와 견주고, 볼 것이 몇인지 단추에 적는다."""
        self.check.setText(say(u"Check model materials"))
        units = self.chosen(self.units, self.systems)["key"]
        found = core.check(self.server, registered(), units)
        if core.alerts(found):
            self.check.setText(say(u"Check model materials (%d)" % core.alerts(found)))
        return found

    def do_check(self):
        if not self.systems:
            self.connect()
        lines = core.check_lines(self.look(), u"Model / material")
        self.checked = Check(self)
        self.checked.create()
        self.checked.fill(lines)
        self.checked.showModal(self)

    def fill_models(self):
        """지금 열린 모델들. 사람이 고른 것, 없으면 화면에 떠 있는 것을 고른 채로 둔다."""
        kept = self.chosen(self.model, self.models)
        self.models = [core.plain(name) for name in mdb.models.keys()]
        now = core.plain(getCurrentContext().get("modelName") or "")
        at = [self.models.index(one) for one in (kept, now) if one in self.models]
        self.fill(self.model, self.models, at[0] if at else 0)

    def find(self):
        self.fill_models()
        if not self.systems:
            return self.connect()
        self.tell(u"Searching...")
        query = core.plain(self.query.getText())
        if u"?" in query and not core.fits(u"\uac00"):
            raise core.Problem(
                u"This Windows cannot pass Korean text to Abaqus. Search by material number or "
                u"English name."
            )
        self.rows = self.server.search(query)
        self.show_rows()
        self.tell(u"%d material(s)" % len(self.rows) if self.rows else u"No material found.")

    def show_rows(self):
        purpose = self.chosen(self.purpose, self.purposes)
        ready, later = [], []
        for row in self.rows:
            found = core.choices(row, purpose)
            text = u"No Abaqus card"
            if found:
                text = core.shown(found[0]["label"], found[0]["key"])
                if len(found) > 1:
                    text += u" +%d more" % (len(found) - 1)
            (ready if found else later).append((row, text))
        self.shown_rows = [row for row, _ in ready + later]
        self.list.clearItems()
        for row, text in ready + later:
            line = u"%s   |   %s   |   %s" % (row["material_code"], row["material_name"], text)
            self.list.appendItem(say(line))
        self.show_formats()

    def show_formats(self):
        row = self.row()
        self.offered = []
        if row is not None:
            self.offered = core.choices(row, self.chosen(self.purpose, self.purposes))
            self.name.setText(say(core.safe_name(row["material_name"], row["material_code"])))
        names = []
        for one in self.offered:
            name = u"%s / %s" % (core.shown(one["label"], one["key"]), one["card_code"])
            names.append(name if one["card_status"] == "published" else name + u" / draft")
        self.fill(self.format, names, 0)
        self.preview()

    def preview(self):
        """받을 파일과 알릴 것. 보이는 것이 등록되는 것이다."""
        self.text = u""
        self.file.clearItems()
        self.write(self.warn, u"")
        found = self.chosen(self.format, self.offered)
        if found is None:
            return
        system = self.chosen(self.units, self.systems)
        text = self.server.deck(found, system["key"])
        core.snippet(text, u"MatNexus", u"")
        label = core.shown(system["label"], system["key"])
        warn = [u"Abaqus has no units. Make sure the model uses %s." % label]
        if core.uses_kelvin(text):
            warn.append(u"The temperatures of this card are in K. Do not use it in a Celsius model.")
        purpose = self.chosen(self.purpose, self.purposes)
        if purpose and found["level"] == "basic":
            note = core.shown(self.basic_notes[purpose], u"it lacks some of the needed data")
            warn.append(u"This card is only a basic one for the purpose: %s." % note)
        if found["card_status"] != "published":
            warn.append(u"This card is a draft.")
        for line in text.splitlines():
            # 못 보이는 한글 주석은 건너뛴다. 솔버가 읽는 줄은 늘 보인다.
            if core.fits(line) or not line.startswith("**"):
                self.file.appendItem(say(line))
        self.write(self.warn, u" ".join(warn))
        self.text = text

    def do_add(self):
        row = self.row()
        found = self.chosen(self.format, self.offered)
        model = self.chosen(self.model, self.models)
        if not self.text or row is None or model is None:
            return
        self.tell(u"Adding...")
        name = core.plain(self.name.getText()).strip()
        about = core.about(row, found, self.chosen(self.units, self.systems)["key"])
        marked = register(self.text, model, name, about)
        done = u"Added: %s > Materials > %s" % (model, name)
        if not marked:
            done += u" (The card number could not be kept, so Check model materials will not list it.)"
        self.tell(done)

    # ── 누른 것 ──

    def on_find(self, sender, sel, ptr):
        self.run(self.find)
        return 1

    def on_setup(self, sender, sel, ptr):
        self.setup = Settings(self)
        self.setup.create()
        self.setup.showModal(self)
        return 1

    def on_purpose(self, sender, sel, ptr):
        self.config["purpose"] = self.chosen(self.purpose, self.purposes) or u""
        core.save_config(self.config)
        self.run(self.show_rows)
        return 1

    def on_units(self, sender, sel, ptr):
        if self.systems:
            self.config["units"] = self.chosen(self.units, self.systems)["key"]
            core.save_config(self.config)
        self.run(self.preview)
        return 1

    def on_row(self, sender, sel, ptr):
        self.run(self.show_formats)
        return 1

    def on_format(self, sender, sel, ptr):
        self.run(self.preview)
        return 1

    def on_add(self, sender, sel, ptr):
        self.run(self.do_add)
        return 1

    def on_check(self, sender, sel, ptr):
        self.run(self.do_check)
        return 1


class MatNexusForm(AFXForm):
    def __init__(self, owner):
        AFXForm.__init__(self, owner)
        self.window = None

    def getFirstDialog(self):
        self.window = Window(self)
        return self.window


toolset = getAFXApp().getAFXMainWindow().getPluginToolset()
toolset.registerGuiMenuButton(
    buttonText="MatNexus",
    object=MatNexusForm(toolset),
    messageId=AFXMode.ID_ACTIVATE,
    kernelInitString="import matnexus_kernel",
    applicableModules=ALL,
    version="0.1",
    author="MatNexus",
    description="Find a material in MatNexus and add it to the current model.",
)
