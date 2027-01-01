# -*- coding: utf-8 -*-
"""
LuaProtector - VM 난독화 (가상머신 기반)
==========================================
Lua 코드를 "커스텀 바이트코드"로 컴파일하고, 그 바이트코드를 실행하는
작은 가상머신(VM)을 Lua 로 함께 내보낸다.
-> 원본 코드의 구조(변수/흐름)가 사라지고, 숫자 배열 + VM 만 남는다.

구성:
  1) 렉서   : obfuscator.tokenize 재사용
  2) 파서   : 토큰 -> AST
  3) 컴파일러: AST -> 바이트코드(스택 기반)
  4) 에미터 : 바이트코드 + VM 런타임을 Lua 코드로 출력

지원 문법(핵심):
  local/대입, 숫자/문자열/불/nil, 사칙+..+비교+and/or/not,
  if/elseif/else, while, repeat-until, 숫자 for, 제너릭 for(pairs/ipairs),
  테이블 생성/인덱싱(.[]), 함수호출 f() t.f() t:m(),
  함수 정의/클로저/재귀, return, break

미지원(이런 게 있으면 VMError -> 일반 난독화 쓰면 됨):
  ... (가변인자), goto/라벨, 다중 반환값의 완전한 전개
"""

import obfuscator

# --------------------------------------------------------------- 옵코드
(PUSHK, PUSHNIL, PUSHTRUE, PUSHFALSE, POP, DUP, GETLOCAL, SETLOCAL, NEWCELL,
 GETUPVAL, SETUPVAL, GETGLOBAL, SETGLOBAL, GETINDEX, SETINDEX, NEWTABLE,
 ADD, SUB, MUL, DIV, MOD, POW, CONCAT, EQ, NE, LT, LE, GT, GE,
 NEG, NOT, LEN, JMP, JMPIF, JMPIFNOT, JMPIFNIL, CALL, METHCALL, CLOSURE,
 RETURN, FORPREP, FORLOOP, IDIV) = range(1, 44)

BINOP = {
    "+": ADD, "-": SUB, "*": MUL, "/": DIV, "%": MOD, "^": POW, "..": CONCAT,
    "==": EQ, "~=": NE, "<": LT, "<=": LE, ">": GT, ">=": GE, "//": IDIV,
}

# 연산자 우선순위 (left, right)
BINPRI = {
    "or": (1, 1), "and": (2, 2),
    "<": (3, 3), ">": (3, 3), "<=": (3, 3), ">=": (3, 3), "~=": (3, 3), "==": (3, 3),
    "..": (5, 4),            # 오른쪽 결합
    "+": (6, 6), "-": (6, 6),
    "*": (7, 7), "/": (7, 7), "//": (7, 7), "%": (7, 7),
    "^": (10, 9),            # 오른쪽 결합
}
UNARY_PRI = 8
BLOCK_END = {"end", "else", "elseif", "until"}


class VMError(Exception):
    pass


# =====================================================================
# 파서
# =====================================================================

