'use strict';

// ─── State ──────────────────────────────────────────────────────────────────
let token       = localStorage.getItem('token');
let currentUser = null;
let charts      = {};
let monitorInterval = null;
let simUsers    = [];

const USER_COLORS = [
  '#3b82f6','#f43f5e','#10b981','#f59e0b',
  '#8b5cf6','#06b6d4','#84cc16','#ec4899',
  '#14b8a6','#6366f1',
];

// ─── API helper ──────────────────────────────────────────────────────────────
async function api(method, path, body) {
  const headers = { 'Content-Type': 'application/json' };
  if (token) headers['Authorization'] = `Bearer ${token}`;
  const res = await fetch('/api' + path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) { logout(); return null; }
  if (res.status === 204) return null;
  const data = await res.json();
  if (!res.ok) throw data;
  return data;
}
const GET    = (p)    => api('GET',    p);
const POST   = (p, b) => api('POST',   p, b);
const PUT    = (p, b) => api('PUT',    p, b);
const DELETE = (p)    => api('DELETE', p);

// ─── Toast ───────────────────────────────────────────────────────────────────
function toast(msg, type = 'info') {
  const icon = type === 'success' ? 'check-circle' : type === 'error' ? 'circle-exclamation' : 'info-circle';
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = `<i class="fas fa-${icon}"></i> ${msg}`;
  document.getElementById('toast-container').appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

// ─── Modal helpers ───────────────────────────────────────────────────────────
function openModal(id)  { document.getElementById(id).classList.add('open'); }
function closeModal(id) { document.getElementById(id).classList.remove('open'); }

// ─── Chart helpers ───────────────────────────────────────────────────────────
function destroyChart(name) {
  if (charts[name]) { charts[name].destroy(); delete charts[name]; }
}

function formatTimestamp(iso) {
  const d = new Date(iso);
  return d.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', hour12: false });
}

// ─── Sidebar (mobile) ─────────────────────────────────────────────────────────
function toggleSidebar() {
  document.getElementById('sidebar').classList.toggle('open');
  document.getElementById('sidebar-backdrop').classList.toggle('open');
}

function closeSidebar() {
  document.getElementById('sidebar').classList.remove('open');
  document.getElementById('sidebar-backdrop').classList.remove('open');
}

// ─── Auth ────────────────────────────────────────────────────────────────────
document.getElementById('login-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const username = document.getElementById('login-username').value.trim();
  const password = document.getElementById('login-password').value;
  const errEl = document.getElementById('login-error');
  errEl.classList.add('d-none');
  try {
    const data = await POST('/auth/login', { username, password });
    if (!data) return;
    token = data.access_token;
    localStorage.setItem('token', token);
    currentUser = data.user;
    showApp();
    navigate('dashboard');
  } catch (err) {
    errEl.textContent = err.detail || 'Login failed';
    errEl.classList.remove('d-none');
  }
});

function logout() {
  token = null;
  currentUser = null;
  localStorage.removeItem('token');
  stopMonitor();
  destroyAllCharts();
  document.getElementById('app-shell').classList.add('d-none');
  document.getElementById('login-page').style.display = 'flex';
  document.getElementById('login-password').value = '';
}

function destroyAllCharts() {
  Object.keys(charts).forEach(k => { charts[k].destroy(); delete charts[k]; });
}

// ─── App shell ────────────────────────────────────────────────────────────────
function showApp() {
  document.getElementById('login-page').style.display = 'none';
  document.getElementById('app-shell').classList.remove('d-none');

  // Sidebar user info
  const u = currentUser;
  document.getElementById('sidebar-avatar').textContent = u.username[0].toUpperCase();
  document.getElementById('sidebar-username').textContent = u.username;
  const badge = document.getElementById('sidebar-role-badge');
  badge.textContent = u.role;
  badge.className = `role-badge ${u.role}`;

  // Show/hide admin nav items
  document.querySelectorAll('.admin-only').forEach(el => {
    el.style.display = u.role === 'admin' ? '' : 'none';
  });

  // Clock
  updateClock();
  setInterval(updateClock, 1000);
}

