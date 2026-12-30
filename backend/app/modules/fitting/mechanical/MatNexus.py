# -*- coding: utf-8 -*-
"""MatNexus for Ansys Mechanical (시험판) - 재료를 찾아 바디에 등록한다. Mechanical APDL 과 LS-DYNA 해석.

Mechanical 의 Automation > Scripting 에서 이 파일을 열어 실행한다. 엔진은 IronPython.

카드 형식을 여기서 만들지 않는다. 서버가 내보낸 파일(웹에서 받는 것과 같은 것)을 바디 아래
Commands(LS-DYNA 는 Keyword Snippet)에 넣는다. 고치는 것은 그 자리에 들어가려면 꼭 바꿔야
하는 줄뿐이고, 무엇을 바꾸는지는 `apdl_snippet` 과 `dyna_snippet` 에 있다.

파일 하나로 둔다. Mechanical 은 스크립트의 위치를 알려 주지 않아 옆 파일을 찾을 수 없다.

받는 파일은 서버가 ASCII 로 바꿔 준다(`plugin_routes.ascii_source`). 화면에 뜨는 한글은 `u"..."` 로
적는다. IronPython 2.7 의 문법만 쓴다.
"""

import json
import os
import re
import sys
import time

try:
    from urllib import quote
except ImportError:
    from urllib.parse import quote

#: 내려받을 때 서버가 제 주소를 적는다.
SERVER = u""

TITLE = u"MatNexus"
#: 받은 파일의 머리 주석 「카드 C-000038 · <id>」. 가운데 글자는 저장하다 바뀔 수 있어 안 본다.
CARD = re.compile(r"(C-\d+)[^0-9A-Za-z]{1,5}[0-9a-f]{8}-[0-9a-f]{4}-")
#: 이 이름으로 시작하는 Commands 만 플러그인의 것으로 본다.
PREFIX = u"MatNexus "

#: LS-DYNA 번호의 시작. 곡선 번호가 재료 번호에서 나오고(그대로, 또는 *100+n) Workbench 는 곡선을
#: 1 부터 매기므로, 겹치지 않게 멀리 둔다.
FIRST_MID = 90001
LAST_MID = 99999

SOLVERS = {u"ansys": u"ANSYS", u"dyna": u"LS-DYNA"}


class Problem(Exception):
    """사람에게 그대로 보일 말."""

    def __init__(self, text):
        Exception.__init__(self, text)
        self.text = text


# ── 기록 ────────────────────────────────────────────────────────────────────────

LOG = []


def note(text):
    LOG.append(time.strftime("%H:%M:%S ") + text)
    del LOG[:-200]


def said(error):
    """예외에서 글자를. IronPython 2 의 `str()` 은 한글이 든 예외에서 다시 넘어진다."""
    return getattr(error, "text", None) or u"%s" % (error,)


# ── 설정 ────────────────────────────────────────────────────────────────────────

CONNECTION = ("server", "token")
CHOICES = ("units", "purpose")
SETTINGS = CONNECTION + CHOICES
#: HyperMesh · Ansys · Abaqus 플러그인과 pkg_matfit 이 함께 읽는다.
COMMON = "common.conf"


def config_path(name="mechanical.conf"):
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "MatNexus", name)


def clean_server(text):
    """끝의 `/` 와 `/api` 를 뗀다. 그 밖의 경로는 앞단 서버가 준 것일 수 있어 둔다."""
    return re.sub(r"^(\w+://[^/]+.*?)/+api$", r"\1", text.strip().rstrip("/"))


def read_config(path):
    """값이 있는 줄만. 아는 키가 아닌 줄(주석 등)은 건너뛰고, BOM 과 CRLF 를 견딘다."""
    if not os.path.exists(path):
        return {}
    with open(path, "rb") as handle:
        text = handle.read().decode("utf-8", "replace").lstrip(u"\ufeff")
    found = {}
    for line in text.splitlines():
        key, _, value = line.partition(u"=")
        if key.strip() in SETTINGS and value.strip():
            found[key.strip()] = value.strip()
    if "server" in found:
        found["server"] = clean_server(found["server"])
    return found


def common_pair():
    """CAE 프로그램들이 함께 쓰는 서버 주소와 토큰(ADR 0109). 둘 다 있을 때만 쓴다.

    주소와 토큰을 다른 파일에서 하나씩 가져오면 한 서버의 토큰이 다른 서버로 간다."""
    found = read_config(config_path(COMMON))
    pair = dict((key, found[key]) for key in CONNECTION if key in found)
    return pair if len(pair) == len(CONNECTION) else {}


def load_config():
    """받은 파일에 서버 주소가 적혀 있다. 사람이 고친 설정이, 그보다 함께 쓰는 것이 이긴다."""
    config = dict((key, u"") for key in SETTINGS)
    config["server"] = SERVER
    config.update(read_config(config_path()))
    config.update(common_pair())
    return config


def write_text(path, text):
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    with open(path, "wb") as handle:
        handle.write(text.encode("utf-8"))


def config_text(config, keys):
    return u"".join(u"%s=%s\n" % (key, config[key]) for key in keys if config.get(key))


