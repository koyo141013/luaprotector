# -*- coding: utf-8 -*-
"""
LuaProtector - 웹 서버 (랜딩페이지 + 계정 + 대시보드 + 인증서버)
================================================================
- /           : 랜딩페이지 (공개)
- /signup,/login,/logout : 이메일+비밀번호 계정
- /dashboard  : 로그인한 유저의 난독화/스크립트/키 대시보드
- /verify     : 로더 인증 (공개) — 키로 소유자를 찾아 그 유저의 스크립트 전달

실행:
    py -m pip install flask waitress
    py webserver.py
그 다음 브라우저에서:  http://127.0.0.1:5000
"""

import os
import time
import json
import secrets
import hashlib

from flask import (Flask, request, jsonify, render_template,
                   session, redirect, url_for)
from werkzeug.security import generate_password_hash, check_password_hash

import obfuscator
import vm_obfuscator
import antitamper
from keysystem import keygen
from keysystem import loader as loader_mod

BASE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.join(BASE, "keysystem", "scripts")
USERS_DB = os.path.join(BASE, "keysystem", "users.json")
os.makedirs(SCRIPTS_DIR, exist_ok=True)

HOST = os.environ.get("LUAPROTECTOR_HOST", "127.0.0.1")
PORT = int(os.environ.get("LUAPROTECTOR_PORT", "5000"))

# 세션 시크릿 (재시작해도 로그인 유지)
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


