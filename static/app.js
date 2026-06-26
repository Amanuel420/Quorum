/* =========================================================================
   Quorum — frontend logic (plain JS, no framework)
   Talks to the FastAPI backend with fetch() and renders three tabs:
     • Feed   — trades from members you follow (social posts)
     • People — discover/search/follow members (profile cards)
     • News   — watchlist + AI-rated company news
   ========================================================================= */

// ---- tiny fetch helper ----------------------------------------------------
async function api(path, options) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

// ---- shared UI helpers ----------------------------------------------------

// Deterministic avatar color so a given person always looks the same.
const AVATAR_COLORS = ["#5b5bd6", "#0ea5e9", "#16a34a", "#db2777", "#ea580c", "#7c3aed", "#0891b2"];
function colorFor(name) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) % AVATAR_COLORS.length;
  return AVATAR_COLORS[h];
}
function initials(name) {
  const parts = name.trim().split(/\s+/);
  return ((parts[0]?.[0] || "") + (parts[parts.length - 1]?.[0] || "")).toUpperCase() || "?";
}
// Avatar = colored initials, with the official photo layered on top when we
// have one. If the photo 404s/fails, onerror removes it and the initials show.
function avatarHTML(name, cls = "", photo = "") {
  const img = photo
    ? `<img class="avatar-img" src="${photo}" alt="${name}" loading="lazy" onerror="this.remove()" />`
    : "";
  return `<div class="avatar ${cls}" style="background:${colorFor(name)}">${initials(name)}${img}</div>`;
}

// Estimated-return badge (green up / red down / grey n/a).
function returnBadge(pct) {
  if (pct === null || pct === undefined) return `<span class="ret flat">est. —</span>`;
  const cls = pct > 0 ? "up" : pct < 0 ? "down" : "flat";
  const sign = pct > 0 ? "+" : "";
  return `<span class="ret ${cls}" title="Estimated price change since the trade date">${sign}${pct}%</span>`;
}

// Party affiliation pill (blue Dem / red Rep / grey Ind). Empty if unknown.
function partyBadge(party) {
  if (!party) return "";
  const p = party.toLowerCase();
  const cls = p.startsWith("dem") ? "dem" : p.startsWith("rep") ? "rep" : "ind";
  const label = p.startsWith("dem") ? "Democrat" : p.startsWith("rep") ? "Republican" : "Independent";
  return `<span class="party ${cls}">${label}</span>`;
}

// "3d ago" style relative time from a Date object.
function relTime(date) {
  if (!date || isNaN(date)) return "";
  const s = (Date.now() - date.getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  if (s < 2592000) return Math.floor(s / 86400) + "d ago";
  return date.toLocaleDateString();
}

function spinner() { return '<div class="spinner"></div>'; }
// Banner shown when the API serves sample data (live feed temporarily down).
function demoBanner(note) { return `<div class="demo-banner">⚠️ ${note}</div>`; }
function emptyState(emoji, text) { return `<div class="empty"><span class="big">${emoji}</span>${text}</div>`; }

// In-memory state so following someone updates the UI instantly.
const state = { profiles: [], profilesLoaded: false, feedDirty: true, feedTrades: [], feedDemo: "" };

// ========================= TAB SWITCHING ==================================
const tabButtons = document.querySelectorAll(".tab-btn");
const panels = document.querySelectorAll(".tab-panel");

const VALID_TABS = ["feed", "people", "news"];
function showTab(tab) {
  if (!VALID_TABS.includes(tab)) tab = "feed";
  tabButtons.forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  panels.forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  if (location.hash !== `#${tab}`) location.hash = tab; // deep-linkable tabs
  // Lazy-load each tab's data the first time (and feed whenever it's dirty).
  if (tab === "feed" && state.feedDirty) loadFeed();
  if (tab === "people" && !state.profilesLoaded) loadProfiles();
  if (tab === "news") { loadWatchlist(); }
}
tabButtons.forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

// ====================== FOLLOW / UNFOLLOW =================================
async function toggleFollow(name, follow) {
  if (follow) {
    await api("/api/congress/members", { method: "POST", body: JSON.stringify({ name }) });
  } else {
    await api(`/api/congress/members/${encodeURIComponent(name)}`, { method: "DELETE" });
  }
  // Update local state so the buttons/lists re-render without a full reload.
  const p = state.profiles.find((x) => x.name === name);
  if (p) p.is_following = follow;
  state.feedDirty = true; // feed must refresh next time it's shown
  renderPeople();
}

function followButton(p) {
  if (p.is_following) {
    // Followed: shows "Following", swaps to "Unfollow" on hover (see CSS).
    return `<button class="btn btn-following btn-sm" data-follow="0" data-name="${encodeURIComponent(p.name)}"><span class="lbl-following">Following</span><span class="lbl-unfollow">Unfollow</span></button>`;
  }
  return `<button class="btn btn-primary btn-sm" data-follow="1" data-name="${encodeURIComponent(p.name)}">Follow</button>`;
}

// Event delegation: any follow button click anywhere in People.
document.getElementById("tab-people").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-follow]");
  if (!btn) return;
  toggleFollow(decodeURIComponent(btn.dataset.name), btn.dataset.follow === "1").catch((err) => alert(err.message));
});