def save_config(config):
    """단위와 사용목적만. 예전 판이 이 파일에 적어 둔 주소와 토큰은 그대로 남긴다."""
    kept = read_config(config_path())
    write_text(config_path(), config_text(kept, CONNECTION) + config_text(config, CHOICES))


def save_connection(config):
    """설정 창에서 저장할 때. 함께 쓰는 파일에 적고, 제 파일의 주소와 토큰은 지운다."""
    if not all(config[key] for key in CONNECTION):
        return
    write_text(config_path(COMMON), config_text(config, CONNECTION))
    write_text(config_path(), config_text(config, CHOICES))


# ── 서버 ────────────────────────────────────────────────────────────────────────


def send_dotnet(url, token, body):
    """`(상태, 글)`. .NET 으로 부른다 - https 와 사내 인증서를 Windows 가 알아서 한다."""
    from System import Array, Byte
    from System.IO import StreamReader
    from System.Net import (
        HttpWebRequest,
        SecurityProtocolType,
        ServicePointManager,
        WebException,
    )
    from System.Text import Encoding

    try:
        ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12
    except Exception:
        pass  # 이미 운영체제에 맡겨 둔 판이다.
    request = HttpWebRequest.Create(url)
    request.Timeout = 60000
    request.Headers.Add("Authorization", "Bearer " + token)
    try:
        if body is not None:
            data = Encoding.UTF8.GetBytes(body)
            request.Method = "POST"
            request.ContentType = "application/json"
            request.ContentLength = data.Length
            stream = request.GetRequestStream()
            stream.Write(data, 0, data.Length)
            stream.Close()
        response = request.GetResponse()
    except WebException as error:
        response = error.Response
        if response is None:
            raise Problem(u"서버에 연결하지 못했습니다: %s" % error.Message)
    reader = StreamReader(response.GetResponseStream(), Encoding.UTF8)
    try:
        return int(response.StatusCode), reader.ReadToEnd()
    finally:
        reader.Close()
        response.Close()


class Server(object):
    def __init__(self, config, send=send_dotnet):
        self.config = config
        self.send = send

    def ask(self, path, text):
        server = self.config["server"].rstrip("/")
        return self.send(server + "/api" + path, self.config["token"], text)

    def fetch(self, path, body=None):
        used = (self.config["server"], self.config["token"])
        if not all(used):
            raise Problem(u"서버 주소와 토큰을 먼저 설정하세요.")
        text = None if body is None else json.dumps(body)
        status, answer = self.ask(path, text)
        if status == 401 and self.renewed(used):
            status, answer = self.ask(path, text)
        note(u"%s %s -> %s" % (u"GET" if body is None else u"POST", path, status))
        if status == 200:
            return answer
        if status == 401:
            raise Problem(
                u"토큰이 유효하지 않습니다. MatNexus 의 「CAE 플러그인 › 토큰 발급」 에서 새로 발급하세요."
            )
        try:
            why = json.loads(answer)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            why = u"HTTP %s" % status
        raise Problem(why)

    def renewed(self, used):
        """다른 프로그램이 그새 함께 쓰는 파일에 새 토큰을 적었으면 그것으로 바꾼다."""
        pair = common_pair()
        if not pair or (pair["server"], pair["token"]) == used:
            return False
        self.config.update(pair)
        return True

    def read(self, path, body=None):
        return json.loads(self.fetch(path, body))

    def search(self, text):
        """재료 이름과 적용 제품 · 부품 이름으로 찾아, 재료마다 목적별 준비 상태를 붙인다."""
        text = text.strip()
        asks = ["/materials?limit=50"]
        if text:
            word = quote(text.encode("utf-8"), safe="")
            asks = [asks[0] + "&q=" + word, asks[0] + "&use=" + word]
        ids = []
        for ask in asks:
            for one in self.read(ask)["items"]:
                if one["id"] not in ids:
                    ids.append(one["id"])
        if not ids:
            return []
        return self.read("/fitting/purpose-readiness", {"material_ids": ids})

    def deck(self, found, units, mid):
        """웹의 「받기」 와 같은 주소다."""
        return self.fetch(
            "/fitting/cards/%s/export?format=%s&units=%s&mid=%d"
            % (found["card_id"], found["key"], quote(units.encode("utf-8"), safe=""), mid)
        )


def choices(row, solver, purpose):
    """이 재료가 그 솔버로 낼 수 있는 카드. 목적에 맞는 것(full)이 앞이고 한 형식은 한 번만."""
    found = []
    for one in row["purposes"]:
        if purpose and one["key"] != purpose:
            continue
        for state in one["solvers"]:
            if state["key"] == solver:
                found.extend(made for made in state["formats"] if made["ready"])
    out = []
    for made in sorted(found, key=lambda made: made["level"] != "full"):
        if made["key"] not in [one["key"] for one in out]:
            out.append(made)
    return out


# ── 모델에 넣은 카드 다시 보기 ──────────────────────────────────────────────────


