# -*- coding: utf-8 -*-
"""
LuaProtector - 안티 탬퍼(무결성 검사)
--------------------------------
난독화된 코드를 긴 문자열 안에 넣고, 바이트 체크섬을 심어둔다.
누군가 코드를 한 글자라도 수정하면 체크섬이 안 맞아서 실행이 막힌다.

원리:
  - 보호할 코드를 payload 문자열로 감쌈
  - 위치 가중 체크섬 계산 (파이썬/루아 동일 공식)
  - 런타임에 다시 계산해서 비교 -> 다르면 error()
"""

MOD = 2147483647  # 2^31 - 1


def _checksum(code):
    t = 0
    for i, b in enumerate(code.encode("utf-8"), start=1):
        t = (t + b * i) % MOD
    return t


def _bracket_level(code):
    """payload 안에 안 나타나는 긴 괄호 레벨을 찾는다."""
    k = 0
    while True:
        if ("]" + "=" * k + "]") not in code and ("[" + "=" * k + "[") not in code:
            return k
        k += 1


def wrap(code):
    """난독화된 code 를 안티 탬퍼 래퍼로 감싼다."""
    # payload 가 개행으로 시작하면 Lua 가 첫 개행을 지워버리므로 공백 하나 앞에 둔다
    if code[:1] in ("\n", "\r"):
        code = " " + code
    eq = "=" * _bracket_level(code)
    chk = _checksum(code)
    return (
        "local P=[{eq}[{code}]{eq}]\n"
        "local C={chk}\n"
        "local function _ck(s) local t=0 for i=1,#s do "
        "t=(t+s:byte(i)*i)%{mod} end return t end\n"
        "if _ck(P)~=C then return error('[LuaProtector] tamper detected') end\n"
        "local _l=loadstring or load\n"
        "local f=_l(P)\n"
        "if f then return f() end\n"
    ).format(eq=eq, code=code, chk=chk, mod=MOD)


if __name__ == "__main__":
    import obfuscator
    sample = 'local x = "secret"\nprint(x)\n'
    protected = wrap(obfuscator.obfuscate(sample))
    print(protected)
