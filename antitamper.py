# -*- coding: utf-8 -*-
"""
LuaProtector - 안티 탬퍼 + 페이로드 암호화
--------------------------------
난독화된 코드를 "암호화된 바이트 문자열"로 숨긴다.
- 파일을 열어도 실제 코드가 안 보임 (암호화된 \\ddd 바이트만 보임)
- 런타임에 복호화 → 체크섬 검증 → loadstring 으로 실행
- 한 글자라도 변조하면 체크섬이 안 맞아 실행 차단
"""

import random

MOD = 2147483647  # 2^31 - 1


def _checksum(enc):
    """암호화된 바이트 배열의 위치 가중 체크섬."""
    t = 0
    for i, e in enumerate(enc, start=1):
        t = (t + e * i) % MOD
    return t


def wrap(code):
    """난독화된 code 를 암호화 + 무결성 래퍼로 감싼다."""
    key = random.randint(1, 255)
    data = code.encode("utf-8")
    # 위치 의존 암호화: enc = (byte + key + 위치) % 256
    enc = [(b + key + (i + 1)) % 256 for i, b in enumerate(data)]
    chk = _checksum(enc)
    lit = "".join("\\%03d" % e for e in enc)

    return (
        'local E="{lit}"\n'
        'local C={chk}\n'
        'local K={key}\n'
        'local function _ck(s) local t=0 for i=1,#s do t=(t+s:byte(i)*i)%{mod} end return t end\n'
        'if _ck(E)~=C then return error("[LuaProtector] tamper detected") end\n'
        'local b={{}}\n'
        'for i=1,#E do b[i]=string.char((E:byte(i)-K-i)%256) end\n'
        'local _l=loadstring or load\n'
        'local f=_l(table.concat(b))\n'
        'if f then return f() end\n'
    ).format(lit=lit, chk=chk, key=key, mod=MOD)


if __name__ == "__main__":
    import obfuscator
    print(wrap(obfuscator.obfuscate('local x="secret" print(x)')))
