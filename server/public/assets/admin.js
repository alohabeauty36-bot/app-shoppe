'use strict';
// Trang quản trị: gọi các API /v1/admin. Mọi chữ lấy từ máy chủ đều đưa vào bằng text node, không ghép HTML.

const KEY = 'shoppe_admin_token';
const app = document.getElementById('app');
let token = '';
let settings = {};
try { token = sessionStorage.getItem(KEY) || ''; } catch { /* trình duyệt chặn: đăng nhập lại mỗi lần mở */ }

// ------------------------------------------------------------------ tiện ích
function h(tag, props = {}, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
        if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
        else if (k in el && k !== 'list') el[k] = v;
        else el.setAttribute(k, v);
    }
    el.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
    return el;
}

let toastTimer;
const toastBox = document.getElementById('toast');
/** Đưa thông báo lên trên cả cửa sổ đang mở. */
function raiseToast() {
    toastBox.hidePopover();
    toastBox.showPopover();
}
function toast(text) {
    toastBox.textContent = text;
    raiseToast();
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastBox.hidePopover(), 4000);
}

/** Cửa sổ có phần khác đang sửa dở thì hỏi trước khi làm việc khiến cửa sổ nạp lại. */
function mayLeave(el) {
    const own = el.closest('section, form');
    const dirty = [...(el.closest('dialog')?.querySelectorAll('[data-dirty]') ?? [])].some((x) => x !== own);
    return !dirty || confirm('Phần khác trong cửa sổ này có thay đổi chưa lưu. Bỏ các thay đổi đó?');
}

function setToken(value) {
    token = value;
    try { value ? sessionStorage.setItem(KEY, value) : sessionStorage.removeItem(KEY); } catch { /* bỏ qua */ }
}

async function api(method, path, body) {
    // Nhiều hosting chặn PUT, PATCH, DELETE nên luôn gửi POST kèm header cho biết thao tác thật
    const real = method === 'GET' ? 'GET' : 'POST';
    const headers = { Accept: 'application/json', Authorization: `Bearer ${token}` };
    if (real !== method) headers['X-HTTP-Method-Override'] = method;
    if (body) headers['Content-Type'] = 'application/json';
    let res;
    try {
        res = await fetch(`v1/admin${path}`, { method: real, headers, body: body ? JSON.stringify(body) : undefined });
    } catch {
        throw new Error('Không kết nối được máy chủ. Kiểm tra mạng rồi thử lại.');
    }
    if (res.status === 204) return {};
    const data = await res.json().catch(() => null);
    if (!res.ok) {
        if (res.status === 401 && token) { setToken(''); document.querySelectorAll('dialog').forEach((d) => d.close()); showLogin(); }
        throw new Error(data?.error?.message || `Máy chủ báo lỗi ${res.status}. Thử lại sau ít phút.`);
    }
    if (!data) throw new Error('Máy chủ trả dữ liệu không đúng định dạng.');
    return data;
}

/** Nút bấm gọi việc bất đồng bộ: khóa nút khi đang chạy, lỗi thì báo. */
function button(text, run, cls = '') {
    return h('button', { type: 'button', className: cls, onclick: async (e) => {
        const b = e.currentTarget;
        if (!mayLeave(b)) return;
        b.disabled = true;
        try { await run(); } catch (err) { toast(err.message); } finally { b.disabled = false; }
    } }, text);
}

function field(label, name, value = '', opts = {}) {
    const { hint, type = 'text', options, ...rest } = opts;
    let input;
    if (options) {
        input = h('select', { name, ...rest }, options.map(([v, t]) => h('option', { value: v }, t)));
        input.value = value ?? '';
    } else if (type === 'textarea') {
        input = h('textarea', { name, value: value ?? '', ...rest });
    } else {
        input = h('input', { name, type, value: value ?? '', ...rest });
    }
    return h('label', {}, label, input, hint && h('small', {}, hint));
}

/** Form có chỗ báo lỗi; submit nhận object các ô, ô trống thành null. */
function form(children, submitText, submit, extra = []) {
    const error = h('p', { className: 'notice error', role: 'alert', hidden: true });
    const save = h('button', { className: 'primary' }, submitText);
    return h('form', { onsubmit: async (e) => {
        e.preventDefault();
        if (!mayLeave(save)) return;
        save.disabled = true;
        error.hidden = true;
        const data = {};
        for (const el of e.target.elements) {
            if (el.name) data[el.name] = el.type === 'checkbox' ? el.checked : (el.value === '' ? null : el.value);
        }
        try { await submit(data); } catch (err) { error.textContent = err.message; error.hidden = false; error.scrollIntoView({ block: 'nearest' }); }
        save.disabled = false;
    } }, children, error, h('div', { className: 'bar end' }, extra, save));
}

