# -*- coding: utf-8 -*-
"""
LuaProtector - 웹 서버 (사이트 + 인증서버 올인원)
==================================================
이 컴퓨터에서 호스팅하는 로컬 웹 대시보드.
브라우저로 열어서 난독화 / 키관리 / 로더생성 을 전부 하고,
동시에 Roblox 로더가 /verify 로 인증받는 서버 역할도 한다.

실행:
    py -m pip install flask
    py webserver.py
그 다음 브라우저에서:  http://127.0.0.1:5000
"""

import os
import time
import secrets
import hashlib

from flask import (Flask, request, jsonify, render_template,
                   session, redirect, url_for)

import obfuscator
import vm_obfuscator
import antitamper
from keysystem import keygen
from keysystem import loader as loader_mod

BASE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.join(BASE, "keysystem", "scripts")
os.makedirs(SCRIPTS_DIR, exist_ok=True)

# ---- 설정 (환경변수로 바꿀 수 있음) ----
# 외부 공개하려면:  set LUAPROTECTOR_HOST=0.0.0.0  후 실행
HOST = os.environ.get("LUAPROTECTOR_HOST", "127.0.0.1")
PORT = int(os.environ.get("LUAPROTECTOR_PORT", "5000"))
# 관리자 비밀번호 (꼭 바꾸세요!):  set LUAPROTECTOR_PASSWORD=your_password
ADMIN_PW = os.environ.get("LUAPROTECTOR_PASSWORD", "admin1234")

# 세션 시크릿 (재시작해도 로그인 유지되게 파일에 저장)
_SECRET_FILE = os.path.join(BASE, "keysystem", ".secret")
if os.path.exists(_SECRET_FILE):
    with open(_SECRET_FILE) as f:
        _SECRET = f.read().strip()
else:
    _SECRET = secrets.token_hex(32)
    with open(_SECRET_FILE, "w") as f:
        f.write(_SECRET)

app = Flask(__name__)
app.secret_key = _SECRET


# ======================================================= 로그인 게이트
@app.before_request
def _auth_gate():
    # 로더 인증(/verify), 로그인, 정적파일은 누구나 접근 가능
    if request.endpoint in ("verify", "login", "logout", "static"):
        return
    if not session.get("auth"):
        if request.path.startswith("/api/"):
            return jsonify(ok=False, error="로그인이 필요합니다"), 401
        return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("pw", "") == ADMIN_PW:
            session["auth"] = True
            return redirect(url_for("index"))
        return render_template("login.html", error="비밀번호가 틀렸어요")
    if session.get("auth"):
        return redirect(url_for("index"))
    return render_template("login.html", error=None)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ======================================================= 페이지
@app.route("/")
def index():
    return render_template("index.html")


# ======================================================= 난독화 API
@app.route("/api/obfuscate", methods=["POST"])
def api_obfuscate():
    data = request.get_json(force=True)
    code = data.get("code", "")
    opts = data.get("opts", {})
    if not code.strip():
        return jsonify(ok=False, error="난독화할 코드가 비어있어")
    try:
        if opts.get("vm"):
            # VM 모드: 자체적으로 문자열/숫자/구조 전부 난독화하므로 일반 패스는 생략
            result = vm_obfuscator.vm_obfuscate(code)
        else:
            result = obfuscator.obfuscate(code, opts)
        if opts.get("antitamper"):
            result = antitamper.wrap(result)
        return jsonify(ok=True, result=result,
                       size_in=len(code.encode("utf-8")),
                       size_out=len(result.encode("utf-8")))
    except vm_obfuscator.VMError as e:
        return jsonify(ok=False, error="VM 모드가 지원하지 않는 문법: %s" % e)
    except Exception as e:
        return jsonify(ok=False, error=str(e))


# ======================================================= 스크립트 저장 API
@app.route("/api/scripts", methods=["GET"])
def api_scripts_list():
    names = [f[:-4] for f in os.listdir(SCRIPTS_DIR) if f.endswith(".lua")]
    return jsonify(ok=True, scripts=sorted(names))


@app.route("/api/scripts", methods=["POST"])
def api_scripts_save():
    data = request.get_json(force=True)
    sid = "".join(c for c in data.get("id", "") if c.isalnum() or c in "_-")
    code = data.get("code", "")
    if not sid:
        return jsonify(ok=False, error="스크립트 ID가 올바르지 않아 (영문/숫자/_/-)")
    if not code.strip():
        return jsonify(ok=False, error="저장할 코드가 없어")
    with open(os.path.join(SCRIPTS_DIR, sid + ".lua"), "w", encoding="utf-8") as f:
        f.write(code)
    return jsonify(ok=True, id=sid)


