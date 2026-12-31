# -*- coding: utf-8 -*-
"""
LuaProtector - 난독화 엔진
--------------------------------
Lua / Luau(Roblox) 스크립트를 읽기 어렵게 바꿔주는 핵심 모듈.

하는 일:
  1) 렉서(Lexer)  : 코드를 토큰 단위로 쪼갬 (문자열/숫자/주석을 정확히 구분)
  2) 문자열 암호화 : "hello" -> (__S({...}))  런타임에 복호화
  3) 숫자 난독화   : 100 -> (31283+-31183) 같은 계산식으로
  4) 주석 제거 + 미니파이(공백 최소화)

* string.char 와 % 연산만 쓰기 때문에 Lua 5.1~5.3, Luau(Roblox) 전부 호환됨.
"""

import re
import random

LUA_KEYWORDS = {
    "and", "break", "do", "else", "elseif", "end", "false", "for", "function",
    "goto", "if", "in", "local", "nil", "not", "or", "repeat", "return",
    "then", "true", "until", "while",
}


class Token:
    __slots__ = ("kind", "value")

    def __init__(self, kind, value):
        self.kind = kind      # space/comment/string/longstring/number/name/keyword/op/other
        self.value = value

    def __repr__(self):
        return "Token(%s, %r)" % (self.kind, self.value)


# ---------------------------------------------------------------------------
# 1. 렉서 (Lexer)
# ---------------------------------------------------------------------------

def _match_long_bracket(src, i):
    """src[i] 가 '[' 일 때 [[ ]] / [=[ ]=] 형태의 긴 괄호를 매칭.
    성공하면 (내용, 끝인덱스) 반환, 아니면 None."""
    if i >= len(src) or src[i] != "[":
        return None
    j = i + 1
    eqs = 0
    while j < len(src) and src[j] == "=":
        eqs += 1
        j += 1
    if j >= len(src) or src[j] != "[":
        return None
    j += 1
    close = "]" + "=" * eqs + "]"
    end = src.find(close, j)
    if end == -1:
        return (src[j:], len(src))
    return (src[j:end], end + len(close))


def tokenize(src):
    tokens = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]

        # 공백
        if c in " \t\r\n":
            j = i
            while j < n and src[j] in " \t\r\n":
                j += 1
            tokens.append(Token("space", src[i:j]))
            i = j
            continue

        # 주석
        if src.startswith("--", i):
            lb = _match_long_bracket(src, i + 2)
            if lb is not None:
                _, end = lb
                tokens.append(Token("comment", src[i:end]))
                i = end
                continue
            j = i + 2
            while j < n and src[j] != "\n":
                j += 1
            tokens.append(Token("comment", src[i:j]))
            i = j
            continue

        # 긴 문자열 [[ ]]
        if c == "[":
            lb = _match_long_bracket(src, i)
            if lb is not None:
                _, end = lb
                tokens.append(Token("longstring", src[i:end]))
                i = end
                continue

        # 따옴표 문자열
        if c == '"' or c == "'":
            j = i + 1
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == c:
                    j += 1
                    break
                j += 1
            tokens.append(Token("string", src[i:j]))
            i = j
            continue

        # 숫자
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            j = i
            if src[i:i + 2] in ("0x", "0X"):
                j = i + 2
                while j < n and src[j] in "0123456789abcdefABCDEF.":
                    j += 1
            else:
                seen_dot = False
                while j < n:
                    ch = src[j]
                    if ch.isdigit():
                        j += 1
                    elif ch == "." and not seen_dot:
                        seen_dot = True
                        j += 1
                    elif ch in "eE" and j + 1 < n and (src[j + 1] in "+-0123456789"):
                        j += 2 if src[j + 1] in "+-" else 1
                    else:
                        break
            tokens.append(Token("number", src[i:j]))
            i = j
            continue

        # 이름 / 키워드
        if c.isalpha() or c == "_":
            j = i
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            word = src[i:j]
            tokens.append(Token("keyword" if word in LUA_KEYWORDS else "name", word))
            i = j
            continue

        # 연산자 / 기호
        three = src[i:i + 3]
        two = src[i:i + 2]
        if three == "...":
            tokens.append(Token("op", three)); i += 3; continue
        if two in ("==", "~=", "<=", ">=", "..", "::", "//", "<<", ">>"):
            tokens.append(Token("op", two)); i += 2; continue
        tokens.append(Token("op", c)); i += 1

    return tokens


# ---------------------------------------------------------------------------
# 2. 문자열 값 파싱 (이스케이프 처리)
# ---------------------------------------------------------------------------

