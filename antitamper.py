# -*- coding: utf-8 -*-
"""
LuaProtector - 안티 탬퍼 + 페이로드 암호화
--------------------------------
난독화된 코드를 "암호화된 바이트 문자열"로 숨긴다.
- 파일을 열어도 실제 코드가 안 보임 (암호화된 \\ddd 바이트만 보임)
- 복호화 로더의 변수명도 전부 랜덤 (패턴 인식 방어)
- 런타임에 복호화 -> 체크섬 검증 -> loadstring 으로 실행
- 한 글자라도 변조하면 체크섬이 안 맞아 실행 차단
"""

import random
import string

MOD = 2147483647  # 2^31 - 1


def _rn(used):
    while True:
        nm = "".join(random.choice(string.ascii_lowercase) for _ in range(random.randint(5, 7)))
        if nm not in used:
            used.add(nm)
            return nm


def _checksum(enc):
    t = 0
    for i, e in enumerate(enc, start=1):
        t = (t + e * i) % MOD
    return t


def wrap(code):
    """난독화된 code 를 암호화 + 무결성 래퍼로 감싼다."""
    key = random.randint(1, 255)
    data = code.encode("utf-8")
    enc = [(b + key + (i + 1)) % 256 for i, b in enumerate(data)]
    chk = _checksum(enc)
    lit = "".join("\\%03d" % e for e in enc)

    u = set()
    E, C, K, ck, b, f, l, s, t, i = (_rn(u), _rn(u), _rn(u), _rn(u), _rn(u),
                                     _rn(u), _rn(u), _rn(u), _rn(u), _rn(u))

    return (
        'local {E}="{lit}"\n'
        'local {C}={chk}\n'
        'local {K}={key}\n'
        'local function {ck}({s}) local {t}=0 for {i}=1,#{s} do {t}=({t}+{s}:byte({i})*{i})%{mod} end return {t} end\n'
        'if {ck}({E})~={C} then return error() end\n'
        'local {b}={{}}\n'
        'for {i}=1,#{E} do {b}[{i}]=string.char(({E}:byte({i})-{K}-{i})%256) end\n'
        'local {l}=loadstring or load\n'
        'local {f}={l}(table.concat({b}))\n'
        'if {f} then return {f}() end\n'
    ).format(E=E, C=C, K=K, ck=ck, b=b, f=f, l=l, s=s, t=t, i=i,
             lit=lit, chk=chk, key=key, mod=MOD)


if __name__ == "__main__":
    import obfuscator
    print(wrap(obfuscator.obfuscate('local x="secret" print(x)')))
