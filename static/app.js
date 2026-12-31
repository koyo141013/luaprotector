// ===== 탭 전환 =====
document.querySelectorAll(".tab").forEach(function (t) {
    t.onclick = function () {
        document.querySelectorAll(".tab").forEach(x => x.classList.remove("active"));
        document.querySelectorAll(".panel").forEach(x => x.classList.remove("active"));
        t.classList.add("active");
        document.getElementById("tab-" + t.dataset.tab).classList.add("active");
        if (t.dataset.tab === "keys") { loadKeys(); fillScriptSelect(); }
        if (t.dataset.tab === "scripts") loadScriptsTab();
    };
});

function msg(id, text, ok) {
    const el = document.getElementById(id);
    el.textContent = text;
    el.className = "msg " + (ok ? "ok" : "err");
}

async function api(url, method, body) {
    const opt = { method: method, headers: { "Content-Type": "application/json" } };
    if (body) opt.body = JSON.stringify(body);
    const r = await fetch(url, opt);
    return r.json();
}

function copyText(id) {
    const t = document.getElementById(id);
    if (!t.value.trim()) return;
    navigator.clipboard.writeText(t.value);
}

// ===== 난독화 =====
function collectOpts() {
    const ids = ["enc_strings", "obf_numbers", "strip_comments", "minify", "junk", "antitamper", "vm"];
    const o = {};
    ids.forEach(k => o[k] = document.getElementById("o_" + k).checked);
    return o;
}

async function runObfuscate() {
    const code = document.getElementById("input").value;
    if (!code.trim()) { msg("obf_msg", "코드를 입력해줘!", false); return; }
    msg("obf_msg", "난독화 중...", true);
    const res = await api("/api/obfuscate", "POST", { code: code, opts: collectOpts() });
    if (res.ok) {
        document.getElementById("output").value = res.result;
        document.getElementById("sizeinfo").textContent =
            res.size_in + " B → " + res.size_out + " B";
        msg("obf_msg", "완료!", true);
    } else {
        msg("obf_msg", "오류: " + res.error, false);
    }
}

async function saveScript() {
    const code = document.getElementById("output").value;
    const id = document.getElementById("save_id").value.trim();
    if (!code.trim()) { msg("obf_msg", "먼저 난독화 실행 ㄱㄱ", false); return; }
    const res = await api("/api/scripts", "POST", { id: id, code: code });
    if (res.ok) { msg("obf_msg", "서버에 저장됨: scripts/" + res.id + ".lua ('스크립트 관리' 탭에서 확인)", true); loadScriptsTab(); }
    else msg("obf_msg", "저장 실패: " + res.error, false);
}

// 파일 열기 (업로드)
function openFile(ev) {
    const f = ev.target.files[0];
    if (!f) return;
    const r = new FileReader();
    r.onload = e => {
        document.getElementById("input").value = e.target.result;
        msg("obf_msg", "파일 불러옴: " + f.name, true);
    };
    r.readAsText(f);
    ev.target.value = "";
}