class Parser:
    def __init__(self, tokens):
        self.toks = [t for t in tokens if t.kind not in ("space", "comment")]
        self.i = 0

    def peek(self, k=0):
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else obfuscator.Token("eof", "")

    def next(self):
        t = self.peek()
        self.i += 1
        return t

    def check(self, val):
        return self.peek().value == val and self.peek().kind != "eof"

    def accept(self, val):
        if self.check(val):
            self.i += 1
            return True
        return False

    def expect(self, val):
        if not self.check(val):
            raise VMError("'%s' 를 기대했지만 '%s'" % (val, self.peek().value))
        return self.next()

    def name(self):
        t = self.peek()
        if t.kind != "name":
            raise VMError("이름을 기대했지만 '%s'" % t.value)
        return self.next().value

    # ---- 블록 / 문장 ----
    def parse_chunk(self):
        b = self.block()
        if self.peek().kind != "eof":
            raise VMError("예상치 못한 토큰: '%s'" % self.peek().value)
        return b

    def block(self):
        stmts = []
        while self.peek().kind != "eof" and self.peek().value not in BLOCK_END:
            if self.accept(";"):
                continue
            s = self.statement()
            stmts.append(s)
            if s[0] == "return":
                break
        return stmts

    def statement(self):
        v = self.peek().value
        if v == "local":
            return self.stat_local()
        if v == "if":
            return self.stat_if()
        if v == "while":
            return self.stat_while()
        if v == "repeat":
            return self.stat_repeat()
        if v == "for":
            return self.stat_for()
        if v == "function":
            return self.stat_function()
        if v == "do":
            self.next()
            b = self.block()
            self.expect("end")
            return ("do", b)
        if v == "return":
            self.next()
            exprs = []
            if self.peek().kind != "eof" and self.peek().value not in BLOCK_END and not self.check(";"):
                exprs = self.explist()
            self.accept(";")
            return ("return", exprs)
        if v == "break":
            self.next()
            return ("break",)
        if v in ("goto", "::"):
            raise VMError("goto/라벨은 VM 모드 미지원")
        return self.stat_expr()

    def stat_local(self):
        self.next()
        if self.accept("function"):
            nm = self.name()
            fn = self.funcbody(False)
            return ("localfunc", nm, fn)
        names = [self.name()]
        while self.accept(","):
            names.append(self.name())
        exprs = []
        if self.accept("="):
            exprs = self.explist()
        return ("local", names, exprs)

    def stat_if(self):
        self.next()
        clauses = []
        cond = self.expr()
        self.expect("then")
        clauses.append((cond, self.block()))
        while self.check("elseif"):
            self.next()
            c = self.expr()
            self.expect("then")
            clauses.append((c, self.block()))
        elseb = None
        if self.accept("else"):
            elseb = self.block()
        self.expect("end")
        return ("if", clauses, elseb)

    def stat_while(self):
        self.next()
        cond = self.expr()
        self.expect("do")
        body = self.block()
        self.expect("end")
        return ("while", cond, body)

    def stat_repeat(self):
        self.next()
        body = self.block()
        self.expect("until")
        cond = self.expr()
        return ("repeat", body, cond)

    def stat_for(self):
        self.next()
        n1 = self.name()
        if self.accept("="):
            e1 = self.expr()
            self.expect(",")
            e2 = self.expr()
            e3 = self.expr() if self.accept(",") else None
            self.expect("do")
            body = self.block()
            self.expect("end")
            return ("numfor", n1, e1, e2, e3, body)
        names = [n1]
        while self.accept(","):
            names.append(self.name())
        self.expect("in")
        exprs = self.explist()
        self.expect("do")
        body = self.block()
        self.expect("end")
        return ("genfor", names, exprs, body)

    def stat_function(self):
        self.next()
        target = ("name", self.name())
        is_method = False
        while self.accept("."):
            target = ("index", target, ("str", self.name()))
        if self.accept(":"):
            target = ("index", target, ("str", self.name()))
            is_method = True
        fn = self.funcbody(is_method)
        return ("assign", [target], [fn])

    def funcbody(self, implicit_self):
        self.expect("(")
        params = ["self"] if implicit_self else []
        is_vararg = False
        if not self.check(")"):
            while True:
                if self.accept("..."):
                    is_vararg = True
                    break
                params.append(self.name())
                if not self.accept(","):
                    break
        self.expect(")")
        body = self.block()
        self.expect("end")
        return ("func", params, is_vararg, body)

    def stat_expr(self):
        e = self.suffixedexpr()
        if self.check("=") or self.check(","):
            targets = [e]
            while self.accept(","):
                targets.append(self.suffixedexpr())
            self.expect("=")
            exprs = self.explist()
            return ("assign", targets, exprs)
        if e[0] not in ("call", "methcall"):
            raise VMError("문장으로 쓸 수 없는 식입니다")
        return ("callstat", e)

    # ---- 식 ----
    def explist(self):
        es = [self.expr()]
        while self.accept(","):
            es.append(self.expr())
        return es

    def expr(self, limit=0):
        v = self.peek().value
        if v in ("not", "-", "#"):
            self.next()
            left = ("unop", v, self.expr(UNARY_PRI))
        else:
            left = self.simpleexpr()
        while True:
            op = self.peek().value
            pri = BINPRI.get(op)
            if not pri or pri[0] <= limit:
                break
            self.next()
            right = self.expr(pri[1])
            left = ("binop", op, left, right)
        return left

    def simpleexpr(self):
        t = self.peek()
        if t.kind == "number":
            self.next()
            return ("num", t.value)
        if t.kind == "string":
            self.next()
            return ("str", obfuscator.parse_lua_string(t.value))
        if t.kind == "longstring":
            self.next()
            return ("str", obfuscator.extract_long_inner(t.value))
        v = t.value
        if v == "nil":
            self.next(); return ("nil",)
        if v == "true":
            self.next(); return ("true",)
        if v == "false":
            self.next(); return ("false",)
        if v == "...":
            raise VMError("가변인자(...)는 VM 모드 미지원")
        if v == "{":
            return self.tablecons()
        if v == "function":
            self.next()
            return self.funcbody(False)
        return self.suffixedexpr()

    def primaryexpr(self):
        if self.accept("("):
            e = self.expr()
            self.expect(")")
            return ("paren", e)
        if self.peek().kind == "name":
            return ("name", self.next().value)
        raise VMError("예상치 못한 토큰: '%s'" % self.peek().value)

    def suffixedexpr(self):
        e = self.primaryexpr()
        while True:
            v = self.peek().value
            if v == ".":
                self.next()
                e = ("index", e, ("str", self.name()))
            elif v == "[":
                self.next()
                k = self.expr()
                self.expect("]")
                e = ("index", e, k)
            elif v == "(" or v == "{" or self.peek().kind in ("string", "longstring"):
                e = ("call", e, self.callargs())
            elif v == ":":
                self.next()
                m = self.name()
                e = ("methcall", e, m, self.callargs())
            else:
                break
        return e

    def callargs(self):
        if self.peek().kind in ("string", "longstring"):
            t = self.next()
            val = (obfuscator.parse_lua_string(t.value) if t.kind == "string"
                   else obfuscator.extract_long_inner(t.value))
            return [("str", val)]
        if self.check("{"):
            return [self.tablecons()]
        self.expect("(")
        if self.accept(")"):
            return []
        args = self.explist()
        self.expect(")")
        return args

    def tablecons(self):
        self.expect("{")
        fields = []
        while not self.check("}"):
            if self.check("["):
                self.next()
                k = self.expr()
                self.expect("]")
                self.expect("=")
                fields.append((k, self.expr()))
            elif self.peek().kind == "name" and self.peek(1).value == "=":
                key = ("str", self.next().value)
                self.next()
                fields.append((key, self.expr()))
            else:
                fields.append((None, self.expr()))
            if not (self.accept(",") or self.accept(";")):
                break
        self.expect("}")
        return ("table", fields)


