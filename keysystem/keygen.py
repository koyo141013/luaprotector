# -*- coding: utf-8 -*-
"""
LuaProtector - 키 생성 / 관리기
--------------------------------
keys.json 에 키를 저장/관리한다.

사용 예 (터미널):
  python keygen.py add --days 30 --note "친구A"   # 30일짜리 키 발급
  python keygen.py add --days 0                    # 무제한 키
  python keygen.py list                            # 전체 키 목록
  python keygen.py del  LP-XXXX                     # 키 삭제
  python keygen.py reset LP-XXXX                    # 기기(HWID) 초기화
"""

import os
import json
import time
import secrets
import argparse

DB = os.path.join(os.path.dirname(__file__), "keys.json")


def load():
    if os.path.exists(DB):
        with open(DB, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save(data):
    with open(DB, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def gen_key(days=30, note="", script=None, owner=None):
    key = "LP-" + secrets.token_hex(8).upper()
    data = load()
    data[key] = {
        "hwid": None,
        "expires": (time.time() + days * 86400) if days > 0 else 0,
        "note": note,
        "created": time.time(),
        "script": script or None,   # None 이면 아무 스크립트나 허용
        "owner": owner,             # 이 키의 소유 계정(이메일)
        "uses": 0,                  # 인증 성공 횟수
        "last": 0,                  # 마지막 사용 시각
    }
    save(data)
    return key


def _fmt_exp(ts):
    if not ts:
        return "무제한"
    left = ts - time.time()
    if left <= 0:
        return "만료됨"
    return "%.1f일 남음" % (left / 86400)


def main():
    p = argparse.ArgumentParser(description="LuaProtector 키 관리기")
    sub = p.add_subparsers(dest="cmd")

    a = sub.add_parser("add", help="새 키 발급")
    a.add_argument("--days", type=int, default=30, help="유효기간(일), 0이면 무제한")
    a.add_argument("--note", default="", help="메모")
    a.add_argument("--script", default=None, help="이 키로만 쓸 수 있는 스크립트 ID (생략시 전체 허용)")

    sub.add_parser("list", help="키 목록")

    d = sub.add_parser("del", help="키 삭제")
    d.add_argument("key")

    r = sub.add_parser("reset", help="기기(HWID) 초기화")
    r.add_argument("key")

    args = p.parse_args()

    if args.cmd == "add":
        key = gen_key(args.days, args.note, args.script)
        print("발급된 키:", key)
        print("유효기간 :", "무제한" if args.days == 0 else "%d일" % args.days)
        if args.script:
            print("전용 스크립트:", args.script)

    elif args.cmd == "list":
        data = load()
        if not data:
            print("(발급된 키 없음)")
            return
        for k, v in data.items():
            hw = v["hwid"] or "미등록"
            sc = v.get("script") or "전체"
            print("%-22s | %-10s | HWID:%s | 스크립트:%s | 사용:%d | %s" %
                  (k, _fmt_exp(v["expires"]), hw, sc, v.get("uses", 0), v.get("note", "")))

    elif args.cmd == "del":
        data = load()
        if data.pop(args.key, None) is not None:
            save(data)
            print("삭제 완료:", args.key)
        else:
            print("그런 키 없음:", args.key)

    elif args.cmd == "reset":
        data = load()
        if args.key in data:
            data[args.key]["hwid"] = None
            save(data)
            print("HWID 초기화 완료:", args.key)
        else:
            print("그런 키 없음:", args.key)

    else:
        p.print_help()


if __name__ == "__main__":
    main()