function updateClock() {
  const now = new Date();
  document.getElementById('topbar-time').textContent =
    now.toUTCString().replace('GMT', 'UTC');
}

// ─── Navigation ───────────────────────────────────────────────────────────────
const PAGE_TITLES = { dashboard: 'Dashboard', monitor: 'Live Monitor', analysis: 'Analysis', users: 'User Management' };

function navigate(page) {
  if (page === 'users' && currentUser.role !== 'admin') return;

  stopMonitor();
  destroyAllCharts();

  document.querySelectorAll('.nav-item').forEach(el => {
    el.classList.toggle('active', el.dataset.page === page);
  });
  document.querySelectorAll('.page').forEach(el => el.classList.remove('active'));
  document.getElementById(`page-${page}`).classList.add('active');
  document.getElementById('page-title').textContent = PAGE_TITLES[page] || page;

  // Close sidebar on mobile after navigation
  if (window.innerWidth < 768) closeSidebar();

  if (page === 'dashboard') loadDashboard();
  if (page === 'monitor')   loadMonitor(), startMonitor();
  if (page === 'analysis')  loadSimUsers();
  if (page === 'users')     loadUsers();
}

document.querySelectorAll('.nav-item[data-page]').forEach(item => {
  item.querySelector('a').addEventListener('click', e => {
    e.preventDefault();
    navigate(item.dataset.page);
  });
});

// ─── Dashboard ────────────────────────────────────────────────────────────────
async function loadDashboard() {
  const [dash, summary] = await Promise.all([
    GET('/electricity/dashboard'),
    GET('/electricity/summary'),
  ]);
  if (!dash) return;

  // KPIs
  document.getElementById('kpi-kwh').textContent     = dash.kpis.total_kwh_today.toFixed(2);
  document.getElementById('kpi-power').textContent   = dash.kpis.current_total_power_kw.toFixed(2) + ' kW';
  document.getElementById('kpi-readings').textContent = dash.kpis.total_readings_today.toLocaleString();
  if (dash.kpis.peak_user) {
    document.getElementById('kpi-peak-name').textContent  = dash.kpis.peak_user.name;
    document.getElementById('kpi-peak-power').textContent = dash.kpis.peak_user.power_kw + ' kW';
  }

  // System power trend chart
  destroyChart('power-trend');
  const trendCtx = document.getElementById('chart-power-trend').getContext('2d');
  charts['power-trend'] = new Chart(trendCtx, {
    type: 'line',
    data: {
      labels: dash.system_power_trend.map(r => formatTimestamp(r.timestamp)),
      datasets: [{
        label: 'System Power (kW)',
        data: dash.system_power_trend.map(r => r.total_power_kw),
        borderColor: '#3b82f6',
        backgroundColor: 'rgba(59,130,246,0.1)',
        fill: true,
        tension: 0.4,
        pointRadius: 0,
        borderWidth: 2,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 8 } },
        y: { beginAtZero: true, title: { display: true, text: 'kW' } },
      },
    },
  });

  // User consumption chart
  destroyChart('user-consumption');
  const uc = dash.user_consumption_today;
  const ucCtx = document.getElementById('chart-user-consumption').getContext('2d');
  charts['user-consumption'] = new Chart(ucCtx, {
    type: 'bar',
    data: {
      labels: uc.map(r => r.name),
      datasets: [{
        label: 'kWh Today',
        data: uc.map(r => r.total_kwh),
        backgroundColor: USER_COLORS,
        borderRadius: 6,
      }],
    },
    options: {
      indexAxis: 'y',
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { beginAtZero: true, title: { display: true, text: 'kWh' } },
        y: { grid: { display: false } },
      },
    },
  });

  // Summary table
  if (summary) {
    const tbody = document.getElementById('summary-tbody');
    tbody.innerHTML = summary.map(r => `
      <tr>
        <td><strong>${r.display_name}</strong></td>
        <td><span style="font-size:.78rem;background:#f1f5f9;padding:2px 8px;border-radius:4px">${r.profile_type}</span></td>
        <td>${r.total_readings.toLocaleString()}</td>
        <td>${r.total_kwh}</td>
        <td>${r.avg_power_kw}</td>
        <td>${r.peak_power_kw}</td>
        <td style="font-size:.82rem;color:#64748b">${r.last_reading || '—'}</td>
      </tr>`).join('');
  }
}