# =====================================================================
# 컴파일러
# =====================================================================

class Label:
    __slots__ = ()


class FuncState:
    def __init__(self, parent):
        self.parent = parent
        self.code = []
        self.consts = []
        self.const_map = {}
        self.scopes = [{}]
        self.nlocals = 0
        self.maxlocals = 0
        self.params = 0
        self.upvals = []        # (kind, idx)  kind 0=parent local, 1=parent upval
        self.upval_map = {}
        self.breaks = []


def kidx(fs, val):
    if val in fs.const_map:
        return fs.const_map[val]
    i = len(fs.consts)
    fs.consts.append(val)
    fs.const_map[val] = i
    return i


def emit(fs, op, *operands):
    fs.code.append(("I", op, list(operands)))


def label(fs, lb):
    fs.code.append(("L", lb))


def enter_scope(fs):
    fs.scopes.append({})
    return fs.nlocals


def leave_scope(fs, saved):
    fs.scopes.pop()
    fs.nlocals = saved


def declare_local(fs, name):
    slot = fs.nlocals
    fs.nlocals += 1
    fs.maxlocals = max(fs.maxlocals, fs.nlocals)
    fs.scopes[-1][name] = slot
    return slot


def declare_temp(fs):
    slot = fs.nlocals
    fs.nlocals += 1
    fs.maxlocals = max(fs.maxlocals, fs.nlocals)
    return slot


def resolve_local(fs, name):
    for scope in reversed(fs.scopes):
        if name in scope:
            return scope[name]
    return None


def resolve_upval(fs, name):
    if fs.parent is None:
        return None
    if name in fs.upval_map:
        return fs.upval_map[name]
    pslot = resolve_local(fs.parent, name)
    if pslot is not None:
        idx = len(fs.upvals)
        fs.upvals.append((0, pslot))
        fs.upval_map[name] = idx
        return idx
    puv = resolve_upval(fs.parent, name)
    if puv is not None:
        idx = len(fs.upvals)
        fs.upvals.append((1, puv))
        fs.upval_map[name] = idx
        return idx
    return None