# ======================================================= 계정 저장
def load_users():
    if os.path.exists(USERS_DB):
        with open(USERS_DB, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_users(d):
    with open(USERS_DB, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def cur_user():
    return session.get("user")


def owner_id(email):
    return hashlib.md5((email or "").lower().encode()).hexdigest()[:16]


def my_scripts_dir():
    d = os.path.join(SCRIPTS_DIR, owner_id(cur_user()))
    os.makedirs(d, exist_ok=True)
    return d


# ======================================================= 로그인 게이트
PUBLIC = {"landing", "login", "signup", "logout", "static", "verify"}


@app.before_request
def _gate():
    if request.endpoint in PUBLIC:
        return
    if not cur_user():
        if request.path.startswith("/api/"):
            return jsonify(ok=False, error="로그인이 필요합니다"), 401
        return redirect(url_for("login"))


# ======================================================= 페이지
@app.route("/")
def landing():
    return render_template("landing.html", user=cur_user())


@app.route("/dashboard")
def dashboard():
    return render_template("index.html", user=cur_user())


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        pw = request.form.get("pw") or ""
        if not email or "@" not in email:
            return render_template("signup.html", error="올바른 이메일을 입력하세요")
        if len(pw) < 8:
            return render_template("signup.html", error="비밀번호는 8자 이상이어야 해요")
        users = load_users()
        if email in users:
            return render_template("signup.html", error="이미 가입된 이메일이에요")
        users[email] = {"pw": generate_password_hash(pw),
                        "created": time.time(), "plan": "free"}
        save_users(users)
        session["user"] = email
        return redirect(url_for("dashboard"))
    if cur_user():
        return redirect(url_for("dashboard"))
    return render_template("signup.html", error=None)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        pw = request.form.get("pw") or ""
        users = load_users()
        u = users.get(email)
        if u and check_password_hash(u["pw"], pw):
            session["user"] = email
            return redirect(url_for("dashboard"))
        return render_template("login.html", error="이메일 또는 비밀번호가 틀렸어요")
    if cur_user():
        return redirect(url_for("dashboard"))
    return render_template("login.html", error=None)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("landing"))


@app.route("/api/me")
def api_me():
    users = load_users()
    u = users.get(cur_user(), {})
    return jsonify(ok=True, email=cur_user(), plan=u.get("plan", "free"))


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


# ======================================================= 스크립트 API (계정별)
@app.route("/api/scripts", methods=["GET"])
def api_scripts_list():
    d = my_scripts_dir()
    names = [f[:-4] for f in os.listdir(d) if f.endswith(".lua")]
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
    with open(os.path.join(my_scripts_dir(), sid + ".lua"), "w", encoding="utf-8") as f:
        f.write(code)
    return jsonify(ok=True, id=sid)


@app.route("/api/scripts/obfuscate", methods=["POST"])
def api_scripts_obfuscate():
    """원본 코드를 받아 자동으로 난독화(VM+이중 암호화)해서 저장."""
    data = request.get_json(force=True)
    sid = "".join(c for c in data.get("id", "") if c.isalnum() or c in "_-")
    code = data.get("code", "")
    if not sid:
        return jsonify(ok=False, error="스크립트 ID가 올바르지 않아 (영문/숫자/_/-)")
    if not code.strip():
        return jsonify(ok=False, error="코드가 비어있어")
    try:
        result = vm_obfuscator.vm_obfuscate(code)
        result = antitamper.wrap(result)
        result = antitamper.wrap(result)
    except vm_obfuscator.VMError as e:
        return jsonify(ok=False, error="VM 모드가 지원하지 않는 문법: %s" % e)
    except Exception as e:
        return jsonify(ok=False, error=str(e))
    with open(os.path.join(my_scripts_dir(), sid + ".lua"), "w", encoding="utf-8") as f:
        f.write(result)
    return jsonify(ok=True, id=sid, size=len(result.encode("utf-8")))


@app.route("/api/scripts/<sid>", methods=["DELETE"])
def api_scripts_del(sid):
    path = os.path.join(my_scripts_dir(), os.path.basename(sid) + ".lua")
    if os.path.exists(path):
        os.remove(path)
        return jsonify(ok=True)
    return jsonify(ok=False, error="그런 스크립트 없음")


# ======================================================= 키 API (계정별)
def _key_view(key, info):
    now = time.time()
    exp = info["expires"]
    if exp and now > exp:
        status = "expired"
    elif info["hwid"]:
        status = "used"
    else:
        status = "active"
    short = int(hashlib.md5(key.encode()).hexdigest(), 16) % 9000000 + 1000000
    return {
        "key": key, "id": "#%d" % short, "status": status,
        "created": info.get("created", 0), "expires": exp or 0,
        "hwid": info["hwid"] or "", "uses": info.get("uses", 0),
        "last": info.get("last", 0), "note": info.get("note", ""),
        "script": info.get("script") or "",
    }


@app.route("/api/keys", methods=["GET"])
def api_keys_list():
    me = cur_user()
    data = keygen.load()
    return jsonify(ok=True, keys=[_key_view(k, v) for k, v in data.items()
                                  if v.get("owner") == me])


@app.route("/api/keys", methods=["POST"])
def api_keys_add():
    data = request.get_json(force=True)
    try:
        days = int(data.get("days", 30))
    except (TypeError, ValueError):
        days = 30
    note = data.get("note", "")
    script = data.get("script") or None
    key = keygen.gen_key(days, note, script, owner=cur_user())
    return jsonify(ok=True, key=key)


@app.route("/api/keys/<key>", methods=["DELETE"])
def api_keys_del(key):
    data = keygen.load()
    if key in data and data[key].get("owner") == cur_user():
        del data[key]
        keygen.save(data)
        return jsonify(ok=True)
    return jsonify(ok=False, error="권한이 없거나 없는 키")


@app.route("/api/keys/<key>/reset", methods=["POST"])
def api_keys_reset(key):
    data = keygen.load()
    if key in data and data[key].get("owner") == cur_user():
        data[key]["hwid"] = None
        keygen.save(data)
        return jsonify(ok=True)
    return jsonify(ok=False, error="권한이 없거나 없는 키")


# ======================================================= 로더 생성 API
@app.route("/api/loader", methods=["POST"])
def api_loader():
    data = request.get_json(force=True)
    server = data.get("server", "").strip() or request.host_url.rstrip("/")
    sid = data.get("id", "").strip() or "my_script"
    return jsonify(ok=True, code=loader_mod.build_loader(server, sid))


# ======================================================= 인증 (로더용, 공개)
@app.route("/verify")
def verify():
    key = request.args.get("key", "")
    hwid = request.args.get("hwid", "")
    sid = request.args.get("id", "")

    # 로더가 loadstring 으로 바로 실행하므로, 에러도 '실행 가능한 Lua'로 반환
    # warn 이 없는 환경(일반 Lua)에서도 안전하게 (warn or print)
    def err(msg):
        return '(warn or print)("[LuaProtector] %s")' % msg

    data = keygen.load()
    info = data.get(key)
    if not info:
        return err("잘못된 키입니다")
    if info["expires"] and time.time() > info["expires"]:
        return err("만료된 키입니다")
    if info.get("script") and info["script"] != sid:
        return err("이 키로는 다른 스크립트를 쓸 수 없습니다")
    if not info["hwid"]:
        info["hwid"] = hwid
    elif info["hwid"] != hwid:
        return err("다른 기기에 등록된 키입니다")

    # 키 소유자의 스크립트 폴더에서 찾기
    sdir = os.path.join(SCRIPTS_DIR, owner_id(info.get("owner"))) if info.get("owner") else SCRIPTS_DIR
    path = os.path.join(sdir, os.path.basename(sid) + ".lua")
    if not os.path.exists(path):
        return err("스크립트를 찾을 수 없습니다")

    info["uses"] = info.get("uses", 0) + 1
    info["last"] = time.time()
    keygen.save(data)
    with open(path, encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    print(" * LuaProtector 웹 서버")
    print(" * 접속:  http://127.0.0.1:%d" % PORT)
    try:
        from waitress import serve
        serve(app, host=HOST, port=PORT)
    except ImportError:
        app.run(host=HOST, port=PORT, debug=False)