def check(server, used, units):
    """`used` 는 `[(모델의 자리, 카드 번호, 형식), ...]`. 서버의 최신 카드와 견준 답에 `where` 를 붙여,
    볼 것이 있는 재료부터 준다. 무엇이 다른지 적는 글은 서버가 만든다."""
    places, order = {}, []
    for where, code, key in used:
        if (code, key) not in places:
            places[(code, key)] = []
            order.append((code, key))
        places[(code, key)].append(where)
    if not order:
        return []
    items = [{"card_code": code, "format": key} for code, key in order]
    found = server.read("/fitting/card-updates", {"items": items, "units": units})
    for one in found:
        one["where"] = places[(one["card_code"], one["format"])]
    return sorted(found, key=lambda one: not one["alert"])


def alerts(found):
    return len([one for one in found if one["alert"]])


def check_lines(found, place):
    """견준 결과를 사람이 읽을 줄들로. `place` 는 자리를 부르는 말."""
    if not found:
        return [u"이 모델에는 플러그인으로 등록한 MatNexus 재료가 없습니다."]
    lines = [u"재료 %d종 모두 바꿀 것이 없습니다." % len(found)]
    if alerts(found):
        lines = [u"재료 %d종 중 %d종을 확인하세요." % (len(found), alerts(found))]
    for one in found:
        head = u"[확인] " if one["alert"] else u""
        lines += [u"", u"%s%s · %s" % (head, one["material_name"] or u"?", one["card_code"])]
        lines.append(u"  %s: %s" % (place, u", ".join(one["where"])))
        lines.append(u"  " + one["message"])
        lines += [u"    " + change for change in one["changes"]]
    return lines


HINT = u"카드 번호로 견줍니다. 등록한 뒤 모델에서 직접 고친 값은 보지 않습니다."


# ── 받은 파일을 Commands 에 들어갈 꼴로 ─────────────────────────────────────────


def apdl_snippet(text):
    """`MNX_MAT = <번호>` 한 줄만 `matid` 로 바꾼다. Mechanical 이 그 바디의 재료 번호를 넣어 준다.

    번호가 그대로 남으면 남의 재료를 덮는다 - 그 줄이 하나가 아니면 넣지 않는다.
    """
    made, count = re.subn(r"(?m)^MNX_MAT = \d+[ \t]*$", "MNX_MAT = matid", text)
    if count != 1:
        raise Problem(u"받은 파일에서 재료 번호 줄을 찾지 못했습니다. 등록하지 않았습니다.")
    return made


def dyna_snippet(text):
    """`*KEYWORD` 와 `*END` 를 빼고, 머리 주석을 첫 키워드 바로 아래로 옮긴다. 자료 줄은 그대로다.

    `*END` 가 남으면 LS-DYNA 가 거기서 입력을 끝낸다. 주석을 옮기는 것은 Keyword Snippet 의 첫
    줄이 `*` 로 시작하는 키워드여야 하기 때문이다(LS-DYNA User's Guide). 재료 번호는 Workbench 가
    그 바디의 *PART 에 맞춰 바꾼다.
    """
    lines = [
        line
        for line in text.splitlines()
        if line.strip().upper() not in ("*KEYWORD", "*END")
    ]
    while lines and not lines[-1].strip():
        lines.pop()
    first = next((at for at, line in enumerate(lines) if line.startswith("*")), None)
    materials = [line for line in lines if line.upper().startswith("*MAT_")]
    if first is None or len(materials) != 1:
        raise Problem(u"받은 파일에 재료 키워드가 하나가 아닙니다. 등록하지 않았습니다.")
    if [line for line in lines[:first] if not line.startswith("$")]:
        raise Problem(u"받은 파일의 머리를 읽을 수 없습니다. 등록하지 않았습니다.")
    return "\n".join([lines[first]] + lines[:first] + lines[first + 1 :])


#: 온도가 든 명령. 우리 파일의 온도는 절대온도라, 섭씨로 푸는 모델에 넣으면 273 도 어긋난다.
ABSOLUTE = re.compile(
    r"(?m)^(MPTEMP,\d|TBTEMP,|MP,REFT,|TB,SHIFT,|TB,CREEP,|TB,RATE,.*ANAND)"
)

#: 구조 재료를 통째로 새로 쓰는 파일. 열 · 흡습 파일은 이 줄이 없어 구조 파일과 함께 둔다.
REPLACES = "TBDELE,ALL,"


# ── Mechanical ──────────────────────────────────────────────────────────────────


def kind(item):
    return str(getattr(item, "DataModelObjectCategory", "")).split(".")[-1]


def solver_key(name):
    """Mechanical 이 말하는 솔버 이름 -> MatNexus 솔버 key. 모르면 None."""
    name = re.sub("[^a-z]", "", str(name).lower())
    if "dyna" in name:
        return u"dyna"
    if "ansys" in name or "apdl" in name:
        return u"ansys"
    return None


def unit_triple(name, solver):
    """단위계 이름 -> 솔버가 푸는 `(질량, 길이, 시간)`. 모르면 None.

    Mechanical APDL 은 mm 를 쓰는 계(kg · tonne · dat, 그리고 ms 를 쓰는 둘)를 모두 mm · t · N · s
    로 푼다(Mechanical User's Guide, Understanding Solving Units). LS-DYNA 의 `mm,ms,kg` 는 그대로다.
    """
    name = re.sub("[^a-z]", "", str(name).lower().replace(u"\u03bc", "u").replace(u"\xb5", "u"))
    name = name.replace("standard", "").replace("consistent", "")
    if name.startswith("nmm"):
        return ("tonne", "mm", "s")
    if name in ("knms", "gmms", "mmmskg"):
        if solver == "ansys":
            return ("tonne", "mm", "s")
        return ("kg", "mm", "ms") if name != "gmms" else None
    if name == "mks":
        return ("kg", "m", "s")
    return None