class Compiler:
    def __init__(self):
        self.protos = []

    # -------- 함수 --------
    def compile_main(self, chunk):
        fs = FuncState(None)
        self.protos.append(fs)      # proto 0 = main
        self.block(fs, chunk)
        emit(fs, RETURN, 0)
        return 0

    def compile_function(self, parent, node):
        _, params, is_vararg, body = node
        fs = FuncState(parent)
        fs.params = len(params)
        for p in params:
            declare_local(fs, p)
        pid = len(self.protos)
        self.protos.append(fs)
        self.block(fs, body)
        emit(fs, RETURN, 0)
        emit(parent, CLOSURE, pid + 1)

    # -------- 블록/문장 --------
    def block(self, fs, stmts):
        saved = enter_scope(fs)
        for s in stmts:
            self.stat(fs, s)
        leave_scope(fs, saved)

    def stat(self, fs, s):
        getattr(self, "s_" + s[0])(fs, s)

    def s_local(self, fs, s):
        _, names, exprs = s
        self.eval_values(fs, exprs, len(names))
        slots = [declare_local(fs, n) for n in names]
        for sl in slots:
            emit(fs, NEWCELL, sl + 1)
        for sl in reversed(slots):
            emit(fs, SETLOCAL, sl + 1)

    def s_localfunc(self, fs, s):
        _, name, fn = s
        slot = declare_local(fs, name)
        emit(fs, NEWCELL, slot + 1)
        self.compile_function(fs, fn)
        emit(fs, SETLOCAL, slot + 1)

    def s_assign(self, fs, s):
        _, targets, exprs = s
        n = len(targets)
        self.eval_values(fs, exprs, n)
        tmps = [declare_temp(fs) for _ in range(n)]
        for t in tmps:
            emit(fs, NEWCELL, t + 1)
        for t in reversed(tmps):
            emit(fs, SETLOCAL, t + 1)
        for i, tgt in enumerate(targets):
            if tgt[0] == "name":
                emit(fs, GETLOCAL, tmps[i] + 1)
                self.store_name(fs, tgt[1])
            elif tgt[0] == "index":
                self.expr(fs, tgt[1])
                self.expr(fs, tgt[2])
                emit(fs, GETLOCAL, tmps[i] + 1)
                emit(fs, SETINDEX)
            else:
                raise VMError("대입 대상이 잘못됨")

    def store_name(self, fs, name):
        slot = resolve_local(fs, name)
        if slot is not None:
            emit(fs, SETLOCAL, slot + 1)
            return
        uv = resolve_upval(fs, name)
        if uv is not None:
            emit(fs, SETUPVAL, uv + 1)
            return
        emit(fs, SETGLOBAL, kidx(fs, ("s", name)) + 1)

    def s_callstat(self, fs, s):
        self.call(fs, s[1], 0)

    def s_do(self, fs, s):
        self.block(fs, s[1])

    def s_return(self, fs, s):
        exprs = s[1]
        for e in exprs:
            self.expr(fs, e)
        emit(fs, RETURN, len(exprs))

    def s_break(self, fs, s):
        if not fs.breaks:
            raise VMError("break 가 루프 밖에 있음")
        emit(fs, JMP, fs.breaks[-1])

    def s_if(self, fs, s):
        _, clauses, elseb = s
        end = Label()
        for cond, body in clauses:
            nxt = Label()
            self.expr(fs, cond)
            emit(fs, JMPIFNOT, nxt)
            self.block(fs, body)
            emit(fs, JMP, end)
            label(fs, nxt)
        if elseb is not None:
            self.block(fs, elseb)
        label(fs, end)

    def s_while(self, fs, s):
        _, cond, body = s
        start, end = Label(), Label()
        label(fs, start)
        self.expr(fs, cond)
        emit(fs, JMPIFNOT, end)
        fs.breaks.append(end)
        self.block(fs, body)
        fs.breaks.pop()
        emit(fs, JMP, start)
        label(fs, end)

    def s_repeat(self, fs, s):
        _, body, cond = s
        start, end = Label(), Label()
        label(fs, start)
        fs.breaks.append(end)
        saved = enter_scope(fs)
        for st in body:
            self.stat(fs, st)
        self.expr(fs, cond)           # until 조건은 body 지역변수 접근 가능
        emit(fs, JMPIFNOT, start)
        leave_scope(fs, saved)
        fs.breaks.pop()
        label(fs, end)

    def s_numfor(self, fs, s):
        _, var, e1, e2, e3, body = s
        saved = enter_scope(fs)
        base = declare_temp(fs)       # i
        declare_temp(fs)              # limit  (base+1)
        declare_temp(fs)              # step   (base+2)
        emit(fs, NEWCELL, base + 1)
        emit(fs, NEWCELL, base + 2)
        emit(fs, NEWCELL, base + 3)
        self.expr(fs, e1); emit(fs, SETLOCAL, base + 1)
        self.expr(fs, e2); emit(fs, SETLOCAL, base + 2)
        if e3 is not None:
            self.expr(fs, e3)
        else:
            emit(fs, PUSHK, kidx(fs, ("n", "1")) + 1)
        emit(fs, SETLOCAL, base + 3)
        vslot = declare_local(fs, var)
        emit(fs, NEWCELL, vslot + 1)
        start, end = Label(), Label()
        emit(fs, FORPREP, base + 1, vslot + 1, end)
        label(fs, start)
        fs.breaks.append(end)
        self.block(fs, body)
        fs.breaks.pop()
        emit(fs, FORLOOP, base + 1, vslot + 1, start)
        label(fs, end)
        leave_scope(fs, saved)

    def s_genfor(self, fs, s):
        _, names, exprs, body = s
        saved = enter_scope(fs)
        f_s = declare_temp(fs)
        s_s = declare_temp(fs)
        c_s = declare_temp(fs)
        for sl in (f_s, s_s, c_s):
            emit(fs, NEWCELL, sl + 1)
        self.eval_values(fs, exprs, 3)
        emit(fs, SETLOCAL, c_s + 1)
        emit(fs, SETLOCAL, s_s + 1)
        emit(fs, SETLOCAL, f_s + 1)
        vslots = [declare_local(fs, n) for n in names]
        for sl in vslots:
            emit(fs, NEWCELL, sl + 1)
        start, end = Label(), Label()
        label(fs, start)
        emit(fs, GETLOCAL, f_s + 1)
        emit(fs, GETLOCAL, s_s + 1)
        emit(fs, GETLOCAL, c_s + 1)
        emit(fs, CALL, 2, len(names))
        for sl in reversed(vslots):
            emit(fs, SETLOCAL, sl + 1)
        emit(fs, GETLOCAL, vslots[0] + 1)
        emit(fs, JMPIFNIL, end)
        emit(fs, GETLOCAL, vslots[0] + 1)
        emit(fs, SETLOCAL, c_s + 1)
        fs.breaks.append(end)
        self.block(fs, body)
        fs.breaks.pop()
        emit(fs, JMP, start)
        label(fs, end)
        leave_scope(fs, saved)

    # -------- 식 --------
    def eval_values(self, fs, exprs, want):
        """exprs 를 평가해서 정확히 want 개의 값을 스택에 올린다."""
        m = len(exprs)
        if m == 0:
            for _ in range(want):
                emit(fs, PUSHNIL)
            return
        if want > m and exprs[-1][0] in ("call", "methcall"):
            for e in exprs[:-1]:
                self.expr(fs, e)
            self.call(fs, exprs[-1], want - (m - 1))
            return
        for e in exprs:
            self.expr(fs, e)
        if m < want:
            for _ in range(want - m):
                emit(fs, PUSHNIL)
        elif m > want:
            for _ in range(m - want):
                emit(fs, POP)

    def expr(self, fs, e):
        getattr(self, "e_" + e[0])(fs, e)

    def e_num(self, fs, e):
        emit(fs, PUSHK, kidx(fs, ("n", e[1])) + 1)

    def e_str(self, fs, e):
        emit(fs, PUSHK, kidx(fs, ("s", e[1])) + 1)

    def e_true(self, fs, e):
        emit(fs, PUSHTRUE)

    def e_false(self, fs, e):
        emit(fs, PUSHFALSE)

    def e_nil(self, fs, e):
        emit(fs, PUSHNIL)

    def e_paren(self, fs, e):
        self.expr(fs, e[1])

    def e_name(self, fs, e):
        name = e[1]
        slot = resolve_local(fs, name)
        if slot is not None:
            emit(fs, GETLOCAL, slot + 1)
            return
        uv = resolve_upval(fs, name)
        if uv is not None:
            emit(fs, GETUPVAL, uv + 1)
            return
        emit(fs, GETGLOBAL, kidx(fs, ("s", name)) + 1)

    def e_index(self, fs, e):
        self.expr(fs, e[1])
        self.expr(fs, e[2])
        emit(fs, GETINDEX)

    def e_call(self, fs, e):
        self.call(fs, e, 1)

    def e_methcall(self, fs, e):
        self.call(fs, e, 1)

    def e_func(self, fs, e):
        self.compile_function(fs, e)

    def e_unop(self, fs, e):
        _, op, operand = e
        self.expr(fs, operand)
        emit(fs, {"-": NEG, "not": NOT, "#": LEN}[op])

    def e_binop(self, fs, e):
        _, op, l, r = e
        if op == "and":
            end = Label()
            self.expr(fs, l)
            emit(fs, DUP)
            emit(fs, JMPIFNOT, end)
            emit(fs, POP)
            self.expr(fs, r)
            label(fs, end)
        elif op == "or":
            end = Label()
            self.expr(fs, l)
            emit(fs, DUP)
            emit(fs, JMPIF, end)
            emit(fs, POP)
            self.expr(fs, r)
            label(fs, end)
        else:
            self.expr(fs, l)
            self.expr(fs, r)
            emit(fs, BINOP[op])

    def e_table(self, fs, e):
        fields = e[1]
        emit(fs, NEWTABLE)
        arr = 1
        for key, val in fields:
            emit(fs, DUP)
            if key is None:
                emit(fs, PUSHK, kidx(fs, ("n", str(arr))) + 1)
                arr += 1
            else:
                self.expr(fs, key)
            self.expr(fs, val)
            emit(fs, SETINDEX)

    def call(self, fs, node, nret):
        if node[0] == "call":
            _, fn, args = node
            self.expr(fs, fn)
            for a in args:
                self.expr(fs, a)
            emit(fs, CALL, len(args), nret)
        else:  # methcall
            _, obj, m, args = node
            self.expr(fs, obj)
            for a in args:
                self.expr(fs, a)
            emit(fs, METHCALL, kidx(fs, ("s", m)) + 1, len(args), nret)


