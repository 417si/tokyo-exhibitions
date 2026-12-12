// 展覧会ポスター帖 — フロントエンド（ビルド不要の素のJavaScript）
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* 保存できない環境 */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* noop */ } },
};

// ---------- 日付 ----------
const TODAY = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
const toDate = (iso) => { const [y, m, d] = iso.split("-").map(Number); return new Date(Date.UTC(y, m - 1, d)); };
const toISO = (dt) => dt.toISOString().slice(0, 10);
const addDays = (iso, n) => { const d = toDate(iso); d.setUTCDate(d.getUTCDate() + n); return toISO(d); };
const diff = (a, b) => Math.round((toDate(b) - toDate(a)) / 864e5);
const WD = ["日", "月", "火", "水", "木", "金", "土"];
const fmt = (iso, withYear = false) => {
  if (!iso) return "";
  const d = toDate(iso);
  return `${withYear ? d.getUTCFullYear() + "年" : ""}${d.getUTCMonth() + 1}月${d.getUTCDate()}日（${WD[d.getUTCDay()]}）`;
};
const short = (iso) => { const d = toDate(iso); return `${d.getUTCMonth() + 1}/${d.getUTCDate()}`; };
const period = (it) => it.start ? `${short(it.start)}–${short(it.end)}` : `〜${short(it.end)}`;

const AREA_ORDER = ["上野・谷中", "丸の内・銀座・竹橋", "六本木・青山・白金", "渋谷・表参道", "新宿・初台", "文京・池袋",
  "清澄白河・両国", "恵比寿・目黒・品川", "世田谷・杉並・練馬", "多摩", "神奈川", "埼玉・千葉"];
const areaRank = (a) => { const i = AREA_ORDER.indexOf(a); return i < 0 ? 99 : i; };
const byArea = (a, b) => areaRank(a) - areaRank(b) || a.localeCompare(b, "ja");
const KIND = { museum: "美術館", history: "博物館・資料館", design: "デザイン・写真", gallery: "ギャラリー" };
const PALETTE = [
  ["#1b1a17", "#f3f0e8"], ["#c8402a", "#fff7ee"], ["#2f4a6b", "#f2efe6"], ["#e7d9b8", "#1b1a17"],
  ["#2f6b4f", "#f4f0e4"], ["#d9cfe3", "#2b2236"], ["#efe7d6", "#8a2b1b"], ["#3d3a35", "#e9c46a"],
  ["#b8c9c2", "#1b1a17"], ["#f1b5a0", "#1b1a17"],
];
const hash = (s) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);

// ---------- 状態 ----------
const S = {
  meta: null, key: null, items: [], venues: {},
  f: { q: "", status: "all", kind: "", areas: new Set(), fav: false, venue: null },
  sort: "end",
  view: "grid",
  cal: { y: 0, m: 0, mode: "month", day: null },
  favs: new Set(store.get("tep:fav", [])),
  showNoImg: store.get("tep:noimg", false),
};

// ---------- 暗号 ----------
const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
async function deriveKey(pw, salt, iterations) {
  const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(pw), "PBKDF2", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({ name: "PBKDF2", salt: b64(salt), iterations, hash: "SHA-256" },
    base, { name: "AES-GCM", length: 256 }, true, ["decrypt"]);
}
async function decrypt(key, buf) {
  const u = new Uint8Array(buf);
  return crypto.subtle.decrypt({ name: "AES-GCM", iv: u.slice(0, 12) }, key, u.slice(12));
}
async function gunzipText(buf) {
  const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Response(stream).text();
}
const keyStoreName = () => `tep:key:${S.meta.salt}`;

async function tryUnlock(key) {
  const res = await fetch("data.bin", { cache: "no-cache" });
  if (!res.ok) throw new Error("data.bin を読み込めませんでした");
  const plain = await decrypt(key, await res.arrayBuffer()); // パスワード違いはここで例外
  return JSON.parse(await gunzipText(plain));
}

