# -*- coding: utf-8 -*-
"""MatNexus for Abaqus/CAE - 화면도 Abaqus 도 모르는 부분: 설정, 통신, 카드 고르기, 받은 파일 읽기.

GUI 프로세스(`matnexus_plugin`)와 커널 프로세스(`matnexus_kernel`)가 함께 부른다.

카드 형식을 여기서 만들지 않는다. 서버가 내보낸 파일(웹에서 받는 것과 같은 것)의 재료 키워드와
숫자를 그대로 Abaqus 의 입력 파일 가져오기에 넘긴다.

Abaqus 2023 까지는 Python 2.7, 2024 부터는 3.10 이다. 둘 다에서 도는 문법만 쓴다. 받는 파일은 서버가
ASCII 로 바꿔 준다(`plugin_routes.ascii_source`).

**화면 글은 영어(ASCII)로 적는다.** Abaqus/CAE 의 창은 Windows 코드 페이지에 있는 글자만 받는다. 영문
Windows 의 Abaqus 2022 에서 한글 이름표 하나 때문에 창이 안 열렸다(2026-12-28). 서버가 주는 한글은
`fits` 로 보고, 못 보일 때는 영어를 대신 적는다.
"""

import json
import os
import re
import sys
import time

try:
    from urllib import quote

    from urllib2 import HTTPError, Request, URLError, urlopen
except ImportError:
    from urllib.error import HTTPError, URLError
    from urllib.parse import quote
    from urllib.request import Request, urlopen

HERE = os.path.dirname(os.path.abspath(__file__))
SOLVER = u"abaqus"


class Problem(Exception):
    """사람에게 그대로 보일 말."""

    def __init__(self, text):
        Exception.__init__(self, text)
        self.text = text


# ── 글자 ────────────────────────────────────────────────────────────────────────


#: Abaqus 의 창이 받는 글자들 - Windows 의 코드 페이지.
CODEC = "mbcs" if os.name == "nt" else "utf-8"


def fits(text):
    """Abaqus 의 창에 그대로 보일 수 있는 글인가."""
    try:
        text.encode("ascii")
        return True
    except UnicodeError:
        pass
    try:
        # 못 옮기는 글자에서 예외를 내는 판도, 조용히 `?` 로 바꾸는 판도 있다.
        return text.encode(CODEC).decode(CODEC) == text
    except Exception:
        return False


def fit(text):
    """못 보이는 글자만 `?` 로."""
    if fits(text):
        return text
    return u"".join(one if fits(one) else u"?" for one in text)


def shown(text, instead):
    """서버가 준 한글을, 이 Windows 가 못 보이면 `instead` 로."""
    return text if fits(text) else instead


def native(text):
    """Abaqus 에 넘길 글. Python 2 의 Abaqus 는 유니코드 객체가 아니라 Windows 코드 페이지의 바이트를 받는다."""
    if sys.version_info[0] > 2:
        return text
    made = fit(text)
    try:
        return made.encode("ascii")
    except UnicodeError:
        return made.encode(CODEC)


def plain(text):
    """Abaqus 가 준 글을 유니코드로. `native` 의 반대."""
    if isinstance(text, bytes):
        return text.decode(CODEC, "replace")
    return text


def said(error):
    """예외에서 글자를. Python 2 의 `str()` 은 한글이 든 예외에서 다시 넘어진다."""
    text = getattr(error, "text", None)
    if text is not None:
        return text
    try:
        return u"%s: %s" % (type(error).__name__, plain(str(error)))
    except UnicodeError:
        return u"%s: %r" % (type(error).__name__, error)


# ── 기록 ────────────────────────────────────────────────────────────────────────

LOG = []


def note(text):
    LOG.append(time.strftime("%H:%M:%S ") + text)
    del LOG[:-200]


# ── 설정 ────────────────────────────────────────────────────────────────────────

CONNECTION = ("server", "token")
CHOICES = ("units", "purpose")
SETTINGS = CONNECTION + CHOICES
#: HyperMesh · Ansys · Abaqus 플러그인과 pkg_matfit 이 함께 읽는다.
COMMON = "common.conf"


def config_path(name="abaqus.conf"):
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
    """받은 꾸러미에 서버 주소가 적혀 있다. 사람이 고친 설정이, 그보다 함께 쓰는 것이 이긴다."""
    config = dict((key, u"") for key in SETTINGS)
    config.update(read_config(os.path.join(HERE, "server.conf")))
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


def send_urllib(url, token, body):
    """`(상태, 글)`."""
    request = Request(url, None if body is None else body.encode("utf-8"))
    request.add_header("Authorization", "Bearer " + token)
    request.add_header("Content-Type", "application/json")
    try:
        response = urlopen(request, timeout=30)
    except HTTPError as error:
        response = error
    except URLError as error:
        raise Problem(u"Cannot reach the MatNexus server: %s" % said(error))
    try:
        return response.getcode(), response.read().decode("utf-8")
    finally:
        response.close()