# =====================================================================
# 어셈블러 + 에미터
# =====================================================================

def assemble(fs, remap):
    pos = 1
    label_pos = {}
    for item in fs.code:
        if item[0] == "L":
            label_pos[item[1]] = pos
        else:
            pos += 1 + len(item[2])
    flat = []
    for item in fs.code:
        if item[0] == "L":
            continue
        flat.append(remap[item[1]])          # 옵코드는 랜덤값으로 치환
        for o in item[2]:
            flat.append(label_pos[o] if isinstance(o, Label) else o)
    return flat


def lua_str_literal(s):
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif o < 32 or o == 127:
            out.append("\\%d" % o)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def emit_const(c, skey):
    kind = c[0]
    if kind == "n":
        s = c[1]
        # 평범한 정수 상수는 계산식으로 숨김 (100 -> (31283+-31183))
        if s.isdigit():
            n = int(s)
            if n < 2 ** 31:
                a = _random.randint(-99999, 99999)
                return "(%d+%d)" % (a, n - a)
        return s
    if kind == "s":
        # 문자열 상수: 위치별 롤링키로 암호화 -> DS() 로 복호화
        nums = [(b + skey + (idx + 1)) % 256 for idx, b in enumerate(c[1].encode("utf-8"))]
        return "DS({%s})" % ",".join(str(x) for x in nums)
    raise VMError("알 수 없는 상수")


import random as _random

M_MOD = 16777216   # 2^24 (바이트코드 암호화 모듈러스)
NOP = 44           # 아무 일도 하지 않는 더미 명령어