const day = (iso) => (iso ? new Date(iso).toLocaleDateString('vi-VN') : '');
const time = (iso) => (iso ? new Date(iso).toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' }) : 'chưa');
const isoDay = (iso) => (iso ? iso.slice(0, 10) : '');
const tag = (text, cls = '') => h('span', { className: `tag ${cls}` }, text);
const planOptions = () => Object.entries(settings.plans).map(([k, p]) => [k, p.name]);

function table(heads, rows, empty) {
    return h('div', { className: 'table' }, h('table', {},
        h('thead', {}, h('tr', {}, heads.map((t) => h('th', {}, t)))),
        h('tbody', {}, rows.length ? rows.map((cells) => h('tr', {}, cells.map((c) => (c instanceof HTMLTableCellElement ? c : h('td', {}, c)))))
            : h('tr', {}, h('td', { className: 'empty', colSpan: heads.length }, empty)))));
}

function pager(data, go) {
    if (data.total_pages <= 1) return null;
    return h('div', { className: 'bar end' }, `Trang ${data.page} / ${data.total_pages}`,
        data.page > 1 && button('Trang trước', () => go(data.page - 1)),
        data.page < data.total_pages && button('Trang sau', () => go(data.page + 1)));
}

function dialog(title) {
    const body = h('div');
    const keep = () => d.querySelector('[data-dirty]') && !confirm('Có thay đổi chưa lưu. Đóng cửa sổ?');
    const d = h('dialog', { onclose: () => d.remove(), oncancel: (e) => { if (keep()) e.preventDefault(); },
        oninput: (e) => { (e.target.closest('section, form') ?? body).dataset.dirty = '1'; } },
    h('button', { type: 'button', className: 'close', onclick: () => { if (!keep()) d.close(); } }, 'Đóng'), h('h1', {}, title), body);
    document.body.append(d);
    d.showModal();
    if (toastBox.matches(':popover-open')) raiseToast();
    return { body, close: () => d.close() };
}

// ------------------------------------------------------------------ khung trang
const PAGES = { accounts: ['Tài khoản', showAccounts], products: ['Kho sản phẩm', showProducts], batches: ['Đợt nội dung', showBatches], settings: ['Cài đặt', showSettings] };

function showLogin() {
    app.replaceChildren(h('main', { className: 'card narrow' }, h('h1', {}, 'Quản trị App Shoppe'), form([
        field('Tên đăng nhập', 'username', '', { required: true, autocomplete: 'username', autocapitalize: 'none' }),
        field('Mật khẩu', 'password', '', { type: 'password', required: true, autocomplete: 'current-password' }),
    ], 'Đăng nhập', async (data) => {
        setToken((await api('POST', '/login', data)).token);
        await start();
    })));
    app.querySelector('input').focus();
}

async function open(page) {
    location.hash = page;
    document.querySelectorAll('nav button').forEach((b) => (b.dataset.page === page ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')));
    const main = document.querySelector('main');
    try { await PAGES[page][1](main); } catch (err) {
        if (token) main.replaceChildren(h('p', { className: 'notice error' }, err.message), button('Thử lại', () => open(page)));
    }
}

async function start() {
    settings = await api('GET', '/settings');
    const nav = h('nav', {}, Object.entries(PAGES).map(([key, [title]]) => {
        const b = button(title, () => open(key));
        b.dataset.page = key;
        return b;
    }));
    app.replaceChildren(h('header', {}, h('strong', {}, 'App Shoppe'), nav, button('Đăng xuất', async () => {
        try { await api('POST', '/logout'); } finally { setToken(''); showLogin(); }
    })), h('main', {}));
    if (settings.setup_open) {
        app.querySelector('header').after(h('p', { className: 'notice error banner' },
            'Trang cài đặt đang mở. Xóa trống dòng SETUP_KEY= trong file .env trên hosting để đóng lại.'));
    }
    const page = location.hash.slice(1);
    await open(PAGES[page] ? page : 'accounts');
}

// ------------------------------------------------------------------ tài khoản
const accountFilter = { q: '', status: '' };

function accountState(a) {
    if (a.locked) return tag('Đang khóa', 'bad');
    if (a.expired) return tag('Hết hạn', 'bad');
    if (a.expires_at && new Date(a.expires_at) - Date.now() < 7 * 864e5) return tag('Sắp hết hạn', 'warn');
    return tag('Đang dùng', 'ok');
}

async function showAccounts(main, page = 1) {
    const data = await api('GET', `/accounts?${new URLSearchParams({ ...accountFilter, page })}`);
    const reload = () => showAccounts(main, page);
    main.replaceChildren(h('h1', {}, 'Tài khoản khách'), h('form', { className: 'bar', onsubmit: (e) => { e.preventDefault(); accountFilter.q = e.target.q.value; open('accounts'); } },
        h('input', { name: 'q', type: 'search', value: accountFilter.q, placeholder: 'Tìm tên đăng nhập, họ tên, ghi chú', ariaLabel: 'Tìm tài khoản' }),
        (() => {
            const s = h('select', { ariaLabel: 'Lọc', onchange: (e) => { accountFilter.status = e.target.value; open('accounts'); } },
                [['', 'Tất cả'], ['soon', 'Hết hạn trong 7 ngày'], ['expired', 'Đã hết hạn'], ['locked', 'Đang khóa']].map(([v, t]) => h('option', { value: v }, t)));
            s.value = accountFilter.status;
            return s;
        })(),
        h('button', {}, 'Tìm'), button('Thêm tài khoản', () => accountDialog(null, reload), 'primary')),
    table(['Tên đăng nhập', 'Họ tên', 'Gói', 'Shop', 'Máy', 'Hết hạn', 'Trạng thái'], data.items.map((a) => [
        h('button', { type: 'button', className: 'link', onclick: () => accountDialog(a.id, reload) }, a.username),
        h('td', {}, a.full_name, a.note && h('div', { className: 'muted' }, a.note)), a.plan_name,
        h('td', { className: 'num' }, a.limits.max_shops ?? 'Không giới hạn'), h('td', { className: 'num' }, `${a.devices_count} / ${a.max_devices ?? '∞'}`),
        h('td', { className: 'num' }, day(a.expires_at) || 'Không có hạn'), accountState(a)]),
    accountFilter.q || accountFilter.status ? 'Không có tài khoản nào khớp.' : 'Chưa có tài khoản.'), pager(data, (p) => showAccounts(main, p)) || '');
}

async function accountDialog(id, reload) {
    const a = id ? await api('GET', `/accounts/${id}`) : { plan: 'standard', limits: { max_shops: settings.plans.standard.max_shops }, max_devices: settings.plans.standard.max_devices };
    const dlg = dialog(id ? a.username : 'Thêm tài khoản');
    const refresh = async () => { dlg.close(); await reload(); await accountDialog(id, reload); };
    const defaultDay = new Date(Date.now() + 30 * 864e5).toLocaleDateString('sv-SE');
    const grid = h('div', { className: 'grid' },
        field('Tên đăng nhập', 'username', a.username, { required: true, maxLength: 100, autocomplete: 'off', autocapitalize: 'none', hint: 'Chữ không dấu, hoặc email' }),
        field(id ? 'Đặt mật khẩu mới' : 'Mật khẩu', 'password', '', { required: !id, minLength: 6, maxLength: 72, autocomplete: 'off', hint: id ? 'Bỏ trống để giữ mật khẩu cũ' : 'Từ 6 ký tự' }),
        field('Họ tên', 'full_name', a.full_name, { maxLength: 150 }),
        field('Gói', 'plan', a.plan, { options: planOptions(), onchange: (e) => {
            const p = settings.plans[e.target.value];
            e.target.form.max_shops.value = p.max_shops ?? '';
            e.target.form.max_devices.value = p.max_devices ?? '';
        } }),
        field('Số shop', 'max_shops', a.limits.max_shops, { type: 'number', min: 1, hint: 'Bỏ trống là không giới hạn' }),
        field('Số máy', 'max_devices', a.max_devices, { type: 'number', min: 1, hint: 'Bỏ trống là không giới hạn' }),
        field('Dùng đến hết ngày', 'expires_at', id ? isoDay(a.expires_at) : defaultDay, { type: 'date', hint: 'Bỏ trống là không có hạn' }));
    dlg.body.append(form([grid, field('Ghi chú', 'note', a.note, { maxLength: 1000, hint: 'Chỉ bạn thấy' })], id ? 'Lưu' : 'Tạo tài khoản', async (data) => {
        for (const k of ['max_shops', 'max_devices']) data[k] = data[k] === null ? null : Number(data[k]);
        if (data.password === null) delete data.password;
        if (id && data.expires_at === (isoDay(a.expires_at) || null)) delete data.expires_at;
        await api(id ? 'PATCH' : 'POST', id ? `/accounts/${id}` : '/accounts', data);
        dlg.close();
        toast(id ? 'Đã lưu' : 'Đã tạo tài khoản');
        await reload();
    }));
    if (!id) return;

    if (a.plan !== 'admin') {
        dlg.body.append(h('section', {}, h('h2', {}, 'Gia hạn'), h('p', { className: 'muted' }, a.expired ? 'Đã hết hạn, tính từ hôm nay.' : 'Cộng thêm vào ngày hết hạn hiện tại.'),
            h('div', { className: 'bar' }, [1, 3, 6, 12].map((m) => button(`Thêm ${m} tháng`, async () => {
                const r = await api('POST', `/accounts/${id}/renew`, { months: m });
                toast(`Đã gia hạn đến ${day(r.expires_at)}`);
                await refresh();
            })))));
    }
    dlg.body.append(h('section', {}, h('h2', {}, 'Máy đang dùng'), table(['Mã máy', 'Tên máy', 'Bản app', 'Dùng gần nhất', ''], a.devices.map((d) => [
        h('code', {}, d.code), d.name, d.app_version, time(d.last_seen), button('Xóa máy', async () => {
            if (!confirm(`Xóa máy ${d.code}? Máy này phải đăng nhập lại.`)) return;
            await api('DELETE', `/accounts/${id}/devices/${d.id}`);
            toast('Đã xóa máy');
            await refresh();
        }, 'danger')]), 'Chưa đăng nhập máy nào.')),
    h('section', {}, h('h2', {}, 'Khóa hoặc xóa'), h('div', { className: 'bar' },
        button(a.locked ? 'Mở khóa' : 'Khóa tài khoản', async () => {
            await api('PATCH', `/accounts/${id}`, { locked: !a.locked });
            toast(a.locked ? 'Đã mở khóa' : 'Đã khóa, app của khách dừng trong vòng 30 phút');
            await refresh();
        }),
        button('Xóa tài khoản', async () => {
            if (!confirm(`Xóa hẳn tài khoản ${a.username}? Không lấy lại được.`)) return;
            await api('DELETE', `/accounts/${id}`);
            dlg.close();
            toast('Đã xóa tài khoản');
            await reload();
        }, 'danger'))));
}

// ------------------------------------------------------------------ sản phẩm
let productQuery = '';

async function showProducts(main, page = 1) {
    const data = await api('GET', `/products?${new URLSearchParams({ q: productQuery, page })}`);
    const reload = () => showProducts(main, page);
    main.replaceChildren(h('h1', {}, 'Kho sản phẩm'), h('form', { className: 'bar', onsubmit: (e) => { e.preventDefault(); productQuery = e.target.q.value; open('products'); } },
        h('input', { name: 'q', type: 'search', value: productQuery, placeholder: 'Tìm mã, tên, SKU', ariaLabel: 'Tìm sản phẩm' }), h('button', {}, 'Tìm'),
        button('Thêm sản phẩm', () => productDialog(null, reload), 'primary')),
    table(['Sản phẩm', 'Đợt đang dùng', 'Bộ tên', 'Ảnh đại diện', 'Ảnh', 'Video', 'Trạng thái'], data.items.map((p) => [
        h('td', {}, h('button', { type: 'button', className: 'link', onclick: () => productDialog(p.id, reload) }, p.name || p.id), h('div', { className: 'muted' }, p.id)),
        p.batch?.name || '', h('td', { className: 'num' }, p.contents_count), ...['covers', 'images', 'videos'].map((k) => h('td', { className: 'num' }, p.media_counts[k])),
        h('td', {}, !p.active ? tag('Đang ẩn') : p.problems.length ? [tag('Cần bổ sung', 'warn'), h('div', { className: 'muted' }, p.problems[0])] : tag('Đăng được', 'ok'))]),
    productQuery ? 'Không có sản phẩm nào khớp.' : 'Chưa có sản phẩm.'), pager(data, (p) => showProducts(main, p)) || '');
}

async function productDialog(id, reload) {
    const [p, { items: batches }] = await Promise.all([id ? api('GET', `/products/${id}`) : { active: true, problems: [], brand: 'Trà Mộc Tâm' }, api('GET', '/batches')]);
    const dlg = dialog(id ? (p.name || id) : 'Thêm sản phẩm');
    const refresh = async (newId = id) => { dlg.close(); await reload(); await productDialog(newId, reload); };
    if (id && p.problems.length) dlg.body.append(h('div', { className: 'notice' }, h('ul', {}, p.problems.map((t) => h('li', {}, t)))));

    const text = (label, name, opts) => field(label, name, p[name], opts);
    dlg.body.append(h('h2', {}, 'Thông tin'), form([h('div', { className: 'grid' },
        !id && field('Mã sản phẩm', 'id', '', { required: true, maxLength: 100, pattern: '[A-Za-z0-9._\\-]+', hint: 'Ví dụ tra-hoa-cuc. Không đổi được về sau' }),
        field('Dòng sản phẩm', 'product_line', p.product_line, { options: [['', 'App tự đoán'], ...settings.product_lines.map((l) => [l, l])] }),
        text('Trọng lượng', 'weight', { required: true, hint: 'Ví dụ 100 g hoặc 0,5 kg' }),
        text('Kích thước hộp (cm)', 'size', { hint: 'Rộng x dài x cao, ví dụ 10 x 15 x 5' }),
        text('Giá (đồng)', 'price', { type: 'number', min: 0 }), text('Kho hàng', 'stock', { type: 'number', min: 0 }),
        text('SKU', 'sku'), text('Quy cách', 'pack_spec', { hint: 'Ví dụ 30 gói x 3 gam' }), text('Thương hiệu', 'brand', { maxLength: 80 }),
        text('Xuất xứ', 'origin', { maxLength: 80 }), text('Hạn sử dụng', 'shelf_life', { hint: 'Ví dụ 12 tháng' }),
        text('Tổ chức sản xuất', 'maker_name', { maxLength: 80 }), text('Địa chỉ sản xuất', 'maker_address', { maxLength: 80 }),
        id && field('Đợt đang dùng', 'batch_id', p.batch_id, { options: [['', 'Chưa chọn'], ...batches.map((b) => [b.id, b.name])] })),
    text('Thành phần', 'ingredients', { type: 'textarea' }),
    text('Ngành hàng trên Shopee', 'category', { hint: 'Ví dụ Thực phẩm và đồ uống > Đồ uống > Trà. Bỏ trống thì app tự nhớ sau lần đăng đầu' }),
    field('Thư mục Google Drive', 'drive_folder', p.drive_folder_id && `https://drive.google.com/drive/folders/${p.drive_folder_id}`, { hint: 'Bên trong có 3 thư mục con: anh-dai-dien, anh-san-pham, video' }),
    h('label', { className: 'check' }, h('input', { type: 'checkbox', name: 'active', checked: p.active }), 'Gửi sản phẩm này cho khách')],
    id ? 'Lưu thông tin' : 'Tạo sản phẩm', async (data) => {
        for (const k of ['price', 'stock']) data[k] = data[k] === null ? null : Number(data[k]);
        const saved = await api(id ? 'PATCH' : 'POST', id ? `/products/${id}` : '/products', data);
        toast('Đã lưu');
        await refresh(saved.id);
    }, id ? [button('Xóa sản phẩm', async () => {
        if (!confirm(`Xóa hẳn sản phẩm ${id} cùng nội dung và danh sách ảnh? Muốn tạm ngừng thì bỏ tích "Gửi sản phẩm này cho khách".`)) return;
        await api('DELETE', `/products/${id}`);
        dlg.close();
        toast('Đã xóa sản phẩm');
        await reload();
    }, 'danger')] : []));
    if (!id) return;
    dlg.body.append(contentSection(p, batches, refresh), mediaSection(p, refresh));
}

function contentSection(p, batches, refresh) {
    const box = h('section', {}, h('h2', {}, 'Tên và mô tả theo đợt'));
    if (!batches.length) {
        box.append(h('p', { className: 'muted' }, 'Chưa có đợt nội dung nào. Vào mục Đợt nội dung để tạo trước.'));
        return box;
    }
    const list = h('div');
    const row = (c = {}) => {
        const item = h('div', { className: 'content' }, h('div', { className: 'bar' }, h('strong'), h('button', { type: 'button', className: 'danger', onclick: () => { item.remove(); number(); box.dataset.dirty = '1'; } }, 'Bỏ bộ này')),
            field('Tên sản phẩm', '', c.name, { className: 'c-name', hint: 'Tối đa 120 ký tự' }), field('Mô tả', '', c.description, { type: 'textarea', className: 'c-desc' }));
        return item;
    };
    const number = () => list.querySelectorAll('strong').forEach((s, i) => { s.textContent = `Bộ ${i + 1}${i ? '' : ' (gói Thường dùng bộ này)'}`; });
    let shown;
    const load = (batch) => { shown = batch; const rows = p.contents[batch] || [{}]; list.replaceChildren(...rows.map(row)); number(); };
    const pick = field('Đợt', '', p.batch_id || batches[0].id, { options: batches.map((b) => [b.id, b.name + (b.id === p.batch_id ? ' (đang dùng)' : '')]), onchange: (e) => {
        if (box.dataset.dirty && !confirm('Nội dung đang sửa chưa lưu. Chuyển đợt và bỏ các thay đổi?')) { e.target.value = shown; return; }
        delete box.dataset.dirty;
        load(e.target.value);
    }, oninput: (e) => e.stopPropagation() });
    const select = pick.querySelector('select');
    load(select.value);
    box.append(pick, list, h('div', { className: 'bar end' }, h('button', { type: 'button', onclick: () => { list.append(row()); number(); } }, 'Thêm bộ tên'), button('Lưu tên và mô tả', async () => {
        const contents = [...list.children].map((el) => ({ name: el.querySelector('.c-name').value.trim(), description: el.querySelector('.c-desc').value.trim() }))
            .filter((c) => c.name || c.description);
        await api('PUT', `/products/${p.id}/contents/${select.value}`, { contents });
        toast('Đã lưu tên và mô tả');
        await refresh();
    }, 'primary')));
    return box;
}

function mediaSection(p, refresh) {
    const manual = (k) => p.media[k].filter((m) => m.source === 'manual').map((m) => m.url).join('\n');
    const areas = Object.fromEntries([['covers', 'Link ảnh đại diện'], ['images', 'Link ảnh sản phẩm'], ['videos', 'Link video MP4']]
        .map(([k, label]) => [k, field(label, '', manual(k), { type: 'textarea', hint: 'Mỗi dòng một link https' })]));
    const c = p.media_counts;
    return h('section', {}, h('h2', {}, 'Ảnh và video'),
        h('p', {}, `Đang có ${c.covers} ảnh đại diện, ${c.images} ảnh sản phẩm, ${c.videos} video.`),
        p.drive_folder_id ? h('div', { className: 'bar' }, button('Đọc lại từ Google Drive', async () => {
            let r;
            try { r = await api('POST', `/products/${p.id}/drive`); } catch (err) { await refresh(); throw err; }
            toast(r.skipped.length ? `Đã đọc, bỏ qua ${r.skipped.length} file: ${r.skipped.slice(0, 3).join('; ')}` : 'Đã đọc xong thư mục');
            await refresh();
        }, 'primary'), h('span', { className: 'muted' }, `Lần gần nhất: ${time(p.drive_synced_at)}`))
            : h('p', { className: 'muted' }, 'Điền thư mục Google Drive ở phần Thông tin để lấy tự động, hoặc dán link từng file dưới đây.'),
        h('details', { open: !p.drive_folder_id }, h('summary', {}, 'Dán link từng file'), h('br'), Object.values(areas), h('div', { className: 'bar end' }, button('Lưu link', async () => {
            const body = Object.fromEntries(Object.entries(areas).map(([k, el]) => [k, el.querySelector('textarea').value.split('\n').map((s) => s.trim()).filter(Boolean)]));
            await api('PUT', `/products/${p.id}/media`, body);
            toast('Đã lưu link');
            await refresh();
        }))));
}

// ------------------------------------------------------------------ đợt nội dung
async function showBatches(main) {
    const { items } = await api('GET', '/batches');
    const reload = () => showBatches(main);
    main.replaceChildren(h('h1', {}, 'Đợt nội dung'),
        h('p', { className: 'muted' }, 'Mỗi đợt là một lượt tên và mô tả mới. Viết nội dung cho đợt mới trong từng sản phẩm, xong bấm Dùng đợt này. Khách bấm Đồng bộ kho là có nội dung mới.'),
        h('div', { className: 'bar' }, button('Thêm đợt', () => batchDialog(null, reload), 'primary')),
        table(['Tên đợt', 'Mã', 'Đã viết', 'Đang dùng', ''], items.map((b) => [
            h('button', { type: 'button', className: 'link', onclick: () => batchDialog(b, reload) }, b.name), b.id,
            h('td', { className: 'num' }, `${b.products_written} sản phẩm`), h('td', { className: 'num' }, `${b.products_using} sản phẩm`),
            h('td', {}, h('div', { className: 'bar' }, b.products_written > 0 && button('Dùng đợt này', async () => {
                if (!confirm(`Chuyển ${b.products_written} sản phẩm đã viết nội dung sang "${b.name}"?`)) return;
                const r = await api('POST', `/batches/${encodeURIComponent(b.id)}/activate`);
                toast(`Đã chuyển ${r.products} sản phẩm`);
                await reload();
            }), button('Xóa', async () => {
                if (!confirm(`Xóa "${b.name}" cùng nội dung đã viết cho đợt này?`)) return;
                await api('DELETE', `/batches/${encodeURIComponent(b.id)}`);
                toast('Đã xóa đợt');
                await reload();
            }, 'danger')))]), 'Chưa có đợt nào. Tạo đợt đầu tiên rồi mới thêm được tên, mô tả cho sản phẩm.'));
}

function batchDialog(b, reload) {
    const dlg = dialog(b ? 'Sửa tên đợt' : 'Thêm đợt');
    dlg.body.append(form([!b && field('Mã đợt', 'id', new Date().toLocaleDateString('sv-SE').slice(0, 7), { required: true, maxLength: 50, pattern: '[A-Za-z0-9._\\-]+', hint: 'Ví dụ 2026-12. Không đổi được về sau' }),
        field('Tên đợt', 'name', b?.name, { required: true, maxLength: 150, hint: 'Khách thấy tên này trong app, ví dụ Đợt tháng 12/2026' })], 'Lưu', async (data) => {
        await api(b ? 'PATCH' : 'POST', b ? `/batches/${encodeURIComponent(b.id)}` : '/batches', data);
        dlg.close();
        toast('Đã lưu');
        await reload();
    }));
}

// ------------------------------------------------------------------ cài đặt
async function showSettings(main) {
    settings = await api('GET', '/settings');
    const s = settings;
    main.replaceChildren(h('h1', {}, 'Cài đặt'), h('div', { className: 'card' }, form([
        field('Liên hệ', 'contact', s.contact, { maxLength: 200, hint: 'Ghép vào câu báo khi tài khoản hết hạn hoặc bị khóa, ví dụ "Zalo 09xx"' }),
        h('h2', {}, 'Bản mới của phần mềm'),
        h('div', { className: 'grid' }, field('Số phiên bản', 'app_version', s.app_version, { hint: 'Ví dụ 0.19.0' }),
            field('Bắt buộc từ phiên bản', 'min_version', s.min_version, { hint: 'App cũ hơn số này phải cài bản mới mới dùng tiếp. Bỏ trống là không bắt buộc' })),
        field('Link tải file zip', 'app_url', s.app_url, { type: 'url', hint: 'Link https khách tải được' }),
        field('Mã SHA256 của file zip', 'app_sha256', s.app_sha256, { maxLength: 64, hint: 'Lấy trên Windows: certutil -hashfile AppShoppe-windows.zip SHA256' }),
        field('Nội dung thay đổi', 'app_notes', s.app_notes, { type: 'textarea', hint: 'Mỗi dòng một ý' }),
    ], 'Lưu cài đặt', async (data) => {
        settings = await api('PUT', '/settings', data);
        toast('Đã lưu cài đặt');
    }), h('section', {}, h('h2', {}, 'Google Drive'), h('p', {}, s.google_api_key_set ? tag('Đã có khóa Google', 'ok') : tag('Chưa có khóa Google', 'warn')),
        !s.google_api_key_set && h('p', { className: 'muted' }, 'Điền GOOGLE_API_KEY trong file .env để máy chủ đọc được thư mục Google Drive. Chưa có khóa thì dán link từng file.'))));
}

// ------------------------------------------------------------------ chạy
if (token) start().catch((err) => { if (token) app.replaceChildren(h('main', { className: 'card narrow' }, h('p', { className: 'notice error' }, err.message), button('Thử lại', () => location.reload()))); });
else showLogin();