class Server(object):
    def __init__(self, config, send=send_urllib):
        self.config = config
        self.send = send

    def ask(self, path, text):
        # Python 2 의 http 는 주소가 유니코드면 본문까지 유니코드로 이어 붙이다 넘어진다.
        server = self.config["server"].rstrip("/")
        return self.send(str(server + "/api" + path), str(self.config["token"]), text)

    def fetch(self, path, body=None):
        used = (self.config["server"], self.config["token"])
        if not all(used):
            raise Problem(u"Set the server address and token first (Settings).")
        text = None if body is None else json.dumps(body)
        status, answer = self.ask(path, text)
        if status == 401 and self.renewed(used):
            status, answer = self.ask(path, text)
        note(u"%s %s -> %s" % (u"GET" if body is None else u"POST", path, status))
        if status == 200:
            return answer
        if status == 401:
            raise Problem(
                u"The token is not valid. Issue a new one on the CAE plug-in token page of the MatNexus web."
            )
        try:
            why = json.loads(answer)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            why = u"HTTP %s" % status
        note(why)
        raise Problem(
            shown(why, u"The server refused the request (HTTP %s). Settings > Open log." % status)
        )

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

    def deck(self, found, units):
        """웹의 「받기」 와 같은 주소다."""
        return self.fetch(
            "/fitting/cards/%s/export?format=%s&units=%s"
            % (found["card_id"], found["key"], quote(units.encode("utf-8"), safe=""))
        )


def choices(row, purpose):
    """이 재료가 Abaqus 로 낼 수 있는 카드. 목적에 맞는 것(full)이 앞이고 한 형식은 한 번만."""
    found = []
    for one in row["purposes"]:
        if purpose and one["key"] != purpose:
            continue
        for state in one["solvers"]:
            if state["key"] == SOLVER:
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
    # 서버의 글을 못 보일 때 대신 적을 말. key 는 `card_updates.State`.
    states = {
        "current": u"Up to date.",
        "same": u"A newer card exists: %s. Its solver values are the same.",
        "newer": u"A newer card with different values exists: %s.",
        "stopped": u"This card is no longer in use. Latest card: %s.",
        "unknown": u"Could not be compared with the latest card.",
    }
    if not found:
        return [u"No MatNexus material was added to this model by the plug-in."]
    lines = [u"All %d material(s) are up to date." % len(found)]
    if alerts(found):
        lines = [u"Check %d of %d material(s)." % (alerts(found), len(found))]
    for one in found:
        head = u"[CHECK] " if one["alert"] else u""
        lines += [u"", u"%s%s / %s" % (head, one["material_name"] or u"?", one["card_code"])]
        lines.append(u"  %s: %s" % (place, u", ".join(one["where"])))
        state = states[one["state"]]
        if u"%s" in state:
            state = state % (one["latest_code"] or u"none")
        lines.append(u"  " + shown(one["message"], state))
        if not fits(u"".join(one["changes"])):
            lines.append(u"    See the card in the MatNexus web for the changed values.")
            continue
        lines += [u"    " + change for change in one["changes"]]
    return lines


HINT = u"Compared by card number. Values you edited in the model afterwards are not checked."


# ── 재료 이름 ───────────────────────────────────────────────────────────────────

NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,79}$")


def safe_name(*wanted):
    """처음으로 쓸 만한 것. Abaqus 의 이름은 영문자로 시작하고 빈칸 · 점 · 한글이 없어야 어디서나 통한다."""
    for text in wanted:
        made = re.sub(r"[^A-Za-z0-9-]+", "_", text).strip("_-")
        if made and not made[0].isalpha():
            made = "M_" + made
        if re.search(r"[A-Za-z0-9]{2}", made):
            return made[:60].rstrip("_-")
    return u"MatNexus"


# ── 받은 파일 ───────────────────────────────────────────────────────────────────