# 각 옵코드의 Lua 핸들러 본문. @U@=unpack, @SEL@=select, @PK@=pack 별칭 자리표시자.
OP_BODIES = {
    1:  "sp=sp+1; S[sp]=K[code[ip]]; ip=ip+1",
    2:  "sp=sp+1; S[sp]=nil",
    3:  "sp=sp+1; S[sp]=true",
    4:  "sp=sp+1; S[sp]=false",
    5:  "S[sp]=nil; sp=sp-1",
    6:  "sp=sp+1; S[sp]=S[sp-1]",
    7:  "sp=sp+1; S[sp]=L[code[ip]][1]; ip=ip+1",
    8:  "L[code[ip]][1]=S[sp]; S[sp]=nil; sp=sp-1; ip=ip+1",
    9:  "L[code[ip]]={}; ip=ip+1",
    10: "sp=sp+1; S[sp]=up[code[ip]][1]; ip=ip+1",
    11: "up[code[ip]][1]=S[sp]; S[sp]=nil; sp=sp-1; ip=ip+1",
    12: "sp=sp+1; S[sp]=ENV[K[code[ip]]]; ip=ip+1",
    13: "ENV[K[code[ip]]]=S[sp]; S[sp]=nil; sp=sp-1; ip=ip+1",
    14: "local k=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=S[sp][k]",
    15: "local v,k,t=S[sp],S[sp-1],S[sp-2]; S[sp]=nil;S[sp-1]=nil;S[sp-2]=nil; sp=sp-3; t[k]=v",
    16: "sp=sp+1; S[sp]={}",
    17: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=S[sp]+b",
    18: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=S[sp]-b",
    19: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=S[sp]*b",
    20: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=S[sp]/b",
    21: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=S[sp]%b",
    22: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=S[sp]^b",
    23: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=S[sp]..b",
    24: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=(S[sp]==b)",
    25: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=(S[sp]~=b)",
    26: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=(S[sp]<b)",
    27: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=(S[sp]<=b)",
    28: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=(S[sp]>b)",
    29: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=(S[sp]>=b)",
    30: "S[sp]=-S[sp]",
    31: "S[sp]=not S[sp]",
    32: "S[sp]=#S[sp]",
    33: "ip=code[ip]",
    34: "local v=S[sp]; S[sp]=nil; sp=sp-1; if v then ip=code[ip] else ip=ip+1 end",
    35: "local v=S[sp]; S[sp]=nil; sp=sp-1; if not v then ip=code[ip] else ip=ip+1 end",
    36: "local v=S[sp]; S[sp]=nil; sp=sp-1; if v==nil then ip=code[ip] else ip=ip+1 end",
    37: ("local na,nr=code[ip],code[ip+1]; ip=ip+2; local a={}; "
         "for i=na,1,-1 do a[i]=S[sp]; S[sp]=nil; sp=sp-1 end; "
         "local fn=S[sp]; S[sp]=nil; sp=sp-1; "
         "local r=@PK@(fn(@U@(a,1,na))); for i=1,nr do sp=sp+1; S[sp]=r[i] end"),
    38: ("local kn,na,nr=K[code[ip]],code[ip+1],code[ip+2]; ip=ip+3; local a={}; "
         "for i=na,1,-1 do a[i]=S[sp]; S[sp]=nil; sp=sp-1 end; "
         "local se=S[sp]; S[sp]=nil; sp=sp-1; "
         "local r=@PK@(se[kn](se,@U@(a,1,na))); for i=1,nr do sp=sp+1; S[sp]=r[i] end"),
    39: ("local cid=code[ip]; ip=ip+1; local desc=PR[cid].u; local Uu={}; "
         "for i=1,#desc do local dd=desc[i]; if dd[1]==0 then Uu[i]=L[dd[2]] else Uu[i]=up[dd[2]] end end; "
         "sp=sp+1; S[sp]=function(...) return exec(cid,Uu,{...},@SEL@(\"#\",...)) end"),
    40: ("local n=code[ip]; ip=ip+1; if n==0 then return end; local r={}; "
         "for i=n,1,-1 do r[i]=S[sp]; S[sp]=nil; sp=sp-1 end; return @U@(r,1,n)"),
    41: ("local base,v,tgt=code[ip],code[ip+1],code[ip+2]; ip=ip+3; "
         "local i,lim,st=L[base][1],L[base+1][1],L[base+2][1]; "
         "if (st>0 and i<=lim) or (st<=0 and i>=lim) then L[v][1]=i else ip=tgt end"),
    42: ("local base,v,tgt=code[ip],code[ip+1],code[ip+2]; ip=ip+3; "
         "local i=L[base][1]+L[base+2][1]; L[base][1]=i; "
         "local lim,st=L[base+1][1],L[base+2][1]; "
         "if (st>0 and i<=lim) or (st<=0 and i>=lim) then L[v][1]=i; ip=tgt end"),
    43: "local b=S[sp]; S[sp]=nil; sp=sp-1; S[sp]=S[sp]//b",
    44: "",   # NOP
}


def make_remap():
    """내부 옵코드(1..44)를 서로 다른 랜덤값으로 매핑. 빌드마다 달라짐."""
    vals = _random.sample(range(1, 251), 44)
    return {i + 1: vals[i] for i in range(44)}


def _rname(used):
    """랜덤 식별자 생성 (별칭용)."""
    import string as _s
    while True:
        nm = _random.choice(_s.ascii_lowercase) + "".join(
            _random.choice(_s.ascii_letters + _s.digits)
            for _ in range(_random.randint(5, 7)))
        if nm not in used:
            used.add(nm)
            return nm


def _gen_dispatch(ops, bodies):
    """옵코드 핸들러를 바이너리 서치 트리로 생성 (AntiLua 스타일)."""
    ops = sorted(ops)
    if len(ops) <= 3:
        parts = []
        for i, o in enumerate(ops):
            parts.append("%s op==%d then %s" % ("if" if i == 0 else "elseif", o, bodies[o]))
        parts.append('else error(0) end')
        return " ".join(parts)
    mid = len(ops) // 2
    lo, hi = ops[:mid], ops[mid:]
    return "if op<=%d then %s else %s end" % (lo[-1], _gen_dispatch(lo, bodies), _gen_dispatch(hi, bodies))


