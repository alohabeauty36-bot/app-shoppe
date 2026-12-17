// App Shoppe - ghi lại thao tác đăng sản phẩm trên Kênh Người Bán.
// Chạy trên banhang.shopee.vn. Khi đang ghi: lưu các ô bạn nhập, nút bạn bấm,
// và hiện bảng nhỏ góc phải để bạn gán "ô này là Tên sản phẩm / Giá / ...".
(() => {
  if (window.__appShoppeRecorder) return;
  window.__appShoppeRecorder = true;

  const KEY = "appShoppe";
  const FIELD_SEL =
    'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=file]),' +
    ' textarea, select, [contenteditable="true"], [contenteditable=""]';
  const CLICK_SEL = 'button, [role=button], a, [role=option], [role=menuitem], [role=tab], li, label';

  const TAGS = [
    ["name", "Tên sản phẩm"],
    ["description", "Mô tả sản phẩm"],
    ["images", "Ảnh sản phẩm"],
    ["category", "Ngành hàng"],
    ["price", "Giá"],
    ["stock", "Kho hàng"],
    ["weight", "Cân nặng"],
    ["dim_rong", "Kích thước - Rộng"],
    ["dim_dai", "Kích thước - Dài"],
    ["dim_cao", "Kích thước - Cao"],
    ["sku", "SKU sản phẩm"],
    ["save_show", "Nút Lưu & Hiển thị"],
    ["save_hide", "Nút Lưu & Ẩn"],
  ];
  const TAG_LABEL = Object.fromEntries(TAGS);
  const MAIN_TAGS = ["name", "description", "images", "category", "price", "stock", "weight",
    "dim_rong", "dim_dai", "dim_cao", "save_show"];
  const GUESS = [
    [/^tên sản phẩm/, "name"],
    [/^mô tả( sản phẩm)?$/, "description"],
    [/^(hình )?ảnh sản phẩm/, "images"],
    [/^ngành hàng/, "category"],
    [/^giá( bán)?$/, "price"],
    [/^kho( hàng)?$/, "stock"],
    [/^cân nặng/, "weight"],
    [/^(mã )?sku/, "sku"],
  ];
  const SAVE_SHOW = /^lưu\s*(&|và)\s*hiển thị$/i;
  const SAVE_HIDE = /^lưu\s*(&|và)\s*ẩn$/i;
  const PRIVATE_URL = /signin|login|account|otp|verify|password/i;

  let state = { recording: false, session: null };
  let current = null; // phần tử đang được chọn để gán nhãn
  let lastUrl = location.href;
  const inputTimers = new WeakMap();

  // ------------------------------------------------------------ tiện ích
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const cleanLabel = (s) => {
    let t = norm((s || "").split("\n").map(norm).filter(Boolean)[0] || "");
    t = t.replace(/^[*\s]+/, "").replace(/[\s*:]+$/, "").replace(/\s*\d+\s*\/\s*\d+$/, "").trim();
    return t;
  };
  const hasWords = (t) => /[a-zà-ỹđ]{2,}/i.test(t || "");
  const isField = (el) => el && el.matches && el.matches(FIELD_SEL);
  const isFile = (el) => el && el.matches && el.matches("input[type=file]");
  const isPrivatePage = () => PRIVATE_URL.test(location.pathname);
  const send = (msg) => { try { return chrome.runtime.sendMessage(msg); } catch (e) { return Promise.resolve(); } };

  function labelFor(el) {
    // Tìm chữ nhãn gần nhất đứng TRƯỚC ô nhập, đi dần ra các khối cha.
    let child = el;
    for (let depth = 0; depth < 7 && child && child.parentElement && child !== document.body; depth++) {
      const parent = child.parentElement;
      const kids = [...parent.children];
      const idx = kids.indexOf(child);
      for (let i = idx - 1; i >= 0; i--) {
        const k = kids[i];
        if (k.matches(FIELD_SEL) || k.querySelector(FIELD_SEL)) continue;
        const t = cleanLabel(k.innerText);
        if (t && t.length <= 150 && hasWords(t)) return t;
      }
      child = parent;
    }
    return cleanLabel(el.getAttribute("aria-label") || el.getAttribute("placeholder") || "");
  }

  function groupInfo(el) {
    // Các ô nhập cùng khối với ô này (vd 3 ô Rộng/Dài/Cao).
    let node = el.parentElement;
    for (let depth = 0; depth < 4 && node && node !== document.body; depth++, node = node.parentElement) {
      const fields = [...node.querySelectorAll(FIELD_SEL)];
      if (fields.length > 1 && fields.length <= 4) return { index: fields.indexOf(el), size: fields.length, fields };
      if (fields.length > 4) break;
    }
    return { index: 0, size: 1, fields: [el] };
  }

  function uniq(sel) {
    try { return document.querySelectorAll(sel).length === 1; } catch (e) { return false; }
  }
  const quote = (v) => v.replace(/\\/g, "\\\\").replace(/"/g, '\\"');

  // Shopee gắn mã cố định cho từng ô của form (vd data-product-edit-field-unique-id="price").
  const FIELD_ID_ATTR = "data-product-edit-field-unique-id";
  const FIELD_ID_TAGS = {
    name: "name", description: "description", price: "price", stock: "stock", weight: "weight",
    parentSku: "sku", "dimension.width": "dim_rong", "dimension.length": "dim_dai",
    "dimension.height": "dim_cao", images: "images", category: "category",
    promotionImages: "", video: "",  // ảnh bìa, video: không phải ô Ảnh sản phẩm
  };
  function fieldIdOf(el) {
    const box = el.closest && el.closest(`[${FIELD_ID_ATTR}]`);
    return box ? box.getAttribute(FIELD_ID_ATTR) : "";
  }

  function selectorFor(el) {
    const tag = el.tagName.toLowerCase();
    const fid = fieldIdOf(el);
    if (fid) {
      const inner = isFile(el) ? 'input[type="file"]' : el.classList.contains("ql-editor") ? ".ql-editor" : tag;
      const box = `[${FIELD_ID_ATTR}="${quote(fid)}"]`;
      for (const sel of [`${box} ${inner}`, box]) {
        if (uniq(sel) && (sel !== box || document.querySelector(box) === el)) return { selector: sel, stable: true };
      }
    }
    if (el.id && !/\d{4,}|[0-9a-f]{8,}|^\d/i.test(el.id) && uniq("#" + CSS.escape(el.id))) {
      return { selector: "#" + CSS.escape(el.id), stable: true };
    }
    for (const attr of ["name", "data-testid", "data-test", "data-qa", "data-cy", "aria-label", "placeholder"]) {
      const v = el.getAttribute(attr);
      if (v && v.length <= 120) {
        const sel = `${tag}[${attr}="${quote(v)}"]`;
        if (uniq(sel)) return { selector: sel, stable: true };
      }
    }
    if (isFile(el)) {
      const acc = el.getAttribute("accept");
      if (acc) {
        const sel = `input[type="file"][accept="${quote(acc)}"]`;
        if (uniq(sel)) return { selector: sel, stable: true };
      }
    }
    const parts = [];
    let n = el;
    while (n && n.nodeType === 1 && n !== document.body && parts.length < 10) {
      if (n.id && !/\d{4,}|[0-9a-f]{8,}|^\d/i.test(n.id)) { parts.unshift("#" + CSS.escape(n.id)); break; }
      let p = n.tagName.toLowerCase();
      const parent = n.parentElement;
      if (parent) {
        const same = [...parent.children].filter((c) => c.tagName === n.tagName);
        if (same.length > 1) p += `:nth-of-type(${same.indexOf(n) + 1})`;
      }
      parts.unshift(p);
      n = parent;
    }
    return { selector: parts.join(" > "), stable: false };
  }

  function describe(el) {
    const sel = selectorFor(el);
    const g = isField(el) ? groupInfo(el) : { index: 0, size: 1 };
    return {
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute("type") || "",
      id: el.id || "",
      name: el.getAttribute("name") || "",
      placeholder: el.getAttribute("placeholder") || "",
      aria: el.getAttribute("aria-label") || "",
      accept: el.getAttribute("accept") || "",
      multiple: el.hasAttribute("multiple"),
      contenteditable: !!el.isContentEditable,
      classes: [...el.classList].slice(0, 8),
      text: isField(el) || isFile(el) ? "" : norm(el.innerText).slice(0, 100),
      label: isFile(el) || isField(el) ? labelFor(el) : labelFor(el),
      group_index: g.index,
      group_size: g.size,
      selector: sel.selector,
      stable: sel.stable,
      url: location.href,
      url_path: location.pathname,
    };
  }

  function valueOf(el) {
    if (isPrivatePage() || (el.getAttribute("type") || "").toLowerCase() === "password") return "***";
    const v = el.isContentEditable ? el.innerText : el.value;
    return (v || "").slice(0, 300);
  }

  function guessTag(el, desc) {
    const fid = fieldIdOf(el);
    if (fid && fid in FIELD_ID_TAGS) return FIELD_ID_TAGS[fid] || null;
    if (isFile(el)) {
      const acc = (el.getAttribute("accept") || "").toLowerCase();
      if (!acc || acc.includes("image") || acc.includes(".jpg") || acc.includes(".png")) {
        if (/video/i.test(acc)) return null;
        return "images";
      }
      return null;
    }
    const label = (desc.label || "").toLowerCase();
    if (/^kích thước/.test(label) && desc.group_size >= 3) {
      const ph = (desc.placeholder || "").trim().toLowerCase();
      if (/^(r|rộng|w)\b/.test(ph)) return "dim_rong";
      if (/^(d|dài|l)\b/.test(ph)) return "dim_dai";
      if (/^(c|cao|h)\b/.test(ph)) return "dim_cao";
      return ["dim_rong", "dim_dai", "dim_cao"][desc.group_index] || null;
    }
    if (!isField(el)) {
      const t = norm(desc.text);
      if (SAVE_SHOW.test(t)) return "save_show";
      if (SAVE_HIDE.test(t)) return "save_hide";
      if (/^ngành hàng/.test(label) || /^chọn ngành hàng/i.test(t)) return "category";
      return null;
    }
    for (const [re, tag] of GUESS) if (re.test(label)) return tag;
    return null;
  }

  // ------------------------------------------------------------ ghi bước
  function step(type, el, extra) {
    if (!state.recording || isPrivatePage()) return;
    const s = { t: Date.now(), type, url: location.href, ...extra };
    if (el) s.el = describe(el);
    send({ cmd: "step", step: s });
    return s;
  }

  function autoTag(el) {
    if (!state.recording || !state.session || isPrivatePage()) return;
    const desc = describe(el);
    const tag = guessTag(el, desc);
    if (!tag) return;
    const existing = state.session.tags[tag];
    if (existing && !existing.auto) return; // người dùng đã tự gán
    if (existing && existing.selector === desc.selector) return;
    if (existing && existing.auto && ["images", "save_show", "save_hide", "category"].includes(tag)) return;
    send({ cmd: "tag", key: tag, desc: { ...desc, auto: true } });
  }

  function onFocus(e) {
    const el = e.target;
    if (!state.recording || insidePanel(el)) return;
    if (isField(el)) {
      current = el;
      step("focus", el);
      autoTag(el);
      renderPanel();
    }
  }

  function onInput(e) {
    const el = e.target;
    if (!state.recording || insidePanel(el) || !isField(el)) return;
    clearTimeout(inputTimers.get(el));
    inputTimers.set(el, setTimeout(() => step("input", el, { value: valueOf(el) }), 700));
  }

  function onChange(e) {
    const el = e.target;
    if (!state.recording || insidePanel(el)) return;
    if (isFile(el)) {
      const files = [...(el.files || [])].map((f) => ({ name: f.name, size: f.size, type: f.type }));
      step("upload", el, { files });
      current = el;
      autoTag(el);
      renderPanel();
    } else if (isField(el)) {
      clearTimeout(inputTimers.get(el));
      step("change", el, { value: valueOf(el) });
    }
  }

  function onClick(e) {
    if (!state.recording || insidePanel(e.target)) return;
    const el = (e.target.closest && e.target.closest(CLICK_SEL)) || e.target;
    if (!el || el === document.body || isField(el)) return;
    const s = step("click", el);
    if (s && s.el && s.el.text) {
      current = el;
      autoTag(el);
      renderPanel();
    }
  }

  function watchUrl() {
    if (location.href !== lastUrl) {
      lastUrl = location.href;
      step("navigate", null, {});
      renderPanel();
    }
  }

  // ------------------------------------------------------------ bảng nổi
  let host = null, shadow = null, minimized = false;

  function insidePanel(el) {
    return host && el && (el === host || host.contains(el));
  }

  function ensurePanel() {
    if (host) return;
    host = document.createElement("div");
    host.id = "app-shoppe-recorder";
    host.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:2147483647;";
    shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `
      <style>
        .box{font:13px/1.4 Arial,sans-serif;color:#222;background:#fff;border:2px solid #ee4d2d;border-radius:10px;
             box-shadow:0 4px 18px rgba(0,0,0,.25);width:300px;overflow:hidden}
        .hd{background:#ee4d2d;color:#fff;padding:6px 10px;display:flex;align-items:center;gap:6px;cursor:default}
        .dot{width:9px;height:9px;border-radius:50%;background:#fff;animation:b 1s infinite}
        @keyframes b{50%{opacity:.2}}
        .hd b{flex:1}
        .hd button{background:transparent;border:0;color:#fff;font-size:15px;cursor:pointer;padding:0 4px}
        .bd{padding:8px 10px}
        .cur{background:#fafafa;border:1px solid #eee;border-radius:6px;padding:6px;margin-bottom:6px}
        .muted{color:#777;font-size:12px}
        select{width:100%;margin-top:4px;padding:3px}
        ul{list-style:none;padding:0;margin:6px 0 4px;columns:2;font-size:12px}
        li{margin:1px 0}
        .ok{color:#2e7d32}.no{color:#bbb}
        .row{display:flex;gap:6px;margin-top:6px}
        .row button{flex:1;padding:5px;border:1px solid #ee4d2d;background:#fff;color:#ee4d2d;border-radius:5px;cursor:pointer}
        .row button.primary{background:#ee4d2d;color:#fff}
      </style>
      <div class="box">
        <div class="hd"><span class="dot"></span><b>App Shoppe đang ghi</b><span style="font-size:11px;opacity:.85">kéo để di chuyển</span>
          <button id="min" title="Thu nhỏ">_</button></div>
        <div class="bd" id="bd">
          <div class="cur">
            <div class="muted">Ô / nút đang chọn:</div>
            <div id="curlabel">Hãy bấm vào một ô trên trang</div>
            <select id="tag"></select>
          </div>
          <div class="muted">Đã gán (✓):</div>
          <ul id="list"></ul>
          <div class="row"><button id="stop" class="primary">Dừng ghi</button></div>
        </div>
      </div>`;
    const sel = shadow.getElementById("tag");
    sel.appendChild(new Option("— chọn: ô này là... —", ""));
    for (const [k, v] of TAGS) sel.appendChild(new Option(v, k));
    sel.appendChild(new Option("(bỏ gán ô này)", "__none"));
    sel.addEventListener("change", () => {
      if (!current) return;
      const desc = describe(current);
      if (sel.value === "__none") send({ cmd: "untag_selector", selector: desc.selector });
      else if (sel.value) send({ cmd: "tag", key: sel.value, desc: { ...desc, auto: false } });
    });
    shadow.getElementById("stop").addEventListener("click", () => send({ cmd: "stop" }));
    shadow.getElementById("min").addEventListener("click", () => { minimized = !minimized; renderPanel(); });
    // Kéo thanh tiêu đề để di chuyển bảng nếu che mất ô trên trang.
    const hd = shadow.querySelector(".hd");
    hd.style.cursor = "move";
    hd.addEventListener("mousedown", (e) => {
      if (e.target.tagName === "BUTTON") return;
      const r = host.getBoundingClientRect();
      const dx = e.clientX - r.left, dy = e.clientY - r.top;
      const move = (ev) => {
        host.style.left = Math.max(0, Math.min(window.innerWidth - 60, ev.clientX - dx)) + "px";
        host.style.top = Math.max(0, Math.min(window.innerHeight - 30, ev.clientY - dy)) + "px";
        host.style.right = host.style.bottom = "auto";
      };
      const up = () => { document.removeEventListener("mousemove", move, true); document.removeEventListener("mouseup", up, true); };
      document.addEventListener("mousemove", move, true);
      document.addEventListener("mouseup", up, true);
      e.preventDefault();
    });
    document.documentElement.appendChild(host);
  }

  function removePanel() {
    if (host) host.remove();
    host = shadow = null;
  }

  function currentTagKey() {
    if (!current || !state.session) return "";
    const sel = selectorFor(current).selector;
    for (const [k, d] of Object.entries(state.session.tags)) if (d.selector === sel && d.url_path === location.pathname) return k;
    return "";
  }

  function renderPanel() {
    if (!state.recording || isPrivatePage()) { removePanel(); return; }
    ensurePanel();
    shadow.getElementById("bd").style.display = minimized ? "none" : "";
    const tags = (state.session && state.session.tags) || {};
    const curLabel = shadow.getElementById("curlabel");
    if (current && current.isConnected) {
      const d = describe(current);
      const what = isFile(current) ? "Ô tải tệp" : isField(current) ? "Ô nhập" : "Nút";
      curLabel.textContent = `${what}: ${d.label || d.text || d.placeholder || d.tag}`.slice(0, 90);
      shadow.getElementById("tag").value = currentTagKey();
    } else {
      curLabel.textContent = "Hãy bấm vào một ô trên trang";
      shadow.getElementById("tag").value = "";
    }
    const list = shadow.getElementById("list");
    list.innerHTML = "";
    for (const k of MAIN_TAGS.concat(["sku", "save_hide"])) {
      const li = document.createElement("li");
      const has = !!tags[k];
      li.className = has ? "ok" : "no";
      li.textContent = `${has ? "✓" : "○"} ${TAG_LABEL[k]}${has && tags[k].auto ? " (tự nhận)" : ""}`;
      list.appendChild(li);
    }
  }

  // ------------------------------------------------------------ khởi động
  function applyState(s) {
    const was = state.recording;
    state = s || { recording: false, session: null };
    if (state.recording && !was) step("page", null, { title: document.title });
    renderPanel();
  }

  chrome.storage.local.get(KEY).then((o) => applyState(o[KEY]));
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "local" && changes[KEY]) applyState(changes[KEY].newValue);
  });

  document.addEventListener("focusin", onFocus, true);
  document.addEventListener("input", onInput, true);
  document.addEventListener("change", onChange, true);
  document.addEventListener("click", onClick, true);
  setInterval(watchUrl, 700);
})();