const imgCache = new Map();
function loadImage(id) {
  if (!imgCache.has(id)) {
    imgCache.set(id, (async () => {
      const r = await fetch(`img/${id}.bin`);
      if (!r.ok) throw new Error("img");
      const plain = await decrypt(S.key, await r.arrayBuffer());
      return URL.createObjectURL(new Blob([plain], { type: "image/jpeg" }));
    })());
  }
  return imgCache.get(id);
}
const io = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
  for (const e of entries) if (e.isIntersecting) { io.unobserve(e.target); attachImage(e.target); }
}, { rootMargin: "400px" }) : null;
function attachImage(el) {
  const id = el.dataset.img;
  loadImage(id).then((url) => {
    const img = new Image();
    img.alt = "";
    img.onload = () => { img.classList.add("loaded"); el.classList.add("has-img"); };
    img.src = url;
    el.prepend(img);
  }).catch(() => {});
}
function hydrateImages(root = document) {
  for (const el of $$(".poster[data-img]:not([data-done])", root)) {
    el.dataset.done = "1";
    io ? io.observe(el) : attachImage(el);
  }
}

// ---------- 起動 ----------
async function boot() {
  try {
    S.meta = await (await fetch("meta.json", { cache: "no-cache" })).json();
  } catch {
    document.body.innerHTML = "<p style='padding:2em'>meta.json が見つかりません。<code>python -m scraper.build</code> でビルドしてください。</p>";
    return;
  }
  document.title = S.meta.title || document.title;
  if (S.meta.mode === "private") {
    const saved = store.get(keyStoreName(), null);
    if (saved) {
      try {
        S.key = await crypto.subtle.importKey("raw", b64(saved), "AES-GCM", false, ["decrypt"]);
        return start(await tryUnlock(S.key));
      } catch { store.del(keyStoreName()); }
    }
    showLock();
  } else {
    start(await (await fetch("data.json", { cache: "no-cache" })).json());
  }
}

function showLock() {
  $("#lock").hidden = false;
  $("#pw").focus();
  $("#lock-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = $("#unlock");
    btn.disabled = true; btn.textContent = "確認しています…";
    $("#lock-error").textContent = "";
    try {
      const key = await deriveKey($("#pw").value, S.meta.salt, S.meta.iterations);
      const data = await tryUnlock(key);
      S.key = key;
      if ($("#remember").checked) {
        const raw = new Uint8Array(await crypto.subtle.exportKey("raw", key));
        store.set(keyStoreName(), btoa(String.fromCharCode(...raw)));
      }
      $("#lock").hidden = true;
      start(data);
    } catch (e) {
      $("#lock-error").textContent = e.name === "OperationError" ? "パスワードが違います。" : `読み込めませんでした（${e.message}）`;
      btn.disabled = false; btn.textContent = "開く";
    }
  });
}

function start(data) {
  S.items = data.items.map((it) => ({ ...it, _s: (it.title + " " + (it.description || "")).toLowerCase() }));
  for (const v of data.venues) S.venues[v.id] = v;
  S.sources = data.sources || [];
  for (const it of S.items) {
    const v = S.venues[it.venue_id] || { name: "", area: "その他", kind: "gallery" };
    it._v = v;
    it._s += " " + v.name.toLowerCase();
  }
  const upd = data.generated_at ? data.generated_at.replace("T", " ").slice(0, 16) : "";
  $("#updated").textContent = upd ? `・${upd} 更新` : "";
  const t = toDate(TODAY);
  S.cal.y = t.getUTCFullYear(); S.cal.m = t.getUTCMonth();
  $("#app").hidden = false;
  if (S.meta.mode === "private") $("#logout").hidden = false;
  bindUI();
  const h = location.hash.slice(1);
  setView(["grid", "cal", "venues"].includes(h) ? h : "grid");
}