def _insert_nops(fs, rate):
    """명령어 사이사이에 더미 NOP 를 랜덤 삽입해 바이트코드를 부풀림."""
    new = []
    for item in fs.code:
        if _random.random() < rate:
            new.append(("I", NOP, []))
        new.append(item)
    fs.code = new


def _insert_opaque(fs, rate):
    """제어흐름 난독화: 라이브 불투명 조건문(항상 참) + 죽은 코드 블록 삽입.

    함수 진입 시 랜덤 seed 로컬을 심고, 본문 곳곳에
      if seed==SEED then <계속> else <죽은 junk> end
    형태를 넣는다. seed==SEED 는 항상 참이라 실행은 동일하지만,
    디컴파일러는 죽은 분기를 분석해야 하고 실행 순서가 복잡해진다.
    (스택 중립 + 제어흐름 중립이라 어디에 넣어도 실행 결과 불변)
    """
    seed_slot = fs.maxlocals
    fs.maxlocals += 1
    seed_cidx = len(fs.consts)
    fs.consts.append(("n", str(_random.randint(10000, 9999999))))
    # 진입 시 seed 초기화
    init = [("I", NEWCELL, [seed_slot + 1]),
            ("I", PUSHK, [seed_cidx + 1]),
            ("I", SETLOCAL, [seed_slot + 1])]
    out = list(init)
    for item in fs.code:
        out.append(item)
        if item[0] == "I" and item[1] not in (RETURN, JMP) and _random.random() < rate:
            real = Label()
            out.append(("I", GETLOCAL, [seed_slot + 1]))   # seed
            out.append(("I", PUSHK, [seed_cidx + 1]))       # SEED
            out.append(("I", EQ, []))                       # seed==SEED -> 항상 true
            out.append(("I", JMPIF, [real]))                # 항상 real 로 점프
            for _ in range(_random.randint(1, 4)):          # 죽은 junk
                out.append(("I", NOP, []))
            out.append(("L", real))
    fs.code = out


import re as _re

# 랜덤화할 VM 내부 구조 이름들 (의미 없는 짧은 이름으로 치환)
_STRUCT = ["exec", "code", "RU8", "ENV", "op", "DS", "RD", "BF", "PR", "OM", "RM",
           "up", "S", "sp", "ip", "L", "K", "M", "A", "B"]


def _apply_renames(s, m):
    keys = sorted(m, key=len, reverse=True)
    pat = _re.compile(r"\b(" + "|".join(_re.escape(k) for k in keys) + r")\b")
    return pat.sub(lambda mo: m[mo.group(1)], s)


def _decoy_fn(used):
    """실제로는 호출 안 되는 '가짜 함수' 1개 생성 (분석 교란용)."""
    ri = _random.randint
    name = _rname(used)
    body = _random.choice([
        "local x=%d local y=%d for z=1,%d do x=x+y*z end return x" % (ri(1, 99), ri(1, 99), ri(3, 9)),
        "local x={} for y=1,%d do x[y]=(y*%d)%%256 end return x" % (ri(3, 12), ri(2, 50)),
        "local x=%d if x>%d then return x else return x-%d end" % (ri(1, 99), ri(120, 200), ri(1, 40)),
        "return (%d*%d+%d)%%%d" % (ri(2, 99), ri(2, 99), ri(1, 99), ri(50, 255)),
        "local x=%d local y=%d while y>0 do x=x+1 y=y-1 end return x" % (ri(1, 50), ri(1, 9)),
        "local x={} for y=1,%d do x[y]=y end return #x+%d" % (ri(2, 8), ri(1, 50)),
    ])
    params = ",".join(_rname(used) for _ in range(ri(0, 3)))
    return name, "local %s=function(%s) %s end" % (name, params, body)


def _gen_decoys(used, count):
    """가짜 함수 여러 개 + 안 쓰이는 테이블(핸들러처럼 위장)."""
    names, defs = [], []
    for _ in range(count):
        n, d = _decoy_fn(used)
        names.append(n)
        defs.append(d)
    defs.append("local %s={%s}" % (_rname(used), ",".join(names)))
    return defs