// ─── Live Monitor ─────────────────────────────────────────────────────────────
async function loadMonitor() {
  const data = await GET('/electricity/latest');
  if (!data) return;

  document.getElementById('monitor-last-update').textContent =
    new Date().toLocaleTimeString('en-US', { hour12: false });

  // Current power bar chart
  destroyChart('current-power');
  const cpCtx = document.getElementById('chart-current-power').getContext('2d');
  charts['current-power'] = new Chart(cpCtx, {
    type: 'bar',
    data: {
      labels: data.map(r => r.display_name),
      datasets: [{
        label: 'Power (kW)',
        data: data.map(r => r.power_kw),
        backgroundColor: USER_COLORS,
        borderRadius: 4,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { display: false }, ticks: { font: { size: 11 } } },
        y: { beginAtZero: true, title: { display: true, text: 'kW' } },
      },
    },
  });

  // Table
  const tbody = document.getElementById('monitor-tbody');
  tbody.innerHTML = data.map(r => {
    const kw = r.power_kw;
    let dotClass = 'power-low';
    let statusText = 'Low';
    if (kw >= 3)      { dotClass = 'power-peak';   statusText = 'Peak'; }
    else if (kw >= 2) { dotClass = 'power-high';   statusText = 'High'; }
    else if (kw >= 1) { dotClass = 'power-medium'; statusText = 'Medium'; }
    return `
      <tr>
        <td><strong>${r.display_name}</strong></td>
        <td style="font-size:.85rem">${r.location}</td>
        <td><span style="font-size:.78rem;background:#f1f5f9;padding:2px 8px;border-radius:4px">${r.profile_type}</span></td>
        <td style="font-size:.82rem;color:#64748b">${r.timestamp}</td>
        <td>${r.usage_kwh.toFixed(4)}</td>
        <td><strong>${r.power_kw.toFixed(4)}</strong></td>
        <td><span class="power-dot ${dotClass}"></span>${statusText}</td>
      </tr>`;
  }).join('');
}

function startMonitor() {
  stopMonitor();
  monitorInterval = setInterval(loadMonitor, 30000);
}

function stopMonitor() {
  if (monitorInterval) { clearInterval(monitorInterval); monitorInterval = null; }
}

// ─── Analysis ─────────────────────────────────────────────────────────────────
async function loadSimUsers() {
  simUsers = await GET('/electricity/sim-users') || [];
  const sel = document.getElementById('analysis-user');
  sel.innerHTML = '<option value="">Select a user…</option>' +
    simUsers.map(u => `<option value="${u.user_id}">${u.display_name} (${u.profile_type})</option>`).join('');
}

