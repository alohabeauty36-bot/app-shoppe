const KEY = "appShoppe";
const TAGS = [
  ["name", "Tên sản phẩm"], ["description", "Mô tả"], ["images", "Ảnh"], ["category", "Ngành hàng"],
  ["price", "Giá"], ["stock", "Kho hàng"], ["weight", "Cân nặng"], ["dim_rong", "Rộng"],
  ["dim_dai", "Dài"], ["dim_cao", "Cao"], ["sku", "SKU"], ["save_show", "Lưu & Hiển thị"],
  ["save_hide", "Lưu & Ẩn"],
];
const $ = (id) => document.getElementById(id);

async function getState() {
  const o = await chrome.storage.local.get(KEY);
  return o[KEY] || { recording: false, session: null };
}

async function render() {
  const s = await getState();
  const sess = s.session;
  $("status").textContent = s.recording ? "● Đang ghi thao tác" : sess ? "Đã dừng ghi" : "Chưa ghi";
  $("status").className = "status" + (s.recording ? " rec" : "");
  $("stats").textContent = sess ? `${sess.steps.length} thao tác đã ghi, bắt đầu ${new Date(sess.started_at).toLocaleString("vi-VN")}` : "";
  const ul = $("tags");
  ul.innerHTML = "";
  if (sess) {
    for (const [k, label] of TAGS) {
      const li = document.createElement("li");
      const has = !!sess.tags[k];
      li.className = has ? "ok" : "no";
      li.textContent = `${has ? "✓" : "○"} ${label}`;
      ul.appendChild(li);
    }
  }
  $("start").disabled = s.recording;
  $("start").textContent = sess && !s.recording ? "● Ghi tiếp" : "● Bắt đầu ghi";
  $("stop").disabled = !s.recording;
  $("export").disabled = !sess || !sess.steps.length;
  $("clear").disabled = !sess;
}

async function activeTabUrl() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    return (tab && tab.url) || "";
  } catch (e) {
    return "";
  }
}

$("start").addEventListener("click", async () => {
  const url = await activeTabUrl();
  if (url && !url.startsWith("https://banhang.shopee.vn/")) {
    if (!confirm("Tab hiện tại không phải Kênh Người Bán Shopee. Vẫn bắt đầu ghi?")) return;
  }
  await chrome.runtime.sendMessage({ cmd: "start", url });
  render();
});
$("stop").addEventListener("click", async () => { await chrome.runtime.sendMessage({ cmd: "stop" }); render(); });
$("clear").addEventListener("click", async () => {
  if (!confirm("Xóa toàn bộ bản ghi hiện tại?")) return;
  await chrome.runtime.sendMessage({ cmd: "clear" });
  render();
});
$("export").addEventListener("click", async () => {
  const s = await getState();
  if (!s.session) return;
  const data = {
    format: "app-shoppe-recording",
    version: 1,
    extension_version: chrome.runtime.getManifest().version,
    exported_at: new Date().toISOString(),
    user_agent: navigator.userAgent,
    ...s.session,
  };
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  a.download = `ghi_thao_tac_shopee_${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}.json`;
  a.href = URL.createObjectURL(blob);
  document.body.appendChild(a);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
});

chrome.storage.onChanged.addListener((changes, area) => { if (area === "local" && changes[KEY]) render(); });
render();