// ---------- 絞り込み ----------
function statusOf(it) {
  const s = it.start || TODAY;
  if (it.end < TODAY) return "past";
  if (s > TODAY) return diff(TODAY, s) <= 14 ? "soon" : "later";
  return diff(TODAY, it.end) <= 14 ? "ending" : "now";
}
function filtered({ ignoreStatus = false } = {}) {
  const { q, status, kind, areas, fav, venue } = S.f;
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  let out = S.items.filter((it) => {
    if (it.end < TODAY) return false;
    if (venue && it.venue_id !== venue) return false;
    if (kind && it._v.kind !== kind) return false;
    if (areas.size && !areas.has(it._v.area)) return false;
    if (fav && !S.favs.has(it.id)) return false;
    if (words.length && !words.every((w) => it._s.includes(w))) return false;
    if (!ignoreStatus && status !== "all") {
      const st = statusOf(it);
      if (status === "now" && !(st === "now" || st === "ending")) return false;
      if (status === "ending" && st !== "ending") return false;
      if (status === "soon" && !(st === "soon" || st === "later")) return false;
    }
    return true;
  });
  const by = {
    end: (a, b) => a.end.localeCompare(b.end),
    start: (a, b) => (a.start || TODAY).localeCompare(b.start || TODAY) || a.end.localeCompare(b.end),
    new: (a, b) => {
      const pa = (a.start || "") <= TODAY, pb = (b.start || "") <= TODAY;
      if (pa !== pb) return pa ? -1 : 1;
      return pa ? (b.start || "").localeCompare(a.start || "") : (a.start || "").localeCompare(b.start || "");
    },
    venue: (a, b) => byArea(a._v.area, b._v.area) || a._v.name.localeCompare(b._v.name, "ja") || a.end.localeCompare(b.end),
  }[S.sort];
  return out.sort(by);
}

// ---------- 描画: ポスター ----------
function badge(it) {
  const st = statusOf(it);
  const left = diff(TODAY, it.end);
  if (st === "ending") return left === 0 ? `<span class="badge end">本日まで</span>` : `<span class="badge end">あと${left}日</span>`;
  if (st === "soon" || st === "later") return `<span class="badge soon">${short(it.start)} 開幕</span>`;
  if (it.start && diff(it.start, TODAY) <= 6) return `<span class="badge new">NEW</span>`;
  return "";
}
function posterHTML(it, { withBadge = true } = {}) {
  const [bg, fg] = PALETTE[hash(it.title) % PALETTE.length];
  return `<div class="poster" ${it.img ? `data-img="${it.img}"` : ""}>
    ${withBadge ? badge(it) : ""}${S.favs.has(it.id) ? `<span class="fav-mark">♥</span>` : ""}
    <div class="typo" style="--bg:${bg};--fg:${fg}">
      <span class="t">${esc(it.title)}</span>
      <span class="v">${esc(it._v.name)}</span>
      <span class="d">${it.start ? short(it.start) + " — " : "— "}${short(it.end)}</span>
    </div></div>`;
}
function renderGrid() {
  const all = filtered();
  const hideNoImg = S.meta.mode === "private" && !S.showNoImg;
  const list = hideNoImg ? all.filter((it) => it.img) : all;
  const hidden = all.length - list.length;
  $("#grid").innerHTML = list.map((it) => `
    <button class="card" data-id="${it.id}">
      ${posterHTML(it)}
      <h3>${esc(it.title)}</h3>
      <p class="where">${esc(it._v.name)}</p>
      <p class="when">${it.start ? fmt(it.start).replace(/（.）/, "") + " – " : "〜"}${fmt(it.end).replace(/（.）/, "")}</p>
    </button>`).join("");
  $("#grid-empty").hidden = list.length > 0;
  $("#count").textContent = `${list.length}件の展覧会`;
  const nb = $("#noimg-toggle");
  nb.hidden = S.meta.mode !== "private";
  nb.setAttribute("aria-pressed", S.showNoImg);
  nb.textContent = S.showNoImg ? "画像のないものも表示中" : `画像のないもの ${hidden}件を表示`;
  hydrateImages($("#grid"));
}