async function loadAnalysis() {
  const userId = parseInt(document.getElementById('analysis-user').value);
  const hours  = parseInt(document.getElementById('analysis-hours').value);
  if (!userId) { toast('Please select a user first', 'info'); return; }

  const user = simUsers.find(u => u.user_id === userId);
  const [ts, hourly] = await Promise.all([
    GET(`/electricity/timeseries?sim_user_id=${userId}&hours=${hours}`),
    GET(`/electricity/hourly?sim_user_id=${userId}`),
  ]);
  if (!ts || !hourly) return;

  document.getElementById('analysis-placeholder').classList.add('d-none');
  document.getElementById('analysis-charts').classList.remove('d-none');

  document.getElementById('ts-chart-title').innerHTML =
    `<i class="fas fa-chart-line"></i>&nbsp; Power Over Time — ${user.display_name} (last ${hours}h)`;
  document.getElementById('hourly-chart-title').innerHTML =
    `<i class="fas fa-chart-bar"></i>&nbsp; Hourly kWh Today — ${user.display_name}`;

  // Timeseries chart
  destroyChart('timeseries');
  const tsCtx = document.getElementById('chart-timeseries').getContext('2d');
  charts['timeseries'] = new Chart(tsCtx, {
    type: 'line',
    data: {
      labels: ts.map(r => formatTimestamp(r.timestamp)),
      datasets: [{
        label: 'Power (kW)',
        data: ts.map(r => r.power_kw),
        borderColor: USER_COLORS[userId % USER_COLORS.length],
        backgroundColor: hexToRgba(USER_COLORS[userId % USER_COLORS.length], 0.1),
        fill: true, tension: 0.4, pointRadius: 0, borderWidth: 2,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 10 } },
        y: { beginAtZero: true, title: { display: true, text: 'kW' } },
      },
    },
  });

  // Hourly chart
  destroyChart('hourly');
  const hCtx = document.getElementById('chart-hourly').getContext('2d');
  charts['hourly'] = new Chart(hCtx, {
    type: 'bar',
    data: {
      labels: hourly.map(r => `${String(r.hour).padStart(2,'0')}:00`),
      datasets: [{
        label: 'kWh',
        data: hourly.map(r => r.total_kwh),
        backgroundColor: hexToRgba(USER_COLORS[userId % USER_COLORS.length], 0.8),
        borderRadius: 4,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { title: { display: true, text: 'Hour of Day' } },
        y: { beginAtZero: true, title: { display: true, text: 'kWh' } },
      },
    },
  });
}

function hexToRgba(hex, alpha) {
  const r = parseInt(hex.slice(1,3),16);
  const g = parseInt(hex.slice(3,5),16);
  const b = parseInt(hex.slice(5,7),16);
  return `rgba(${r},${g},${b},${alpha})`;
}

// ─── User Management ──────────────────────────────────────────────────────────
async function loadUsers() {
  const users = await GET('/users');
  if (!users) return;
  const tbody = document.getElementById('users-tbody');
  tbody.innerHTML = users.map(u => `
    <tr>
      <td style="color:#94a3b8">${u.id}</td>
      <td><strong>${u.username}</strong></td>
      <td style="font-size:.85rem">${u.email}</td>
      <td><span class="badge-role badge-${u.role}">${u.role}</span></td>
      <td><span class="${u.is_active ? 'badge-active' : 'badge-inactive'}" style="font-size:.75rem;padding:2px 8px;border-radius:99px;font-weight:600">
        ${u.is_active ? 'Active' : 'Inactive'}
      </span></td>
      <td style="font-size:.82rem;color:#64748b">${u.created_at}</td>
      <td>
        <div style="display:flex;gap:4px">
          <button class="btn btn-outline btn-sm" title="Edit" onclick="openUserModal(${JSON.stringify(u).replace(/"/g,'&quot;')})">
            <i class="fas fa-pen"></i>
          </button>
          <button class="btn btn-outline btn-sm" title="Reset Password" onclick="openResetPasswordModal(${u.id},'${u.username}')">
            <i class="fas fa-key"></i>
          </button>
          ${u.id !== currentUser.id ? `
          <button class="btn btn-outline btn-sm" title="Delete" style="color:#ef4444" onclick="openDeleteModal(${u.id},'${u.username}')">
            <i class="fas fa-trash"></i>
          </button>` : ''}
        </div>
      </td>
    </tr>`).join('');
}

// ── Add / Edit user modal ──
function openUserModal(user = null) {
  const isEdit = !!user;
  document.getElementById('user-modal-title').innerHTML =
    isEdit ? '<i class="fas fa-pen"></i>&nbsp; Edit User' : '<i class="fas fa-user-plus"></i>&nbsp; Add User';
  document.getElementById('uf-submit-btn').textContent = isEdit ? 'Save Changes' : 'Create User';

  document.getElementById('user-form-id').value    = user?.id ?? '';
  document.getElementById('uf-username').value     = user?.username ?? '';
  document.getElementById('uf-username').disabled  = isEdit;
  document.getElementById('uf-email').value        = user?.email ?? '';
  document.getElementById('uf-password').value     = '';
  document.getElementById('uf-password').required  = !isEdit;
  document.getElementById('uf-password-hint').textContent = isEdit ? 'Leave blank to keep current password.' : '';
  document.getElementById('uf-role').value         = user?.role ?? 'user';
  document.getElementById('uf-active-group').style.display = isEdit ? '' : 'none';
  if (isEdit) document.getElementById('uf-active').checked = !!user.is_active;
  document.getElementById('uf-error').classList.add('d-none');
  openModal('modal-user');
}