class Mechanical(object):
    def __init__(self, api):
        self.api = api
        self.model = api.DataModel.Project.Model

    def bodies(self, suppressed=False):
        """바디 전부, 트리 차례로. 억제한 것은 달라고 할 때만."""
        out = []

        def walk(item):
            for child in item.Children or []:
                if kind(child) == "Body":
                    if suppressed or not child.Suppressed:
                        out.append(child)
                else:
                    walk(child)

        walk(self.model.Geometry)
        return out

    def picked(self):
        """지금 고른 바디의 ObjectId. 트리에서 고른 것(파트면 그 아래 전부)과 화면에서 고른 바디."""
        chosen = set(item.ObjectId for item in self.api.DataModel.Tree.ActiveObjects)
        try:
            shapes = set(self.api.SelectionManager.CurrentSelection.Ids)
        except Exception:
            shapes = set()
        out = []
        for body in self.bodies():
            parent = getattr(body, "Parent", None)
            found = body.ObjectId in chosen or (
                kind(parent) == "Part" and parent.ObjectId in chosen
            )
            if not found and shapes:
                found = body.GetGeoBody().Id in shapes
            if found:
                out.append(body.ObjectId)
        return out

    def snippets(self, body):
        return [item for item in body.Children or [] if kind(item) == "CommandSnippet"]

    def registered(self):
        """플러그인이 넣어 지금 쓰이는 재료들: `[(바디 이름, 카드 번호, 형식), ...]`."""
        out = []
        for body in self.bodies():
            for snippet in self.snippets(body):
                if snippet.Suppressed or not snippet.Name.startswith(PREFIX):
                    continue
                card = CARD.search(snippet.Input)
                key = re.search(r"\[(\w+)\]\s*$", snippet.Name)
                if card and key:
                    out.append((body.Name, card.group(1), key.group(1)))
                else:
                    note(u"no card in %s / %s" % (body.Name, snippet.Name))
        return out

    def solver(self):
        """모델의 솔버. 섞여 있거나 이름을 모르면 None 이고, 그때는 사람이 고른다."""
        names = [getattr(one, "SolverName", "") for one in self.model.Analyses]
        note(u"solvers: %s" % names)
        found = set(solver_key(name) for name in names)
        return found.pop() if len(found) == 1 else None

    def units(self, solver):
        """그 솔버의 해석이 푸는 단위계 이름들. 못 읽은 해석이 있으면 빈 목록."""
        out = []
        for one in self.model.Analyses:
            if solver_key(getattr(one, "SolverName", "")) not in (solver, None):
                continue
            try:
                name = self.dyna_units(one) if solver == "dyna" else self.apdl_units(one)
            except Exception as error:
                note(u"units: %s" % said(error))
                name = None
            if not name:
                return []
            if name not in out:
                out.append(name)
        note(u"units: %s" % out)
        return out

    def apdl_units(self, analysis):
        settings = analysis.AnalysisSettings
        if str(settings.SolverUnits).split(".")[-1] == "Manual":
            return str(settings.SolverUnitSystem).split(".")[-1]
        return str(self.api.Application.ActiveUnitSystem).split(".")[-1]

    def dyna_units(self, analysis):
        for one in analysis.Solver.Properties:
            if "unit system" in (u"%s %s" % (one.Name, one.Caption)).lower():
                return u"%s" % (getattr(one, "ValueString", None) or one.Value)
        return None

    def kelvin(self):
        return "kelvin" in str(self.api.Application.ActiveMetricTemperatureUnit).lower()

    def free_mids(self, count):
        """MatNexus 가 넣은 어느 것도 안 쓰는 LS-DYNA 번호들. 억제한 바디도 본다 - 다시 켤 수 있다."""
        used = set()
        for body in self.bodies(suppressed=True):
            for snippet in self.snippets(body):
                # 번호는 고정 10칸 안에 있고 곡선은 *100+n 이라, 앞 다섯 자리로 본다.
                for found in re.findall(r"(?<![\d.])(9\d{4})(?:\d\d)?(?![\d.])", snippet.Input):
                    used.add(int(found))
        out = []
        mid = FIRST_MID
        while len(out) < count:
            if mid > LAST_MID:
                raise Problem(u"쓸 수 있는 LS-DYNA 재료 번호가 없습니다.")
            if mid not in used:
                out.append(mid)
            mid += 1
        return out

    def put(self, body, name, text, solver):
        """바디 아래 Commands 하나를 만들고, 넣은 글이 그대로 들어갔는지 되읽어 본다."""
        made = body.AddCommandSnippet()
        try:
            target = str(made.SolverTarget).split(".")[-1]
            if solver_key(target) not in (solver, None):
                raise Problem(u"이 바디의 Commands 는 %s 로 나갑니다." % target)
            made.Name = name
            made.Input = text
            if made.Input.replace("\r\n", "\n").strip() != text.strip():
                raise Problem(u"Commands 에 넣은 내용이 받은 파일과 다릅니다.")
        except Exception:
            made.Delete()
            raise
        return made

    def retire(self, body, fresh, solver):
        """같은 바디에 전에 넣은 MatNexus 재료를 끈다(지우지 않는다). 끈 수를 돌려준다."""
        count = 0
        for old in self.snippets(body):
            if old.ObjectId == fresh.ObjectId or old.Suppressed:
                continue
            if not old.Name.startswith(PREFIX):
                continue
            same = old.Name.split("[")[-1] == fresh.Name.split("[")[-1]
            both = REPLACES in old.Input and REPLACES in fresh.Input
            if solver == "dyna" or same or both:
                old.Suppressed = True
                count += 1
        return count


