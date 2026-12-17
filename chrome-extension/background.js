// Giữ bản ghi trong chrome.storage.local. Mọi thay đổi đi qua đây theo thứ tự,
// để nhiều tab cùng ghi không đè dữ liệu của nhau.
const KEY = "appShoppe";
const MAX_STEPS = 5000;
let queue = Promise.resolve();

function update(fn) {
  queue = queue.then(async () => {
    const stored = await chrome.storage.local.get(KEY);
    const state = stored[KEY] || { recording: false, session: null };
    fn(state);
    await chrome.storage.local.set({ [KEY]: state });
    return state;
  }).catch((err) => console.error("App Shoppe:", err));
  return queue;
}

function newSession(url) {
  return { started_at: new Date().toISOString(), start_url: url || "", steps: [], tags: {} };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  let p;
  switch (msg && msg.cmd) {
    case "step":
      p = update((s) => {
        if (!s.recording || !s.session) return;
        s.session.steps.push(msg.step);
        if (s.session.steps.length > MAX_STEPS) s.session.steps.splice(0, s.session.steps.length - MAX_STEPS);
      });
      break;
    case "tag":
      p = update((s) => {
        if (!s.session) return;
        // Một ô chỉ mang một nhãn: gỡ nhãn cũ đang trỏ vào cùng phần tử.
        if (msg.desc && msg.desc.selector) {
          for (const [k, d] of Object.entries(s.session.tags)) {
            if (k !== msg.key && d.selector === msg.desc.selector && d.url_path === msg.desc.url_path) delete s.session.tags[k];
          }
        }
        if (msg.desc) s.session.tags[msg.key] = msg.desc;
        else delete s.session.tags[msg.key];
      });
      break;
    case "untag_selector":
      p = update((s) => {
        if (!s.session) return;
        for (const [k, d] of Object.entries(s.session.tags)) if (d.selector === msg.selector) delete s.session.tags[k];
      });
      break;
    case "start":
      p = update((s) => {
        s.recording = true;
        if (!s.session || msg.fresh) s.session = newSession(msg.url);
      });
      break;
    case "stop":
      p = update((s) => { s.recording = false; });
      break;
    case "clear":
      p = update((s) => { s.recording = false; s.session = null; });
      break;
    default:
      return false;
  }
  p.then((state) => sendResponse({ ok: true, state }));
  return true; // trả lời bất đồng bộ
});

async function refreshBadge() {
  const stored = await chrome.storage.local.get(KEY);
  const rec = !!(stored[KEY] && stored[KEY].recording);
  await chrome.action.setBadgeText({ text: rec ? "REC" : "" });
  await chrome.action.setBadgeBackgroundColor({ color: "#d32f2f" });
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes[KEY]) refreshBadge();
});
chrome.runtime.onStartup.addListener(refreshBadge);
chrome.runtime.onInstalled.addListener(refreshBadge);