_SIMPLE_ESC = {
    "n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b",
    "f": "\f", "v": "\v", "\\": "\\", '"': '"', "'": "'", "\n": "\n",
}


def parse_lua_string(tok):
    """따옴표 문자열 토큰 -> 실제 문자열 값."""
    quote = tok[0]
    body = tok[1:-1] if tok[-1] == quote else tok[1:]
    out, i = [], 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in _SIMPLE_ESC:
                out.append(_SIMPLE_ESC[nxt]); i += 2; continue
            if nxt.isdigit():
                j, num = i + 1, ""
                while j < len(body) and body[j].isdigit() and len(num) < 3:
                    num += body[j]; j += 1
                out.append(chr(int(num) % 256)); i = j; continue
            if nxt == "x":
                hexd = body[i + 2:i + 4]
                try:
                    out.append(chr(int(hexd, 16)))
                except ValueError:
                    out.append(nxt)
                i += 4; continue
            out.append(nxt); i += 2; continue
        out.append(ch); i += 1
    return "".join(out)


def extract_long_inner(s):
    """[[...]] / [=[...]=] 에서 안쪽 내용만."""
    m = re.match(r"^\[(=*)\[", s)
    open_len = 2 + len(m.group(1))
    inner = s[open_len:-open_len]
    if inner.startswith("\n"):
        inner = inner[1:]
    return inner


# ---------------------------------------------------------------------------
# 3. 난독화 패스
# ---------------------------------------------------------------------------

def _encode_bytes(value, key):
    return [(b + key) % 256 for b in value.encode("utf-8")]


def _obfuscate_number(tok):
    if any(ch in tok for ch in ".eExX"):
        return tok  # 실수/16진수는 건너뜀
    try:
        num = int(tok)
    except ValueError:
        return tok
    a = random.randint(-100000, 100000)
    return "(%d+%d)" % (a, num - a)


def _is_wordlike(t):
    return t.kind in ("name", "keyword", "number")


def _rebuild(tokens, minify):
    parts, prev = [], None
    for t in tokens:
        if t.kind == "space":
            if minify:
                continue
            parts.append(t.value)
            prev = t
            continue
        if minify and prev is not None and _is_wordlike(prev) and _is_wordlike(t):
            parts.append(" ")
        parts.append(t.value)
        prev = t
    return "".join(parts)


def _build_header(key, opts):
    h = []
    if opts["enc_strings"]:
        h.append(
            "local function __S(t) local K=%d local r={} "
            "for i=1,#t do r[i]=string.char((t[i]-K)%%256) end "
            "return table.concat(r) end\n" % key
        )
    if opts["junk"]:
        for _ in range(random.randint(2, 4)):
            name = "_" + "".join(random.choice("Il1O0") for _ in range(8))
            h.append("local %s=%d\n" % (name, random.randint(1, 999999)))
    return "".join(h)


DEFAULT_OPTS = {
    "enc_strings": True,    # 문자열 암호화
    "obf_numbers": True,    # 숫자 난독화
    "strip_comments": True, # 주석 제거
    "minify": True,         # 공백 최소화
    "junk": True,           # 쓰레기 코드 삽입
}


def obfuscate(src, opts=None):
    """Lua 소스 문자열 -> 난독화된 Lua 소스 문자열."""
    o = dict(DEFAULT_OPTS)
    if opts:
        o.update(opts)

    key = random.randint(1, 255)
    tokens = tokenize(src)
    out = []

    for t in tokens:
        if t.kind == "comment":
            if o["strip_comments"]:
                continue
            out.append(t)
        elif t.kind == "string" and o["enc_strings"]:
            nums = _encode_bytes(parse_lua_string(t.value), key)
            arr = "{" + ",".join(str(x) for x in nums) + "}"
            out.append(Token("other", "(__S(%s))" % arr))
        elif t.kind == "longstring" and o["enc_strings"]:
            nums = _encode_bytes(extract_long_inner(t.value), key)
            arr = "{" + ",".join(str(x) for x in nums) + "}"
            out.append(Token("other", "(__S(%s))" % arr))
        elif t.kind == "number" and o["obf_numbers"]:
            out.append(Token("number", _obfuscate_number(t.value)))
        else:
            out.append(t)

    body = _rebuild(out, o["minify"])
    return _build_header(key, o) + body


# 간단 자체 테스트
if __name__ == "__main__":
    sample = '''
-- 간단한 예제
local name = "고요환"
local hp = 100
print("Hello, " .. name .. "! HP=" .. hp)
local msg = [[여러줄
문자열]]
print(msg)
'''
    print("===== 원본 =====")
    print(sample)
    print("===== 난독화 =====")
    print(obfuscate(sample))