// Same for the Feed: unfollowing a member drops their posts immediately
// (re-rendered from memory, so no extra API/quota cost).
document.getElementById("tab-feed").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-follow]");
  if (!btn) return;
  const name = decodeURIComponent(btn.dataset.name);
  toggleFollow(name, btn.dataset.follow === "1")
    .then(() => {
      state.feedTrades = state.feedTrades.filter((t) => t.name !== name);
      renderFeed();
    })
    .catch((err) => alert(err.message));
});

// ========================== PEOPLE TAB ====================================
const suggestedEl = document.getElementById("suggested-list");
const peopleEl = document.getElementById("people-list");
const peopleTitle = document.getElementById("all-people-title");
const searchEl = document.getElementById("people-search");

function profileCard(p) {
  const meta = [p.chamber, p.state].filter(Boolean).join(" · ") || "Congress";
  const tickers = p.top_tickers.length
    ? `<div class="pills">${p.top_tickers.map((t) => `<span class="pill">${t}</span>`).join("")}</div>`
    : `<span class="muted">No ticker data</span>`;
  return `
    <div class="card profile">
      <div class="profile-top">
        ${avatarHTML(p.name, "", p.photo)}
        <div class="profile-id">
          <div class="name">${p.name} ${partyBadge(p.party)}</div>
          <div class="meta">${meta}</div>
        </div>
        <div style="margin-left:auto">${followButton(p)}</div>
      </div>
      <div class="stats">
        <div class="stat"><div class="num">${p.trade_count}</div><div class="lbl">trades</div></div>
        <div class="stat"><div class="num">${returnBadge(p.est_performance)}</div><div class="lbl">est. perf</div></div>
      </div>
      ${tickers}
    </div>`;
}

function renderPeople() {
  // Suggested = people you're not following yet, most active first (top 6).
  const suggested = state.profiles.filter((p) => !p.is_following).slice(0, 6);
  const banner = state.profilesDemo ? demoBanner(state.profilesDemo) : "";
  suggestedEl.innerHTML = banner + (suggested.length
    ? `<div class="profile-grid">${suggested.map(profileCard).join("")}</div>`
    : emptyState("🎉", "You're following all the active traders we can see."));

  // "All traders" respects the search box.
  const q = searchEl.value.toLowerCase().trim();
  const filtered = q ? state.profiles.filter((p) => p.name.toLowerCase().includes(q)) : state.profiles;
  peopleTitle.textContent = q ? `Results for "${searchEl.value.trim()}"` : "All traders";
  peopleEl.innerHTML = filtered.length
    ? `<div class="profile-grid">${filtered.map(profileCard).join("")}</div>`
    : emptyState("🔍", "No members match your search in the current feed.");
}

async function loadProfiles() {
  suggestedEl.innerHTML = spinner();
  peopleEl.innerHTML = "";
  try {
    const data = await api("/api/congress/profiles");
    state.profiles = data.profiles;
    state.profilesLoaded = true;
    state.profilesDemo = data.demo ? data.note : "";
    renderPeople();
  } catch (err) {
    suggestedEl.innerHTML = `<div class="status error">${err.message}</div>`;
  }
}

// Search filters the already-loaded profiles instantly (no extra API calls).
searchEl.addEventListener("input", () => { if (state.profilesLoaded) renderPeople(); });
document.getElementById("refresh-people").addEventListener("click", loadProfiles);

// =========================== FEED TAB =====================================
const feedListEl = document.getElementById("feed-list");
const feedStatusEl = document.getElementById("feed-status");

function feedPost(t) {
  const action = (t.transactionType || "").toLowerCase();
  const isBuy = action.includes("purchase") || action.includes("buy");
  const tag = `<span class="tag ${isBuy ? "buy" : "sell"}">${isBuy ? "BUY" : "SELL"}</span>`;
  const when = relTime(new Date(t.transactionDate));
  return `
    <div class="card post">
      ${avatarHTML(t.name, "sm", t.photo)}
      <div class="post-body">
        <div class="post-head">
          <span class="name">${t.name}</span>
          ${partyBadge(t.party)}
          <span class="muted">${[t.chamber, t.state].filter(Boolean).join(" · ")}</span>
          <span class="when">${when}</span>
          <span class="post-follow">${followButton({ name: t.name, is_following: true })}</span>
        </div>
        <div class="post-line">
          ${tag} <span class="post-ticker">${t.ticker || t.asset || "—"}</span> · ${t.amount || ""}
        </div>
        <div class="post-foot">
          ${returnBadge(t.est_return)}
          <span class="muted">since ${new Date(t.transactionDate).toLocaleDateString()}</span>
        </div>
      </div>
    </div>`;
}

