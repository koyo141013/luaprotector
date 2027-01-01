# -*- coding: utf-8 -*-
"""로더 Lua 코드 생성기 (loadstring 한 줄 스타일)."""

LOADER_TEMPLATE = '''-- ================================================
--  LuaProtector 로더  (유저에게 배포하세요)
--  아래 key 에 발급받은 키를 넣고 실행하면 끝!
-- ================================================
local key = "PASTE-YOUR-KEY-HERE"

loadstring(game:HttpGet("{server}/verify?id={sid}&key=" .. key .. "&hwid=" .. game:GetService("RbxAnalyticsService"):GetClientId()))()
'''


def build_loader(server, script_id):
    return LOADER_TEMPLATE.format(server=server.rstrip("/"), sid=script_id)