@app.route("/api/scripts/obfuscate", methods=["POST"])
def api_scripts_obfuscate():
    """원본 코드를 받아 자동으로 난독화(VM+암호화)해서 저장."""
    data = request.get_json(force=True)
    sid = "".join(c for c in data.get("id", "") if c.isalnum() or c in "_-")
    code = data.get("code", "")
    if not sid:
        return jsonify(ok=False, error="스크립트 ID가 올바르지 않아 (영문/숫자/_/-)")
    if not code.strip():
        return jsonify(ok=False, error="코드가 비어있어")
    try:
        result = vm_obfuscator.vm_obfuscate(code)   # VM 난독화
        result = antitamper.wrap(result)            # 1차 암호화 + 안티탬퍼
        result = antitamper.wrap(result)            # 2차 암호화 (이중 레이어)
    except vm_obfuscator.VMError as e:
        return jsonify(ok=False, error="VM 모드가 지원하지 않는 문법: %s" % e)
    except Exception as e:
        return jsonify(ok=False, error=str(e))
    with open(os.path.join(SCRIPTS_DIR, sid + ".lua"), "w", encoding="utf-8") as f:
        f.write(result)
    return jsonify(ok=True, id=sid, size=len(result.encode("utf-8")))


@app.route("/api/scripts/<sid>", methods=["DELETE"])
def api_scripts_del(sid):
    path = os.path.join(SCRIPTS_DIR, os.path.basename(sid) + ".lua")
    if os.path.exists(path):
        os.remove(path)
        return jsonify(ok=True)
    return jsonify(ok=False, error="그런 스크립트 없음")


# ======================================================= 키 관리 API
def _key_view(key, info):
    now = time.time()
    exp = info["expires"]
    if exp and now > exp:
        status = "expired"
    elif info["hwid"]:
        status = "used"
    else:
        status = "active"
    # 키로부터 고정된 짧은 표시용 ID 생성
    short = int(hashlib.md5(key.encode()).hexdigest(), 16) % 9000000 + 1000000
    return {
        "key": key,
        "id": "#%d" % short,
        "status": status,
        "created": info.get("created", 0),
        "expires": exp or 0,
        "hwid": info["hwid"] or "",
        "uses": info.get("uses", 0),
        "last": info.get("last", 0),
        "note": info.get("note", ""),
        "script": info.get("script") or "",
    }


@app.route("/api/keys", methods=["GET"])
def api_keys_list():
    data = keygen.load()
    return jsonify(ok=True, keys=[_key_view(k, v) for k, v in data.items()])


@app.route("/api/keys", methods=["POST"])
def api_keys_add():
    data = request.get_json(force=True)
    try:
        days = int(data.get("days", 30))
    except (TypeError, ValueError):
        days = 30
    note = data.get("note", "")
    script = data.get("script") or None
    key = keygen.gen_key(days, note, script)
    return jsonify(ok=True, key=key)


@app.route("/api/keys/<key>", methods=["DELETE"])
def api_keys_del(key):
    data = keygen.load()
    if data.pop(key, None) is not None:
        keygen.save(data)
        return jsonify(ok=True)
    return jsonify(ok=False, error="그런 키 없음")


@app.route("/api/keys/<key>/reset", methods=["POST"])
def api_keys_reset(key):
    data = keygen.load()
    if key in data:
        data[key]["hwid"] = None
        keygen.save(data)
        return jsonify(ok=True)
    return jsonify(ok=False, error="그런 키 없음")


# ======================================================= 로더 생성 API
@app.route("/api/loader", methods=["POST"])
def api_loader():
    data = request.get_json(force=True)
    server = data.get("server", "").strip() or request.host_url.rstrip("/")
    sid = data.get("id", "").strip() or "my_script"
    return jsonify(ok=True, code=loader_mod.build_loader(server, sid))


# ======================================================= 인증 (로더용)
@app.route("/verify")
def verify():
    key = request.args.get("key", "")
    hwid = request.args.get("hwid", "")
    sid = request.args.get("id", "")

    data = keygen.load()
    info = data.get(key)
    if not info:
        return "ERROR:잘못된 키입니다"
    if info["expires"] and time.time() > info["expires"]:
        return "ERROR:만료된 키입니다"
    if info.get("script") and info["script"] != sid:
        return "ERROR:이 키로는 다른 스크립트를 쓸 수 없습니다"
    if not info["hwid"]:
        info["hwid"] = hwid
    elif info["hwid"] != hwid:
        return "ERROR:다른 기기에 등록된 키입니다"

    path = os.path.join(SCRIPTS_DIR, os.path.basename(sid) + ".lua")
    if not os.path.exists(path):
        return "ERROR:스크립트를 찾을 수 없습니다"

    info["uses"] = info.get("uses", 0) + 1
    info["last"] = time.time()
    keygen.save(data)
    with open(path, encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    print(" * LuaProtector 웹 대시보드")
    print(" * 관리자 비밀번호:", ADMIN_PW,
          "  (환경변수 LUAPROTECTOR_PASSWORD 로 변경하세요!)")
    if HOST == "0.0.0.0":
        print(" * 외부 공개 모드 — 포트포워딩(%d) 후 공인IP로 접속 가능" % PORT)
    print(" * 접속:  http://127.0.0.1:%d" % PORT)
    try:
        # 운영용 서버(waitress)가 있으면 사용, 없으면 개발 서버
        from waitress import serve
        print(" * (waitress 운영 서버로 실행)")
        serve(app, host=HOST, port=PORT)
    except ImportError:
        app.run(host=HOST, port=PORT, debug=False)