// 결과 다운로드
function downloadOutput() {
    const code = document.getElementById("output").value;
    if (!code.trim()) { msg("obf_msg", "다운로드할 결과가 없어", false); return; }
    const id = document.getElementById("save_id").value.trim() || "protected";
    const blob = new Blob([code], { type: "text/plain" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = id + ".lua";
    a.click();
    URL.revokeObjectURL(a.href);
}

// ===== 스크립트 관리 탭 =====
// 원본 코드 작성 → 자동 난독화(VM+암호화) → 저장
async function createScript() {
    const id = document.getElementById("ns_id").value.trim();
    const code = document.getElementById("ns_code").value;
    if (!id || !code.trim()) { msg("ns_msg", "ID랑 코드 둘 다 입력해줘", false); return; }
    msg("ns_msg", "난독화 중...", true);
    const res = await api("/api/scripts/obfuscate", "POST", { id: id, code: code });
    if (res.ok) {
        msg("ns_msg", "저장됨: " + res.id + ".lua (" + res.size + " B, 자동 난독화 완료)", true);
        document.getElementById("ns_code").value = "";
        document.getElementById("ns_id").value = "";
        loadScriptsTab();
    } else {
        msg("ns_msg", "실패: " + res.error, false);
    }
}

async function loadScriptsTab() {
    const res = await api("/api/scripts", "GET");
    const tb = document.querySelector("#scripttable tbody");
    tb.innerHTML = "";
    document.getElementById("scount").textContent = res.ok ? "(" + res.scripts.length + "개)" : "";
    if (!res.ok || res.scripts.length === 0) {
        tb.innerHTML = "<tr><td colspan='3' style='color:var(--sub)'>저장된 스크립트 없음 — '난독화' 탭에서 저장하세요</td></tr>";
        return;
    }
    const origin = window.location.origin;
    res.scripts.forEach(function (s) {
        const tr = document.createElement("tr");
        tr.innerHTML =
            "<td class='key'>" + s + ".lua</td>" +
            "<td style='color:var(--sub);font-size:12px'>" + origin + "/verify?id=" + s + "</td>" +
            "<td style='white-space:nowrap'>" +
              "<button class='rst' onclick=\"loaderFor('" + s + "')\">로더 생성</button>" +
              "<button class='del' onclick=\"delScriptTab('" + s + "')\">삭제</button>" +
            "</td>";
        tb.appendChild(tr);
    });
}

async function delScriptTab(sid) {
    if (!confirm(sid + ".lua 삭제?")) return;
    const res = await api("/api/scripts/" + sid, "DELETE");
    if (res.ok) { msg("scripts_msg", "삭제됨: " + sid + ".lua", true); loadScriptsTab(); }
    else msg("scripts_msg", "삭제 실패: " + res.error, false);
}

// 이 스크립트로 로더 바로 생성 (로더 탭으로 이동 + 프리필)
function loaderFor(sid) {
    document.querySelector(".tab[data-tab=loader]").click();
    document.getElementById("l_id").value = sid;
    makeLoader();
}

// 키 발급용 스크립트 드롭다운 채우기
async function fillScriptSelect() {
    const res = await api("/api/scripts", "GET");
    const sel = document.getElementById("k_script");
    const cur = sel.value;
    sel.innerHTML = "<option value=''>전체 스크립트</option>";
    if (res.ok) res.scripts.forEach(s => {
        const o = document.createElement("option");
        o.value = s; o.textContent = s;
        sel.appendChild(o);
    });
    sel.value = cur;
}

// ===== 키 관리 (NKIE 스타일 카드) =====
let _keys = [];
let _filter = "all";
const STATUS_KO = { active: "활성", used: "사용됨", expired: "만료됨" };

function relTime(ts) {
    if (!ts) return "-";
    let d = Date.now() / 1000 - ts;
    if (d < 0) {
        const a = -d;
        if (a < 3600) return Math.round(a / 60) + "분 안에";
        if (a < 86400) return Math.round(a / 3600) + "시간 안에";
        return Math.round(a / 86400) + "일 안에";
    }
    if (d < 60) return "방금";
    if (d < 3600) return Math.round(d / 60) + "분 전";
    if (d < 86400) return Math.round(d / 3600) + "시간 전";
    return Math.round(d / 86400) + "일 전";
}
function expLabel(k) {
    if (!k.expires) return "무제한";
    if (k.status === "expired") return "만료됨";
    return relTime(k.expires);
}
function kcell(k, v) {
    return "<div><div class='kk'>" + k + "</div><div class='kv'>" + v + "</div></div>";
}

async function loadKeys() {
    const res = await api("/api/keys", "GET");
    _keys = res.ok ? res.keys : [];
    const c = { all: _keys.length, active: 0, used: 0, expired: 0 };
    _keys.forEach(k => c[k.status]++);
    document.getElementById("st_all").textContent = c.all;
    document.getElementById("st_active").textContent = c.active;
    document.getElementById("st_used").textContent = c.used;
    document.getElementById("st_expired").textContent = c.expired;
    renderKeys();
}

function renderKeys() {
    const grid = document.getElementById("keygrid");
    const list = _filter === "all" ? _keys : _keys.filter(k => k.status === _filter);
    if (list.length === 0) {
        grid.innerHTML = "<div style='color:var(--sub);padding:20px'>키 없음 — 위에서 발급하세요</div>";
        return;
    }
    grid.innerHTML = "";
    list.forEach(function (k) {
        const card = document.createElement("div");
        card.className = "kcard";
        card.innerHTML =
            "<div class='kcard-head'><span class='kid'>" + k.id + "</span>" +
              "<span class='kstatus " + k.status + "'>● " + STATUS_KO[k.status] + "</span></div>" +
            "<div class='kkey'><code title='" + k.key + "'>" + k.key + "</code>" +
              "<button title='복사' onclick=\"copyKey('" + k.key + "')\">📋</button></div>" +
            "<div class='kinfo'>" +
              kcell("만료", expLabel(k)) +
              kcell("생성됨", relTime(k.created)) +
              kcell("기기(HWID)", k.hwid || "미등록") +
              kcell("실행 횟수", k.uses) +
              kcell("스크립트", k.script ? escapeHtml(k.script) : "전체") +
              kcell("메모", escapeHtml(k.note) || "-") +
            "</div>" +
            "<div class='kcard-actions'>" +
              "<button onclick=\"resetKey('" + k.key + "')\">기기 초기화</button>" +
              "<button class='kdel' onclick=\"delKey('" + k.key + "')\">삭제</button></div>";
        grid.appendChild(card);
    });
}

function copyKey(key) {
    navigator.clipboard.writeText(key);
    msg("keys_msg", "키 복사됨 📋", true);
}

// 통계 카드 = 필터
document.querySelectorAll(".stat").forEach(function (s) {
    s.onclick = function () {
        _filter = s.dataset.filter;
        document.querySelectorAll(".stat").forEach(x => x.classList.remove("active-filter"));
        s.classList.add("active-filter");
        renderKeys();
    };
});

async function addKey() {
    const days = document.getElementById("k_days").value;
    const note = document.getElementById("k_note").value;
    const script = document.getElementById("k_script").value;
    const res = await api("/api/keys", "POST", { days: days, note: note, script: script });
    if (res.ok) {
        msg("keys_msg", "발급됨: " + res.key, true);
        document.getElementById("k_note").value = "";
        loadKeys();
    } else {
        msg("keys_msg", "발급 실패: " + res.error, false);
    }
}

async function delKey(key) {
    if (!confirm(key + " 삭제?")) return;
    const res = await api("/api/keys/" + key, "DELETE");
    if (res.ok) { msg("keys_msg", "삭제됨", true); loadKeys(); }
}

async function resetKey(key) {
    const res = await api("/api/keys/" + key + "/reset", "POST");
    if (res.ok) { msg("keys_msg", "기기(HWID) 초기화됨: " + key, true); loadKeys(); }
}

// ===== 로더 =====
async function makeLoader() {
    const server = document.getElementById("l_server").value.trim();
    const id = document.getElementById("l_id").value.trim();
    const res = await api("/api/loader", "POST", { server: server, id: id });
    if (res.ok) document.getElementById("loader_out").value = res.code;
}

function escapeHtml(s) {
    return (s || "").replace(/[&<>"]/g, c =>
        ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

// 서버주소 자동 채움
document.getElementById("l_server").value = window.location.origin;