// Re-render the feed from already-loaded trades (no API call — saves quota).
function renderFeed() {
  const banner = state.feedDemo ? demoBanner(state.feedDemo) : "";
  if (!state.feedTrades.length) {
    feedListEl.innerHTML = banner + emptyState("📭", "No trades from people you follow. Follow more members in the People tab.");
  } else {
    feedListEl.innerHTML = banner + state.feedTrades.map(feedPost).join("");
  }
}

async function loadFeed() {
  feedStatusEl.textContent = "";
  feedListEl.innerHTML = spinner();
  try {
    const data = await api("/api/congress/feed");
    state.feedDirty = false;
    state.feedTrades = data.trades;
    state.feedDemo = data.demo ? data.note : "";
    if (data.trades.length === 0) {
      const banner = data.demo ? demoBanner(data.note) : "";
      feedListEl.innerHTML = banner + emptyState("📭", data.note || "No trades yet. Follow people in the People tab.");
    } else {
      renderFeed();
    }
    if (data.errors && data.errors.length) {
      feedStatusEl.className = "status error";
      feedStatusEl.textContent = data.errors.join(" | ");
    }
  } catch (err) {
    feedListEl.innerHTML = `<div class="status error">${err.message}</div>`;
  }
}

// =========================== NEWS TAB =====================================
const watchlistEl = document.getElementById("watchlist");
const newsListEl = document.getElementById("news-list");
const newsStatusEl = document.getElementById("news-status");

function renderWatchlist(tickers) {
  watchlistEl.innerHTML = tickers.length
    ? tickers.map((t) => `<li>${t}<button title="Remove ${t}" data-remove="${t}">×</button></li>`).join("")
    : '<li style="background:transparent;color:var(--ink-faint);padding-left:0">No tickers yet — add one above.</li>';
}
watchlistEl.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-remove]");
  if (!btn) return;
  const data = await api(`/api/watchlist/${encodeURIComponent(btn.dataset.remove)}`, { method: "DELETE" });
  renderWatchlist(data.tickers);
});

async function loadWatchlist() {
  const data = await api("/api/watchlist");
  renderWatchlist(data.tickers);
}

document.getElementById("add-ticker-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = document.getElementById("ticker-input");
  const ticker = input.value.trim();
  if (!ticker) return;
  input.value = "";
  try {
    const data = await api("/api/watchlist", { method: "POST", body: JSON.stringify({ ticker }) });
    renderWatchlist(data.tickers);
  } catch (err) { alert(err.message); }
});

function newsItem(item) {
  const when = item.datetime ? new Date(item.datetime * 1000).toLocaleString() : "";
  return `
    <div class="card news-item imp-${item.importance}">
      <div class="imp-rail"></div>
      <div class="news-body">
        <div class="news-top">
          <span class="badge ${item.importance}">${item.importance}</span>
          <span class="pill">${item.ticker}</span>
        </div>
        <a href="${item.url}" target="_blank" rel="noopener">${item.headline}</a>
        <p class="news-reason">${item.reason}</p>
        <p class="news-meta">${item.source} · ${when}</p>
      </div>
    </div>`;
}

async function loadNews() {
  newsStatusEl.className = "status";
  newsStatusEl.textContent = "Fetching and rating news… (a few seconds)";
  newsListEl.innerHTML = spinner();
  try {
    const data = await api("/api/news");
    newsListEl.innerHTML = data.items.length
      ? data.items.map(newsItem).join("")
      : emptyState("📰", "No news yet. Add tickers above, then Refresh.");
    if (data.errors && data.errors.length) {
      newsStatusEl.className = "status error";
      newsStatusEl.textContent = data.errors.join(" | ");
    } else {
      newsStatusEl.textContent = `Showing ${data.items.length} item(s).`;
    }
  } catch (err) {
    newsStatusEl.className = "status error";
    newsStatusEl.textContent = err.message;
  }
}
document.getElementById("refresh-news").addEventListener("click", loadNews);

// ========================= START THE APP ==================================
// Open the tab named in the URL hash (e.g. /#people), defaulting to the feed.
showTab((location.hash || "#feed").slice(1));