def blocks(text):
    """`[(키워드, {이름: 값}, [[숫자, ...], ...]), ...]`. 주석은 건너뛴다."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("**"):
            continue
        cells = [cell.strip() for cell in line.split(",")]
        if line.startswith("*"):
            given = {}
            for cell in cells[1:]:
                key, _, value = cell.partition("=")
                given[key.strip().upper()] = value.strip()
            out.append((cells[0][1:].upper(), given, []))
        elif not out:
            raise Problem(u"Cannot read the head of the received file. Nothing was added.")
        else:
            out[-1][2].append([float(cell) for cell in cells if cell])
    return out


def about(row, found, units):
    """재료의 설명(Description)에 남기는 한 줄. `origin` 이 거꾸로 읽는다. ASCII."""
    made = u"MatNexus %s, card %s, format %s, units %s" % (
        row["material_code"],
        found["card_code"],
        found["key"],
        units,
    )
    return made.encode("ascii", "replace").decode("ascii")


def origin(description):
    """설명에서 `(카드 번호, 형식)`. 플러그인이 넣은 재료가 아니면 None."""
    found = re.search(r"MatNexus .*card (C-\d+), format (\w+)", plain(description or ""))
    return found.groups() if found else None


def snippet(text, name, about):
    """재료 이름을 바꾸고 주석을 뺀 입력 파일. 나머지 키워드 줄과 숫자 줄은 글자 그대로다.

    주석은 한글이라 옛 Abaqus 의 가져오기가 못 읽을 수 있다. 재료 앞의 주석은 재료의 설명
    (Description)이 되므로, 어디서 온 카드인지 한 줄(`about`)만 ASCII 로 적는다.
    """
    lines = [
        line.rstrip()
        for line in text.splitlines()
        if line.strip() and not line.startswith("**")
    ]
    heads = [line for line in lines if line.upper().startswith("*MATERIAL")]
    if len(heads) != 1 or lines[0] != heads[0]:
        raise Problem(u"The received file does not hold exactly one material. Nothing was added.")
    unknown = [key for key, _, _ in blocks(text) if key != "MATERIAL" and key not in KEPT]
    if unknown:
        raise Problem(
            u"The plug-in cannot verify these keywords: *%s. Download the file from the web."
            % u", *".join(unknown)
        )
    made = [u"** " + about, u"*MATERIAL, NAME=" + name] + lines[1:]
    try:
        "\n".join(made).encode("ascii")
    except UnicodeError:
        raise Problem(u"The material data holds non-ASCII text. Nothing was added.")
    return "\n".join(made) + "\n"


#: 온도 없는 한 줄의 칸 수. 더 있으면 온도가 든 표다.
PLAIN_COLUMNS = {
    "DENSITY": 1,
    "ELASTIC": 2,
    "PLASTIC": 2,
    "EXPANSION": 1,
    "SPECIFIC HEAT": 1,
    "CONDUCTIVITY": 1,
}


def uses_kelvin(text):
    """온도가 적힌 카드인가. 우리 파일의 온도는 절대온도라 섭씨로 푸는 모델에서는 273 이 어긋난다."""
    for key, given, rows in blocks(text):
        if key == "TRS" or "ZERO" in given:
            return True
        if [row for row in rows if len(row) > PLAIN_COLUMNS.get(key, 99)]:
            return True
    return False


# ── 들어간 재료가 받은 파일과 같은가 ────────────────────────────────────────────

#: 키워드 -> 재료 객체에서 찾을 자리와, 숫자가 아니어서 따로 볼 것 `(속성, 파일의 이름)`.
KEPT = {
    "DENSITY": ("density", ()),
    "ELASTIC": ("elastic", (("type", "TYPE"), ("moduli", "MODULI"))),
    "PLASTIC": ("plastic", (("hardening", "HARDENING"),)),
    "RATE DEPENDENT": ("plastic.rateDependent", (("type", "TYPE"),)),
    "POTENTIAL": ("plastic.potential", ()),
    "EXPANSION": ("expansion", ()),
    "SPECIFIC HEAT": ("specificHeat", ()),
    "CONDUCTIVITY": ("conductivity", ()),
    "HYPERELASTIC": ("hyperelastic", ()),
    "VISCOELASTIC": ("viscoelastic", (("domain", None), ("time", "TIME"))),
    "TRS": ("viscoelastic.trs", (("definition", "DEFINITION"),)),
}


def numbers(rows):
    """0 이 아닌 숫자를 크기 순으로. Abaqus 가 빈칸을 0 으로 채우고 열의 차례를 바꿔도 같다."""
    return sorted(float(cell) for row in rows for cell in row if cell)


def same(left, right):
    return len(left) == len(right) and all(
        abs(a - b) <= 1e-6 * max(abs(a), abs(b)) for a, b in zip(left, right)
    )


def symbol(text):
    return re.sub("[^A-Z]+", "_", str(text).upper())


def differences(text, material):
    """받은 파일에 있는데 재료 객체에 없거나 다른 것. 같으면 빈 목록.

    Abaqus 의 가져오기는 모르는 키워드를 경고만 하고 버린다. 여기서 안 보면 빠진 채로 등록된다.
    """
    wanted, words = {}, {}
    for key, given, rows in blocks(text):
        if key == "MATERIAL":
            continue
        rows = list(rows)
        if "RATE" in given:
            rate = float(given["RATE"])
            rows = [row + [rate] for row in rows]
        wanted.setdefault(key, []).extend(rows)
        words.setdefault(key, given)
    out = []
    for key in sorted(wanted):
        where, marks = KEPT[key]
        found = material
        for step in where.split("."):
            found = getattr(found, step, None)
        if found is None:
            out.append(u"*%s is missing" % key)
            continue
        got = numbers(found.table)
        if key == "EXPANSION" and "ZERO" in words[key]:
            got = sorted(got + [float(found.zero)])
            wanted[key].append([float(words[key]["ZERO"])])
        if not same(numbers(wanted[key]), got):
            out.append(u"*%s has different numbers" % key)
        for name, param in marks:
            want = "TIME" if param is None else words[key].get(param)
            if want and symbol(getattr(found, name, "")) != symbol(want):
                out.append(u"*%s: %s is not %s" % (key, name, want))
        if key == "HYPERELASTIC":
            kind = [symbol(name) for name in words[key] if name != "N"]
            if symbol(found.type) not in kind:
                out.append(u"*HYPERELASTIC: the form is not %s" % kind[0])
    return out