def register(server, host, row, found, solver, units, bodies):
    """고른 바디마다 재료를 넣는다. 사람에게 보일 글을 돌려준다.

    파일을 전부 받고 확인한 뒤에 모델을 건드린다.
    """
    if not bodies:
        raise Problem(u"재료를 넣을 바디를 고르세요.")
    now = host.solver()
    if now is not None and now != solver:
        raise Problem(u"지금 모델의 솔버와 다른 카드입니다.")
    if solver == "dyna":
        texts = [
            dyna_snippet(server.deck(found, units, mid)) for mid in host.free_mids(len(bodies))
        ]
    else:
        text = apdl_snippet(server.deck(found, units, 1))
        if ABSOLUTE.search(text) and not host.kelvin():
            raise Problem(
                u"이 카드의 온도는 절대온도(K)인데 모델은 섭씨입니다. "
                u"Mechanical 의 Units 에서 Kelvin 을 고른 뒤 다시 등록하세요."
            )
        texts = [text] * len(bodies)
    name = u"%s%s [%s]" % (PREFIX, row["material_name"], found["key"])
    done, off = [], 0
    for body, text in zip(bodies, texts):
        try:
            fresh = host.put(body, name, text, solver)
            done.append(body.Name)
            off += host.retire(body, fresh, solver)
        except Exception as error:
            note(u"%s: %s" % (body.Name, said(error)))
            raise Problem(
                u"%s 에서 멈췄습니다: %s (먼저 등록된 바디 %d개)"
                % (body.Name, said(error), len(done))
            )
    note(u"registered %s -> %s" % (name, done))
    made = u"등록했습니다: %s, 바디 %d개" % (row["material_name"], len(done))
    if off:
        made += u" (전에 넣은 MatNexus 재료 %d개는 껐습니다)" % off
    return made


# ── 화면 ────────────────────────────────────────────────────────────────────────


