# -*- coding: utf-8 -*-
"""
LuaProtector - 키 인증 서버 (Flask)
--------------------------------
로더가 /verify 로 키+HWID+스크립트ID 를 보내면:
  - 키가 유효하고
  - 만료되지 않았고
  - 등록된 기기이면
  -> scripts/<id>.lua 내용을 그대로 돌려준다 (인증 실패 시 "ERROR:..")

실행:
  pip install flask
  python server.py
그러면 http://127.0.0.1:5000 에서 동작.

배포할 보호 스크립트는 scripts/ 폴더에 <스크립트ID>.lua 로 넣어두면 됨.
(GUI 난독화 탭에서 만든 결과를 scripts/my_script.lua 로 저장)
"""

import os
import time

from flask import Flask, request

from keygen import load, save  # 같은 폴더의 keygen.py 재사용

app = Flask(__name__)
SCRIPTS_DIR = os.path.join(os.path.dirname(__file__), "scripts")
os.makedirs(SCRIPTS_DIR, exist_ok=True)


@app.route("/")
def home():
    return "LuaProtector server is running."


@app.route("/verify")
def verify():
    key = request.args.get("key", "")
    hwid = request.args.get("hwid", "")
    sid = request.args.get("id", "")

    data = load()
    info = data.get(key)

    if not info:
        return "ERROR:잘못된 키입니다"

    if info["expires"] and time.time() > info["expires"]:
        return "ERROR:만료된 키입니다"

    # 첫 사용이면 기기 등록, 이후엔 같은 기기만 허용
    if not info["hwid"]:
        info["hwid"] = hwid
        save(data)
    elif info["hwid"] != hwid:
        return "ERROR:다른 기기에 등록된 키입니다"

    path = os.path.join(SCRIPTS_DIR, os.path.basename(sid) + ".lua")
    if not os.path.exists(path):
        return "ERROR:스크립트를 찾을 수 없습니다"

    with open(path, encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    # host="0.0.0.0" 으로 하면 외부에서도 접속 가능 (포트포워딩/배포 시)
    app.run(host="127.0.0.1", port=5000)