def emit_program(compiler, remap, A, B, skey, heavy=True):
    used = set()
    nchar = _rname(used); nconcat = _rname(used); nunpack = _rname(used)
    nselect = _rname(used); ngetfenv = _rname(used); nbuffer = _rname(used)
    ngetmeta = _rname(used); ndebug = _rname(used); ntype = _rname(used)
    nbit = _rname(used); npack = _rname(used)

    # 제어흐름 난독화 + 더미 NOP (heavy 모드)
    # CFF 는 유지하되 비율을 낮춰 실행 속도 오버헤드 최소화
    if heavy:
        for fs in compiler.protos:
            _insert_opaque(fs, 0.08)
            _insert_nops(fs, 0.12)

    # 핸들러 본문: 별칭 적용 + code[x] -> RD(x) (버퍼에서 즉시 복호화)
    bodies = {}
    for o, b in OP_BODIES.items():
        b = b.replace("@U@", nunpack).replace("@SEL@", nselect).replace("@PK@", npack)
        b = _re.sub(r"code\[([^\]]+)\]", r"RD(\1)", b)
        bodies[o] = b

    # 더미(죽은) 핸들러 추가 -> 디스패치 트리 패딩
    jcount = _random.randint(24, 40) if heavy else 6
    for i in range(jcount):
        bodies[45 + i] = "local __z%d=%d" % (i, _random.randint(1, 99999))

    dispatch = _gen_dispatch(list(bodies.keys()), bodies)

    # 프로토: 바이트코드를 암호화해서 buffer 바이너리 문자열로 저장
    parts = []
    for i, fs in enumerate(compiler.protos):
        flat = assemble(fs, remap)
        enc = [(v + ((p + 1) * A + B)) % M_MOD for p, v in enumerate(flat)]
        bs = "".join("\\%03d\\%03d\\%03d" % (w % 256, (w // 256) % 256, (w // 65536) % 256)
                     for w in enc)
        k = ",".join(emit_const(x, skey) for x in fs.consts)
        u = ",".join("{%d,%d}" % (kind, idx + 1) for (kind, idx) in fs.upvals)
        parts.append('PR[%d]={c=BF("%s"),k={%s},n=%d,p=%d,u={%s}}'
                     % (i + 1, bs, k, fs.maxlocals, fs.params, u))

    # 옵코드 맵을 정적 테이블이 아니라 런타임에 재구성 (암호화된 배열 -> 루프)
    rmkey = _random.randint(1, 200)
    rm = ",".join(str((remap[i] + rmkey) % 256) for i in range(1, 45))

    sc = []
    sc.append("local M=%d local A=%d local B=%d" % (M_MOD, A, B))
    sc.append("local BF=%s and %s.fromstring or function(s) return {s} end" % (nbuffer, nbuffer))
    sc.append("local RU8=%s and %s.readu8 or function(b,o) return string.byte(b[1],o+1) end" % (nbuffer, nbuffer))
    sc.append("local RM={%s}" % rm)
    sc.append("local OM={} for i=1,#RM do OM[(RM[i]-%d)%%256]=i end" % rmkey)
    sc.append("local function DS(t) local r={} for i=1,#t do r[i]=%s((t[i]-%d-i)%%256) end return %s(r) end"
              % (nchar, skey, nconcat))
    sc.append("local PR={}")
    sc.extend(parts)
    sc.append("local function %s(...) return {n=%s(\"#\",...), ...} end" % (npack, nselect))
    sc.append("local ENV=(%s and %s(1)) or _ENV or _G" % (ngetfenv, ngetfenv))
    sc.append("local function exec(pid,up,args,nargs)")
    sc.append("  local pr=PR[pid]")
    sc.append("  local code=pr.c")
    sc.append("  local K=pr.k")
    sc.append("  local function RD(i) local o=(i-1)*3 return (RU8(code,o)+RU8(code,o+1)*256+RU8(code,o+2)*65536-((i*A+B)%M))%M end")
    sc.append("  local L={} for i=1,pr.n do L[i]={} end for i=1,pr.p do L[i][1]=args[i] end")
    sc.append("  local S,sp,ip={},0,1")
    sc.append("  while true do")
    sc.append("    local op=OM[RD(ip)] ip=ip+1")
    sc.append("    " + dispatch)
    sc.append("  end")
    sc.append("end")
    sc.append("return exec(1,{},{},0)")

    # 가짜 함수들을 최상위 스코프에 흩뿌림 (절대 호출 안 됨, 분석 교란용)
    if heavy:
        decoys = _gen_decoys(used, _random.randint(8, 12))
        exec_i = next(i for i, l in enumerate(sc) if "(pid,up,args,nargs)" in l)
        for d in decoys:
            p = _random.randint(5, exec_i)
            sc.insert(p, d)
            exec_i += 1

    inner = "\n".join(sc)

    # 모든 구조 이름을 랜덤 식별자로 치환
    rmap = {name: _rname(used) for name in _STRUCT}
    inner = _apply_renames(inner, rmap)

    params = ",".join([nchar, nconcat, nunpack, nselect, ngetfenv,
                       nbuffer, ngetmeta, ndebug, ntype, nbit])
    callargs = ("string.char,table.concat,(table.unpack or unpack),select,getfenv,"
                "buffer,getmetatable,debug,type,bit32")
    return "return (function(%s)\n%s\nend)(%s)\n" % (params, inner, callargs)


def vm_obfuscate(src, heavy=True):
    """Lua 소스 -> VM 기반 난독화 (옵코드재배치+바이너리디스패치+별칭+NOP+암호화)."""
    tokens = obfuscator.tokenize(src)
    ast = Parser(tokens).parse_chunk()
    c = Compiler()
    c.compile_main(ast)
    remap = make_remap()
    A = _random.randint(1, M_MOD - 1)
    B = _random.randint(1, M_MOD - 1)
    skey = _random.randint(1, 255)
    return emit_program(c, remap, A, B, skey, heavy)


if __name__ == "__main__":
    import os
    sample = (open("_vmtest.lua", encoding="utf-8").read()
              if os.path.exists("_vmtest.lua") else 'print("hi "..(1+2))')
    print(vm_obfuscate(sample))