def build_window(host, server):
    """창 하나: 찾기 -> 재료와 바디 고르기 -> 받을 파일 확인 -> 등록."""
    import clr

    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    import System.Windows.Forms as forms
    from System.Drawing import Color, Font, Size

    config = server.config

    def grid(columns, rows):
        """칸의 크기. 0 은 내용만큼, 나머지는 남은 자리의 백분율."""
        made = forms.TableLayoutPanel()
        made.Dock = forms.DockStyle.Fill
        made.AutoSize = True
        made.ColumnCount = len(columns)
        made.RowCount = len(rows)
        for size in columns:
            made.ColumnStyles.Add(
                forms.ColumnStyle(forms.SizeType.Percent, size)
                if size
                else forms.ColumnStyle(forms.SizeType.AutoSize)
            )
        for size in rows:
            made.RowStyles.Add(
                forms.RowStyle(forms.SizeType.Percent, size)
                if size
                else forms.RowStyle(forms.SizeType.AutoSize)
            )
        return made

    def label(text):
        made = forms.Label()
        made.Text = text
        made.AutoSize = True
        made.Anchor = forms.AnchorStyles.Left
        return made

    def button(text):
        made = forms.Button()
        made.Text = text
        made.AutoSize = True
        return made

    def combo():
        made = forms.ComboBox()
        made.DropDownStyle = forms.ComboBoxStyle.DropDownList
        made.Dock = forms.DockStyle.Fill
        return made

    class Window(forms.Form):
        def __init__(self):
            self.rows = []
            self.offered = []
            self.solvers = []
            self.purposes = []
            self.systems = []
            self.basic_notes = {}
            self.filling = False
            self.Text = TITLE
            self.ClientSize = Size(920, 700)
            self.MinimumSize = Size(720, 560)
            self.StartPosition = forms.FormStartPosition.CenterScreen
            self.ShowInTaskbar = False
            self.MinimizeBox = False
            self.Padding = forms.Padding(8)
            self.lay_out()
            self.fill_bodies()
            self.Shown += lambda *_: self.start()

        def lay_out(self):
            page = grid([100], [0, 0, 45, 0, 0, 55, 0])
            top = grid([100, 0, 0, 0], [0])
            self.query = forms.TextBox()
            self.query.Dock = forms.DockStyle.Fill
            self.query.KeyDown += self.on_key
            self.find = button(u"찾기")
            self.find.Click += lambda *_: self.run(self.do_find)
            self.check = button(u"모델 재료 확인")
            self.check.Click += lambda *_: self.run(self.do_check)
            setup = button(u"설정")
            setup.Click += lambda *_: self.settings()
            for at, item in enumerate([self.query, self.find, self.check, setup]):
                top.Controls.Add(item, at, 0)

            pick = grid([0, 25, 0, 33, 0, 42], [0])
            self.solver, self.purpose, self.units = combo(), combo(), combo()
            self.solver.SelectedIndexChanged += lambda *_: self.changed(self.on_solver)
            self.purpose.SelectedIndexChanged += lambda *_: self.changed(self.on_purpose)
            self.units.SelectedIndexChanged += lambda *_: self.changed(self.on_units)
            for at, (text, item) in enumerate(
                [(u"솔버", self.solver), (u"사용목적", self.purpose), (u"단위계", self.units)]
            ):
                pick.Controls.Add(label(text), at * 2, 0)
                pick.Controls.Add(item, at * 2 + 1, 0)

            lists = grid([68, 32], [100])
            self.list = forms.ListView()
            self.list.View = forms.View.Details
            self.list.FullRowSelect = True
            self.list.MultiSelect = False
            self.list.HideSelection = False
            self.list.Dock = forms.DockStyle.Fill
            for text, width in ((u"번호", 100), (u"재료", 240), (u"카드", 230)):
                self.list.Columns.Add(text, width)
            self.list.SelectedIndexChanged += lambda *_: self.changed(self.show_formats)
            side = grid([100], [0, 100])
            side.Controls.Add(label(u"재료를 넣을 바디"), 0, 0)
            self.bodies = forms.CheckedListBox()
            self.bodies.CheckOnClick = True
            self.bodies.IntegralHeight = False
            self.bodies.Dock = forms.DockStyle.Fill
            side.Controls.Add(self.bodies, 0, 1)
            lists.Controls.Add(self.list, 0, 0)
            lists.Controls.Add(side, 1, 0)

            line = grid([0, 100], [0])
            self.format = combo()
            self.format.SelectedIndexChanged += lambda *_: self.changed(self.preview)
            line.Controls.Add(label(u"카드"), 0, 0)
            line.Controls.Add(self.format, 1, 0)

            self.warn = label(u"")
            self.warn.ForeColor = Color.FromArgb(161, 92, 0)
            self.warn.MaximumSize = Size(880, 0)

            self.file = forms.TextBox()
            self.file.Multiline = True
            self.file.ReadOnly = True
            self.file.WordWrap = False
            self.file.ScrollBars = forms.ScrollBars.Both
            self.file.Dock = forms.DockStyle.Fill
            self.file.Font = Font("Consolas", 9)

            foot = grid([100, 0], [0])
            self.status = label(u"")
            self.status.MaximumSize = Size(740, 0)
            self.add = button(u"바디에 등록")
            self.add.Enabled = False
            self.add.Click += lambda *_: self.run(self.do_add)
            foot.Controls.Add(self.status, 0, 0)
            foot.Controls.Add(self.add, 1, 0)

            for at, item in enumerate([top, pick, lists, line, self.warn, self.file, foot]):
                page.Controls.Add(item, 0, at)
            self.Controls.Add(page)

        def on_key(self, sender, event):
            if event.KeyCode == forms.Keys.Enter:
                event.SuppressKeyPress = True
                self.run(self.do_find)

        def fill_bodies(self):
            picked = host.picked()
            self.targets = host.bodies()
            for body in self.targets:
                parent = getattr(body, "Parent", None)
                name = body.Name
                if kind(parent) == "Part" and parent.Name != name:
                    name = u"%s / %s" % (parent.Name, name)
                self.bodies.Items.Add(name, body.ObjectId in picked)

        def start(self):
            if config["server"] and config["token"]:
                self.run(self.connect)
            else:
                self.settings()

        def run(self, step):
            """한 걸음. 실패하면 까닭을 아래 줄에 적는다 - 창은 닫히지 않는다."""
            self.Cursor = forms.Cursors.WaitCursor
            self.add.Enabled = False
            try:
                step()
            except Exception as error:
                note(u"error: %s" % said(error))
                self.say(said(error))
            finally:
                self.Cursor = forms.Cursors.Default
                self.add.Enabled = self.ready()

        def changed(self, step):
            """사람이 고른 것만. 우리가 목록을 채우는 동안에는 안 움직인다."""
            if not self.filling:
                self.run(step)

        def say(self, text):
            self.status.Text = text
            self.status.Refresh()

        def fill(self, box, names, at):
            self.filling = True
            try:
                box.Items.Clear()
                for name in names:
                    box.Items.Add(name)
                box.SelectedIndex = at if names else -1
            finally:
                self.filling = False

        def chosen(self, box, table):
            return table[box.SelectedIndex] if 0 <= box.SelectedIndex < len(table) else None

        def connect(self):
            self.say(u"연결하는 중...")
            purposes = server.read("/fitting/purposes")
            self.systems = server.read("/fitting/unit-systems")
            self.basic_notes = dict((one["key"], one["basic_note"]) for one in purposes)
            self.purposes = [u""] + [one["key"] for one in purposes]
            kept = config["purpose"] if config["purpose"] in self.purposes else u""
            self.fill(
                self.purpose,
                [u"전체"] + [one["label"] for one in purposes],
                self.purposes.index(kept),
            )
            self.solvers = sorted(SOLVERS)
            now = host.solver()
            self.fill(
                self.solver,
                [SOLVERS[key] for key in self.solvers],
                self.solvers.index(now or u"ansys"),
            )
            self.solver.Enabled = now is None
            self.fix_units()
            self.do_find()
            try:
                self.look()
            except Exception as error:
                # 못 봐도 찾기와 등록은 막지 않는다 - 단추에 수가 안 붙을 뿐이다.
                note(u"check: %s" % said(error))

        def look(self):
            """모델의 재료를 최신 카드와 견주고, 볼 것이 몇인지 단추에 적는다."""
            self.check.Text = u"모델 재료 확인"
            found = check(server, host.registered(), self.chosen(self.units, self.systems)["key"])
            if alerts(found):
                self.check.Text += u" (%d)" % alerts(found)
            return found

        def do_check(self):
            if not self.systems:
                self.connect()
            found = self.look()
            form = forms.Form()
            form.Text = u"모델 재료 확인"
            form.ClientSize = Size(640, 420)
            form.StartPosition = forms.FormStartPosition.CenterParent
            form.MinimizeBox = form.MaximizeBox = False
            form.Padding = forms.Padding(8)
            page = grid([100, 0], [100, 0])
            text = forms.TextBox()
            text.Multiline = text.ReadOnly = True
            text.ScrollBars = forms.ScrollBars.Vertical
            text.Dock = forms.DockStyle.Fill

            def fill(found):
                text.Text = u"\r\n".join(check_lines(found, u"바디"))
                text.Select(0, 0)

            def again(*_):
                try:
                    fill(self.look())
                except Exception as error:
                    text.Text = said(error)

            refresh = button(u"새로고침")
            refresh.Click += again
            page.Controls.Add(text, 0, 0)
            page.SetColumnSpan(text, 2)
            page.Controls.Add(label(HINT), 0, 1)
            page.Controls.Add(refresh, 1, 1)
            form.Controls.Add(page)
            fill(found)
            form.ShowDialog(self)

        def fix_units(self):
            """단위계는 모델이 정한다. 읽지 못했을 때만 사람이 고른다."""
            self.blocked = u""
            self.known = False
            solver = self.chosen(self.solver, self.solvers)
            names = host.units(solver)
            wanted = config["units"]
            if names:
                triples = set(unit_triple(name, solver) for name in names)
                triple = triples.pop() if len(triples) == 1 else None
                match = [
                    one["key"]
                    for one in self.systems
                    if (one["mass"], one["length"], one["time"]) == triple
                ]
                if match:
                    self.known = True
                    wanted = match[0]
                else:
                    self.blocked = (
                        u"모델의 단위계(%s)에 맞는 MatNexus 단위계가 없습니다. "
                        u"해석의 단위계를 mm·t·N·s 나 m·kg·N·s 로 바꾸세요." % u", ".join(names)
                    )
            keys = [one["key"] for one in self.systems]
            if wanted not in keys:
                wanted = [one["key"] for one in self.systems if one["is_default"]][0]
            self.fill(
                self.units, [one["label"] for one in self.systems], keys.index(wanted)
            )
            self.units.Enabled = not self.known

        def on_solver(self):
            self.fix_units()
            self.show_rows()

        def on_purpose(self):
            config["purpose"] = self.chosen(self.purpose, self.purposes)
            save_config(config)
            self.show_rows()

        def on_units(self):
            config["units"] = self.chosen(self.units, self.systems)["key"]
            save_config(config)
            self.preview()

        def do_find(self):
            if not self.systems:
                return self.connect()
            self.say(u"찾는 중...")
            self.rows = server.search(self.query.Text)
            self.show_rows()
            self.say(u"재료 %d종" % len(self.rows) if self.rows else u"찾은 재료가 없습니다.")

        def show_rows(self):
            solver = self.chosen(self.solver, self.solvers)
            purpose = self.chosen(self.purpose, self.purposes)
            ready, later = [], []
            for row in self.rows:
                found = choices(row, solver, purpose)
                text = u"%s 카드 없음" % SOLVERS[solver]
                if found:
                    text = found[0]["label"]
                    if len(found) > 1:
                        text += u" 외 %d" % (len(found) - 1)
                (ready if found else later).append((row, text))
            self.filling = True
            try:
                self.list.Items.Clear()
                for at, (row, text) in enumerate(ready + later):
                    item = forms.ListViewItem(row["material_code"])
                    item.SubItems.Add(row["material_name"])
                    item.SubItems.Add(text)
                    if at >= len(ready):
                        item.ForeColor = Color.Gray
                    self.list.Items.Add(item)
            finally:
                self.filling = False
            self.shown = [row for row, _ in ready + later]
            self.show_formats()

        def row(self):
            found = self.list.SelectedIndices
            return self.shown[found[0]] if self.rows and found.Count else None

        def show_formats(self):
            row = self.row()
            self.offered = []
            if row is not None:
                self.offered = choices(
                    row,
                    self.chosen(self.solver, self.solvers),
                    self.chosen(self.purpose, self.purposes),
                )
            names = []
            for one in self.offered:
                name = u"%s · %s" % (one["label"], one["card_code"])
                names.append(name if one["card_status"] == "published" else name + u" · 초안")
            self.fill(self.format, names, 0)
            self.preview()

        def preview(self):
            self.file.Text = u""
            self.warn.Text = self.blocked
            found = self.chosen(self.format, self.offered)
            if found is None or self.blocked:
                return
            solver = self.chosen(self.solver, self.solvers)
            system = self.chosen(self.units, self.systems)
            text = server.deck(found, system["key"], 1 if solver == "ansys" else FIRST_MID)
            text = apdl_snippet(text) if solver == "ansys" else dyna_snippet(text)
            warn = []
            if not self.known:
                warn.append(
                    u"모델의 단위계를 읽지 못했습니다. %s 로 푸는 해석인지 직접 확인하세요."
                    % system["label"]
                )
            purpose = self.chosen(self.purpose, self.purposes)
            if not purpose:
                warn.append(u"사용목적을 고르면 그 목적에 맞는 카드인지 알려 줍니다.")
            elif found["level"] == "basic":
                warn.append(u"이 목적에는 모자란 카드: %s." % self.basic_notes[purpose])
            if found["card_status"] != "published":
                warn.append(u"아직 확정되지 않은 초안입니다.")
            if solver == "ansys":
                warn.append(
                    u"이 파일에 없는 물성은 바디에 지정된 Engineering Data 재료의 값이 쓰입니다."
                )
            self.warn.Text = u" ".join(warn)
            self.file.Text = text.replace("\n", "\r\n")

        def ready(self):
            return bool(self.systems and not self.blocked and self.file.Text)

        def do_add(self):
            if not self.ready():
                return
            self.say(u"등록하는 중...")
            self.say(
                register(
                    server,
                    host,
                    self.row(),
                    self.chosen(self.format, self.offered),
                    self.chosen(self.solver, self.solvers),
                    self.chosen(self.units, self.systems)["key"],
                    [self.targets[at] for at in self.bodies.CheckedIndices],
                )
            )

        def settings(self):
            form = forms.Form()
            form.Text = u"MatNexus 설정"
            form.ClientSize = Size(520, 150)
            form.FormBorderStyle = forms.FormBorderStyle.FixedDialog
            form.StartPosition = forms.FormStartPosition.CenterParent
            form.MinimizeBox = form.MaximizeBox = False
            form.Padding = forms.Padding(8)
            page = grid([0, 100], [0, 0, 0, 0])
            boxes = {}
            for at, (key, text) in enumerate([("server", u"서버 주소"), ("token", u"토큰")]):
                boxes[key] = forms.TextBox()
                boxes[key].Text = config[key]
                boxes[key].Dock = forms.DockStyle.Fill
                page.Controls.Add(label(text), 0, at)
                page.Controls.Add(boxes[key], 1, at)
            boxes["token"].UseSystemPasswordChar = True
            page.Controls.Add(
                label(u"「CAE 플러그인 › 토큰 발급」 에서 받습니다. HyperMesh · Abaqus 와 함께 씁니다."), 1, 2
            )
            line = forms.FlowLayoutPanel()
            line.AutoSize = True
            line.FlowDirection = forms.FlowDirection.RightToLeft
            line.Dock = forms.DockStyle.Fill
            save = button(u"저장하고 연결")
            save.DialogResult = forms.DialogResult.OK
            report_button = button(u"문의용 기록 복사")
            report_button.Click += lambda *_: forms.Clipboard.SetText(report(host, config))
            line.Controls.Add(save)
            line.Controls.Add(report_button)
            page.Controls.Add(line, 1, 3)
            form.Controls.Add(page)
            form.AcceptButton = save
            if form.ShowDialog(self) == forms.DialogResult.OK:
                config["server"] = clean_server(boxes["server"].Text)
                config["token"] = boxes["token"].Text.strip() or config["token"]
                save_connection(config)
                self.run(self.connect)

    return Window()


def report(host, config):
    """문의할 때 붙여 넣는 글. 토큰은 싣지 않는다."""
    lines = [u"Python: %s" % sys.version.replace("\n", " "), u"Server: %s" % config["server"]]
    for name in ("ProductVersion", "Version"):
        found = getattr(host.api.Application, name, None)
        if found is not None:
            lines.append(u"Mechanical: %s" % found)
            break
    return u"\r\n".join(lines + LOG)


def main(api):
    if sys.platform != "cli":
        raise Exception(u"MatNexus: Scripting 창의 엔진을 IronPython 으로 바꾼 뒤 실행하세요.")
    # 창이 떠 있는 동안 Mechanical 은 기다린다. 바디는 창 안의 목록에서 고른다.
    build_window(Mechanical(api), Server(load_config())).ShowDialog()


# Mechanical 안에서만 창을 연다. 시험은 이 파일을 읽어 함수만 부른다.
if "ExtAPI" in globals():
    main(ExtAPI)  # noqa: F821