document.getElementById('user-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const errEl = document.getElementById('uf-error');
  errEl.classList.add('d-none');
  const id       = document.getElementById('user-form-id').value;
  const password = document.getElementById('uf-password').value;
  const isEdit   = !!id;

  try {
    if (isEdit) {
      const body = {
        email:     document.getElementById('uf-email').value,
        role:      document.getElementById('uf-role').value,
        is_active: document.getElementById('uf-active').checked,
      };
      await PUT(`/users/${id}`, body);
      if (password) await POST(`/users/${id}/reset-password`, { new_password: password });
      toast('User updated successfully', 'success');
    } else {
      await POST('/users', {
        username: document.getElementById('uf-username').value.trim(),
        email:    document.getElementById('uf-email').value,
        password,
        role:     document.getElementById('uf-role').value,
      });
      toast('User created successfully', 'success');
    }
    closeModal('modal-user');
    loadUsers();
  } catch (err) {
    errEl.textContent = err.detail || 'An error occurred';
    errEl.classList.remove('d-none');
  }
});

// ── Reset password modal ──
function openResetPasswordModal(id, username) {
  document.getElementById('rp-user-id').value  = id;
  document.getElementById('rp-username').textContent = username;
  document.getElementById('rp-password').value = '';
  document.getElementById('rp-error').classList.add('d-none');
  openModal('modal-reset-password');
}

document.getElementById('reset-password-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const id  = document.getElementById('rp-user-id').value;
  const pwd = document.getElementById('rp-password').value;
  const errEl = document.getElementById('rp-error');
  errEl.classList.add('d-none');
  try {
    await POST(`/users/${id}/reset-password`, { new_password: pwd });
    toast('Password reset successfully', 'success');
    closeModal('modal-reset-password');
  } catch (err) {
    errEl.textContent = err.detail || 'An error occurred';
    errEl.classList.remove('d-none');
  }
});

// ── Delete modal ──
function openDeleteModal(id, username) {
  document.getElementById('delete-username').textContent = username;
  const btn = document.getElementById('confirm-delete-btn');
  btn.onclick = async () => {
    try {
      await DELETE(`/users/${id}`);
      toast('User deleted', 'success');
      closeModal('modal-confirm-delete');
      loadUsers();
    } catch (err) {
      toast(err.detail || 'Delete failed', 'error');
    }
  };
  openModal('modal-confirm-delete');
}

// ── Change own password modal ──
function openChangePasswordModal() { openModal('modal-change-password'); }

document.getElementById('change-password-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const errEl = document.getElementById('cp-error');
  errEl.classList.add('d-none');
  try {
    await POST('/auth/change-password', {
      current_password: document.getElementById('cp-current').value,
      new_password:     document.getElementById('cp-new').value,
    });
    toast('Password changed successfully', 'success');
    closeModal('modal-change-password');
    document.getElementById('cp-current').value = '';
    document.getElementById('cp-new').value = '';
  } catch (err) {
    errEl.textContent = err.detail || 'An error occurred';
    errEl.classList.remove('d-none');
  }
});

// ── Close modal on overlay click ──
document.querySelectorAll('.modal-overlay').forEach(overlay => {
  overlay.addEventListener('click', e => {
    if (e.target === overlay) overlay.classList.remove('open');
  });
});

// ─── Init ─────────────────────────────────────────────────────────────────────
async function init() {
  if (!token) { return; }  // login page shown by default
  try {
    const me = await GET('/auth/me');
    if (!me) return;
    currentUser = me;
    showApp();
    navigate('dashboard');
  } catch {
    localStorage.removeItem('token');
  }
}

init();
