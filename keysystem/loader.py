# -*- coding: utf-8 -*-
"""로더 Lua 코드 생성기."""

LOADER_TEMPLATE = """-- ================================================
--  LuaProtector 보호 로더
--  이 코드를 유저에게 배포하세요.
--  올바른 키 + 등록된 기기에서만 스크립트가 실행됩니다.
-- ================================================
local KEY       = "PASTE-YOUR-KEY-HERE"   -- 발급받은 키를 여기에
local SERVER    = "{server}"
local SCRIPT_ID = "{sid}"

-- 기기 식별자(HWID) 가져오기
local function getHWID()
    local ok, id = pcall(function()
        return game:GetService("RbxAnalyticsService"):GetClientId()
    end)
    if ok and id then return tostring(id) end
    return "UNKNOWN-HWID"
end

local hwid = getHWID()
local url  = SERVER .. "/verify?key=" .. KEY
          .. "&hwid=" .. hwid .. "&id=" .. SCRIPT_ID

local ok, resp = pcall(function() return game:HttpGet(url) end)
if not ok or not resp then
    warn("[LuaProtector] 서버에 연결할 수 없습니다.")
    return
end

-- 서버가 "ERROR:" 로 시작하면 인증 실패
if string.sub(resp, 1, 6) == "ERROR:" then
    warn("[LuaProtector] 인증 실패 - " .. string.sub(resp, 7))
    return
end

-- 인증 성공 -> 받은 스크립트 실행
local fn = loadstring or load
local f  = fn(resp)
if f then
    f()
else
    warn("[LuaProtector] 스크립트 로드 실패")
end
"""


def build_loader(server, script_id):
    return LOADER_TEMPLATE.format(server=server.rstrip("/"), sid=script_id)