// ---------- 描画: カレンダー ----------
const HOLIDAYS = new Set(); // 祝日は表示上の色分けのみ。必要ならここにISO日付を追加
function renderCal() {
  const { y, m, mode } = S.cal;
  $("#cal-title").textContent = `${y}年 ${m + 1}月`;
  $$("#cal-mode button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.v === mode));
  const list = filtered({ ignoreStatus: true });
  $("#count").textContent = `${list.length}件の展覧会`;
  mode === "month" ? renderMonth(list) : renderTimeline(list);
  renderDayPanel(list);
}
function renderMonth(list) {
  const { y, m } = S.cal;
  const first = new Date(Date.UTC(y, m, 1));
  const startIso = addDays(toISO(first), -first.getUTCDay());
  const lastIso = toISO(new Date(Date.UTC(y, m + 1, 0)));
  const weeks = Math.ceil((diff(startIso, lastIso) + 1) / 7);
  let html = WD.map((w, i) => `<div class="dow ${i === 0 ? "sun" : ""}">${w}</div>`).join("");
  for (let i = 0; i < weeks * 7; i++) {
    const iso = addDays(startIso, i);
    const d = toDate(iso);
    const opens = list.filter((it) => it.start === iso);
    const closes = list.filter((it) => it.end === iso);
    const on = list.filter((it) => (it.start || "0") <= iso && it.end >= iso).length;
    const evs = [...opens.map((it) => ["open", it]), ...closes.map((it) => ["close", it])];
    const MAX = 3;
    const cls = ["day", d.getUTCMonth() !== m && "out", d.getUTCDay() === 0 && "sun", HOLIDAYS.has(iso) && "hol",
      iso === TODAY && "today", iso === S.cal.day && "sel"].filter(Boolean).join(" ");
    html += `<button class="${cls}" data-day="${iso}">
      <span class="num"><b>${d.getUTCDate()}</b>${on ? `<span class="on">${on}件</span>` : ""}</span>
      ${evs.slice(0, MAX).map(([k, it]) => `<span class="ev ${k}" title="${esc(it.title)}">${k === "open" ? "▶" : "■"} ${esc(it.title)}</span>`).join("")}
      ${evs.length > MAX ? `<span class="ev more">ほか${evs.length - MAX}件</span>` : ""}
    </button>`;
  }
  $("#cal-body").innerHTML = `<div class="month">${html}</div>
    <p class="meta" style="margin-top:8px"><span class="tag open">▶ 開幕</span><span class="tag close">■ 最終日</span>　日付をクリックすると、その日に見られる展覧会を一覧できます。</p>`;
}
function renderTimeline(list) {
  const { y, m } = S.cal;
  const ms = toISO(new Date(Date.UTC(y, m, 1)));
  const me = toISO(new Date(Date.UTC(y, m + 1, 0)));
  const days = diff(ms, me) + 1;
  const rows = list.filter((it) => (it.start || TODAY) <= me && it.end >= ms)
    .sort((a, b) => (a.start || "").localeCompare(b.start || "") || a.end.localeCompare(b.end));
  const pct = (iso) => (diff(ms, iso) / days) * 100;
  let scale = "";
  for (let i = 0; i < days; i++) {
    const iso = addDays(ms, i);
    const wd = toDate(iso).getUTCDay();
    scale += `<span class="${wd === 0 || wd === 6 ? "we" : ""}">${i % 2 === 0 || days <= 16 ? i + 1 : ""}</span>`;
  }
  const todayLine = TODAY >= ms && TODAY <= me ? `<div class="tl-today" style="left:calc(var(--label) + (100% - var(--label)) * ${(pct(TODAY) + 0.5 / days * 100) / 100})"></div>` : "";
  $("#cal-body").innerHTML = `<div class="tl">${todayLine}
    <div class="tl-scale" style="grid-template-columns:repeat(${days},1fr)">${scale}</div>
    ${rows.map((it) => {
      const s = it.start || TODAY;
      const a = s < ms ? ms : s, b = it.end > me ? me : it.end;
      const st = statusOf(it);
      const cls = ["tl-bar", s < ms && "cont-l", it.end > me && "cont-r", st === "ending" && "ending", (st === "soon" || st === "later") && "upcoming"].filter(Boolean).join(" ");
      return `<button class="tl-row" data-id="${it.id}">
        <span class="tl-label"><b>${esc(it.title)}</b><small>${esc(it._v.name)}・${period(it)}</small></span>
        <span class="tl-track"><span class="${cls}" style="left:${pct(a)}%;width:${((diff(a, b) + 1) / days) * 100}%"></span></span>
      </button>`;
    }).join("") || `<p class="empty">この月に会期のある展覧会はありません。</p>`}
  </div>`;
}
function renderDayPanel(list) {
  const p = $("#day-panel");
  const iso = S.cal.day;
  if (!iso || S.cal.mode !== "month") { p.hidden = true; return; }
  const on = list.filter((it) => (it.start || "0") <= iso && it.end >= iso)
    .sort((a, b) => (b.start === iso) - (a.start === iso) || (b.end === iso) - (a.end === iso) || a.end.localeCompare(b.end));
  p.hidden = false;
  p.innerHTML = `<h3>${fmt(iso, true)}に見られる展覧会　<small class="meta">${on.length}件</small></h3>
    <div class="mini-list">${on.map((it) => `
      <button class="mini" data-id="${it.id}">${posterHTML(it, { withBadge: false })}
        <span><b>${it.start === iso ? `<span class="tag open">開幕</span>` : ""}${it.end === iso ? `<span class="tag close">最終日</span>` : ""}${esc(it.title)}</b>
        <small>${esc(it._v.name)}・${period(it)}</small></span></button>`).join("")}</div>`;
  hydrateImages(p);
}

// ---------- 描画: 会場 ----------
function renderVenues() {
  const groups = {};
  for (const v of Object.values(S.venues)) (groups[v.area] ||= []).push(v);
  const cur = (id) => S.items.filter((it) => it.venue_id === id && it.end >= TODAY).length;
  const total = Object.values(S.venues);
  const ng = total.filter((v) => v.ok === false || (!v.manual && cur(v.id) === 0)).length;
  $("#count").textContent = `${total.length}会場（うち取得できなかった／0件の会場 ${ng}）`;
  const src = (S.sources || []).map((s) => `<li>${esc(s.name)}：${s.ok === false ? `<span class="st ng" title="${esc(s.error || "")}">⚠ 取得失敗</span>` : `${s.count ?? 0}件`}</li>`).join("");
  $("#venues").innerHTML = `<p class="venues-note">● は自動取得できた会場、⚠ は取得に失敗した会場（前回の結果や初期データを表示）、0件 は展覧会を見つけられなかった会場です。
    うまく取れない会場は <code>config/venues.yaml</code> の設定を見直すか、<code>config/manual.yaml</code> に手で追加してください。</p>
    ${src ? `<ul class="venues-note">${src}</ul>` : ""}` + Object.entries(groups).sort(([a], [b]) => byArea(a, b)).map(([area, vs]) => `
    <section class="area-block"><h3>${esc(area)}</h3>
    ${vs.sort((a, b) => a.name.localeCompare(b.name, "ja")).map((v) => {
      const n = cur(v.id);
      const st = v.ok === false ? `<span class="st ng" title="${esc(v.error || "")}">⚠ ${v.stale ? "前回の結果" : "取得失敗"}</span>`
        : n === 0 && !v.manual ? `<span class="st ng" title="展覧会が見つかりませんでした。venues.yaml の設定を確認してください。">0件</span>` : `<span class="st ok">●</span>`;
      return `<div class="venue-row">
        <span><button data-venue="${v.id}">${esc(v.name)}</button><span class="k">${KIND[v.kind] || ""}</span></span>
        <span class="cnt">${n}件 ${st}</span>
        ${v.list_url || v.url ? `<a href="${esc(v.list_url || v.url)}" target="_blank" rel="noopener">公式 ↗</a>` : "<span></span>"}
      </div>`;
    }).join("")}</section>`).join("");
}

// ---------- 詳細 ----------
function openDetail(id) {
  const it = S.items.find((x) => x.id === id);
  if (!it) return;
  const st = statusOf(it);
  const left = diff(TODAY, it.end);
  const note = st === "ending" || st === "now" ? (left === 0 ? "本日最終日" : `会期終了まであと${left}日`)
    : `開幕まであと${diff(TODAY, it.start)}日`;
  const map = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(it._v.name)}`;
  const fav = S.favs.has(it.id);
  const dlg = $("#detail");
  dlg.innerHTML = `<button class="close-x" aria-label="閉じる">×</button>
    <div class="detail-inner">${posterHTML(it, { withBadge: false })}
    <div class="detail-body">
      <h2>${esc(it.title)}</h2>
      <p class="venue">${esc(it._v.name)}<small>${esc(it._v.area)}</small></p>
      <p class="dates">${it.start ? fmt(it.start, true) + " –<br>" : ""}${fmt(it.end, true)}${it.start ? "" : " まで"}</p>
      <p class="left">${note}</p>
      ${it.description ? `<p class="desc">${esc(it.description)}</p>` : ""}
      <div class="actions">
        ${(it.homepage || it.url || it._v.list_url || it._v.url) ? `<a class="primary" href="${esc(it.homepage || it.url || it._v.list_url || it._v.url)}" target="_blank" rel="noopener">公式ページ ↗</a>` : ""}
        <a href="${map}" target="_blank" rel="noopener">地図 ↗</a>
        <button class="fav" aria-pressed="${fav}">${fav ? "♥ 行きたい" : "♡ 行きたい"}</button>
        <button class="ics" data-kind="last">最終日をカレンダーへ</button>
      </div>
    </div></div>`;
  hydrateImages(dlg);
  $(".close-x", dlg).onclick = () => dlg.close();
  $(".fav", dlg).onclick = (e) => {
    S.favs.has(it.id) ? S.favs.delete(it.id) : S.favs.add(it.id);
    store.set("tep:fav", [...S.favs]);
    const on = S.favs.has(it.id);
    e.currentTarget.setAttribute("aria-pressed", on);
    e.currentTarget.textContent = on ? "♥ 行きたい" : "♡ 行きたい";
    render();
  };
  $(".ics", dlg).onclick = () => downloadICS(it);
  dlg.showModal();
}
function downloadICS(it) {
  const e = (s) => String(s).replace(/([,;\\])/g, "\\$1").replace(/\n/g, "\\n");
  const d = (iso) => iso.replaceAll("-", "");
  const stamp = new Date().toISOString().replace(/[-:]/g, "").slice(0, 15) + "Z";
  const ics = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//tokyo-exhibitions//JA", "BEGIN:VEVENT",
    `UID:${it.id}-last@tokyo-exhibitions`, `DTSTAMP:${stamp}`,
    `DTSTART;VALUE=DATE:${d(it.end)}`, `DTEND;VALUE=DATE:${d(addDays(it.end, 1))}`,
    `SUMMARY:${e("最終日：" + it.title)}`, `LOCATION:${e(it._v.name)}`,
    it.url ? `URL:${e(it.url)}` : "", `DESCRIPTION:${e(`${it.start ? fmt(it.start, true) + "〜" : ""}${fmt(it.end, true)}\n${it.url || ""}`)}`,
    "BEGIN:VALARM", "TRIGGER:-P7D", "ACTION:DISPLAY", `DESCRIPTION:${e("あと1週間：" + it.title)}`, "END:VALARM",
    "END:VEVENT", "END:VCALENDAR"].filter(Boolean).join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([ics], { type: "text/calendar" }));
  a.download = `${it.title.slice(0, 40)}.ics`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

// ---------- UI ----------
function renderAreas() {
  const counts = {};
  for (const it of filtered({ ignoreStatus: false })) counts[it._v.area] = (counts[it._v.area] || 0) + 1;
  const all = [...new Set(S.items.filter((it) => it.end >= TODAY).map((it) => it._v.area))].sort(byArea);
  $("#areas").innerHTML = all.map((a) => `<button class="chip" data-area="${esc(a)}" aria-pressed="${S.f.areas.has(a)}">${esc(a)}<span class="n">${counts[a] || 0}</span></button>`).join("");
}
function render() {
  $$("#status button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.v === S.f.status));
  $("#fav-toggle").setAttribute("aria-pressed", S.f.fav);
  $("#status").hidden = S.view === "cal";
  $("#sort").hidden = S.view !== "grid";
  const v = S.f.venue && S.venues[S.f.venue];
  $("#venue-chip").innerHTML = v ? `<span class="venue-filter">会場：${esc(v.name)}<button aria-label="会場の絞り込みを解除">×</button></span>` : "";
  renderAreas();
  if (S.view === "grid") renderGrid();
  if (S.view === "cal") renderCal();
  if (S.view === "venues") renderVenues();
}
function setView(v) {
  S.view = v;
  $$(".tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.view === v));
  $("#view-grid").hidden = v !== "grid";
  $("#view-cal").hidden = v !== "cal";
  $("#view-venues").hidden = v !== "venues";
  $("#toolbar").hidden = v === "venues";
  history.replaceState(null, "", "#" + v);
  render();
}
function bindUI() {
  $$(".tabs button").forEach((b) => b.onclick = () => setView(b.dataset.view));
  let t;
  $("#q").oninput = (e) => { clearTimeout(t); t = setTimeout(() => { S.f.q = e.target.value.trim(); render(); }, 150); };
  $("#status").onclick = (e) => { const b = e.target.closest("button"); if (b) { S.f.status = b.dataset.v; render(); } };
  $("#kind").onchange = (e) => { S.f.kind = e.target.value; render(); };
  $("#sort").onchange = (e) => { S.sort = e.target.value; render(); };
  $("#fav-toggle").onclick = () => { S.f.fav = !S.f.fav; render(); };
  $("#noimg-toggle").onclick = () => { S.showNoImg = !S.showNoImg; store.set("tep:noimg", S.showNoImg); render(); };
  $("#areas").onclick = (e) => {
    const b = e.target.closest("[data-area]"); if (!b) return;
    const a = b.dataset.area; S.f.areas.has(a) ? S.f.areas.delete(a) : S.f.areas.add(a); render();
  };
  $("#venue-chip").onclick = (e) => { if (e.target.closest("button")) { S.f.venue = null; render(); } };
  document.addEventListener("click", (e) => {
    const c = e.target.closest("[data-id]");
    if (c && !e.target.closest("#detail")) return openDetail(c.dataset.id);
    const d = e.target.closest("[data-day]");
    if (d) { S.cal.day = S.cal.day === d.dataset.day ? null : d.dataset.day; renderCal(); if (S.cal.day) $("#day-panel").scrollIntoView({ behavior: "smooth", block: "nearest" }); return; }
    const v = e.target.closest("[data-venue]");
    if (v) { S.f.venue = v.dataset.venue; S.f.status = "all"; setView("grid"); window.scrollTo(0, 0); }
  });
  const move = (n) => { const d = new Date(Date.UTC(S.cal.y, S.cal.m + n, 1)); S.cal.y = d.getUTCFullYear(); S.cal.m = d.getUTCMonth(); S.cal.day = null; renderCal(); };
  $("#prev").onclick = () => move(-1);
  $("#next").onclick = () => move(1);
  $("#today-btn").onclick = () => { const t = toDate(TODAY); S.cal.y = t.getUTCFullYear(); S.cal.m = t.getUTCMonth(); S.cal.day = TODAY; renderCal(); };
  $("#cal-mode").onclick = (e) => { const b = e.target.closest("button"); if (b) { S.cal.mode = b.dataset.v; renderCal(); } };
  $("#detail").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });
  $("#logout").onclick = () => { store.del(keyStoreName()); location.reload(); };
}

boot();
