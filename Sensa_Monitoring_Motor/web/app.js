const byId = id => document.getElementById(id);
const setText = (id, value) => {
  const element = byId(id);
  if (element.textContent !== value) element.textContent = value;
};
const pages = {
  overview: ['Overview motor', 'Pantau pembacaan, koneksi, dan kondisi aset.'],
  detail: ['Detail peralatan', 'Lihat pembacaan terakhir dan sumber tiap parameter.'],
  alarms: ['Alarm / Event', 'Periksa kondisi abnormal dan status tindak lanjut.'],
  history: ['Tren historis', 'Telusuri rekaman bertimestamp yang tersimpan di SQLite.'],
};
const labels = {normal: 'Normal', warning: 'Warning', critical: 'Critical', info: 'Info', unknown: 'Menunggu'};
const scenarioControl = byId('scenario');
const minutesControl = byId('minutes');
const localClock = new Intl.DateTimeFormat('id-ID', {timeStyle: 'medium'});
const localStamp = new Intl.DateTimeFormat('id-ID', {dateStyle: 'short', timeStyle: 'medium'});
let page;
let requestRunning = false;
let mutationRunning = false;
let eventSignature = '';
let currentStatus;
let currentHistory;

async function api(url, data) {
  const options = data === undefined ? {cache: 'no-store'} : {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(data),
  };
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || 'Backend gagal merespons.');
  return payload;
}

function route() {
  const hash = location.hash.slice(1);
  page = Object.hasOwn(pages, hash) ? hash : 'overview';
  const [title, description] = pages[page];
  setText('breadcrumb', page === 'overview' ? 'Overview' : title);
  setText('page-title', title);
  setText('page-description', description);
  for (const id of Object.keys(pages)) byId(id).hidden = id !== page;
  for (const link of document.querySelectorAll('nav a')) {
    if (link.hash === '#' + page) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  if (page === 'history' && currentHistory) drawHistory(currentHistory);
  if (currentStatus) renderStatus(currentStatus);
  refresh();
}

function showError(message) {
  const alert = byId('api-error');
  alert.hidden = !message;
  setText('api-error', message);
}

function plot(id, points, from, to, series, options = {}) {
  const canvas = byId(id);
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (width < 90 || height < 75) return;
  const dpi = window.devicePixelRatio || 1;
  const pixelWidth = Math.round(width * dpi);
  const pixelHeight = Math.round(height * dpi);
  if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
    canvas.width = pixelWidth;
    canvas.height = pixelHeight;
  }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpi, 0, 0, dpi, 0, 0);
  ctx.clearRect(0, 0, width, height);
  ctx.font = '12px system-ui';
  ctx.fillStyle = '#4d655b';
  if (!points.some(point => series.some(([key]) => Number.isFinite(point[key])))) {
    ctx.textAlign = 'center';
    ctx.fillText('Belum ada data pada rentang ini.', width / 2, height / 2);
    return;
  }

  const values = points.flatMap(point => series.map(([key]) => point[key])).filter(Number.isFinite);
  let [low, high] = options.range || [Math.min(...values), Math.max(...values)];
  if (!options.range) {
    const padding = Math.max(options.minPadding || 1, (high - low) * 0.1);
    low -= padding;
    high += padding;
  }
  const left = 55, right = width - 18, top = 14, bottom = height - 31;
  const x = t => left + (t - from) / (to - from) * (right - left);
  const y = value => bottom - (value - low) / (high - low) * (bottom - top);
  ctx.lineWidth = 1;
  ctx.strokeStyle = '#e0ebe4';
  ctx.textAlign = 'right';
  const decimals = options.decimals ?? 1;
  for (let i = 0; i <= 4; i++) {
    const value = low + (high - low) * i / 4;
    const dy = y(value);
    ctx.beginPath();
    ctx.moveTo(left, dy);
    ctx.lineTo(right, dy);
    ctx.stroke();
    ctx.fillText(value.toFixed(decimals), left - 8, dy + 4);
  }
  const ticks = width < 420 ? 2 : 5;
  for (let i = 0; i <= ticks; i++) {
    const time = from + (to - from) * i / ticks;
    const dx = x(time);
    ctx.beginPath();
    ctx.moveTo(dx, top);
    ctx.lineTo(dx, bottom);
    ctx.stroke();
    ctx.textAlign = i === ticks ? 'right' : i === 0 ? 'left' : 'center';
    const label = options.live ? (i === ticks ? 'Sekarang' : Math.round((time - to) / 1000) + ' s')
      : localClock.format(time);
    ctx.fillText(label, dx, bottom + 19);
  }
  ctx.save();
  ctx.beginPath();
  ctx.rect(left, top, right - left, bottom - top);
  ctx.clip();
  ctx.lineWidth = 2;
  for (const [key, color] of series) {
    ctx.strokeStyle = color;
    ctx.beginPath();
    let previous = null;
    points.forEach(point => {
      if (!Number.isFinite(point[key])) { previous = null; return; }
      const px = x(point.time_ms), py = y(point[key]);
      if (!previous || point.time_ms - previous.time_ms > (options.gapMs || 5500)) {
        ctx.moveTo(px, py);
      } else {
        ctx.lineTo(px, py);
      }
      previous = point;
    });
    ctx.stroke();
    const last = points.filter(point => Number.isFinite(point[key])).at(-1);
    if (!last) continue;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(x(last.time_ms), y(last[key]), 2.5, 0, 2 * Math.PI);
    ctx.fill();
  }
  ctx.restore();
}

function renderStatus(status) {
  currentStatus = status;
  const live = status.source === 'esp32';
  const fresh = status.connection === 'online' && !status.stale;
  const sample = fresh ? status.latest : null;
  const fmt = (key, digits, suffix = '') => Number.isFinite(sample?.[key]) ? sample[key].toFixed(digits) + suffix : '—';
  const mode = live ? 'ESP32 USB · DATA ASLI' : 'SIMULASI';
  setText('source-tag', mode);
  setText('device-source', 'Trainer motor DC · ' + (live ? 'ESP32 USB' : 'simulasi'));
  setText('footer-source', (live ? 'Data sensor asli' : 'Data simulasi') + ' · SQLite');
  byId('scenario-panel').hidden = live;
  setText('link-state', fresh ? (live ? 'Online · ' + status.port : 'Online · simulasi') :
    status.connection === 'offline' ? 'Offline' : 'Menunggu data sensor');
  byId('link-state').dataset.tone = fresh ? 'normal' : 'offline';
  setText('overview-state', live ? (status.message + ' MPU: ' + (status.mpu_online ? 'aktif' : 'belum terbaca') +
    ' · Suhu: ' + (status.temp_online ? 'aktif' : 'belum terbaca')) :
    fresh ? 'Simulator mengirim data ke SQLite.' : 'Simulator tidak mengirim sampel baru.');
  byId('serial-diagnostic').hidden = !live || !status.diagnostic || (status.mpu_online && status.temp_online);
  setText('serial-diagnostic', status.diagnostic || '');
  setText('last-sample', status.latest ? localStamp.format(status.latest.time_ms) : '—');
  setText('detail-last', status.latest ? localStamp.format(status.latest.time_ms) : '—');
  setText('temp', fmt('temperature_c', 1));
  setText('rms', fmt('vibration_rms', 2));
  setText('rpm', fmt('rpm', 0));
  setText('active-count', String(status.active_alarms));
  setText('detail-acc', Number.isFinite(sample?.x) ? [sample.x, sample.y, sample.z].map(value => value.toFixed(2)).join(' / ') + ' m/s²' : '—');
  setText('detail-temp', fmt('temperature_c', 1, ' °C'));
  setText('detail-rms', fmt('vibration_rms', 2, ' m/s² RMS'));
  setText('detail-rpm', fmt('rpm', 0, ' RPM'));
  setText('temp-source', live ? (status.temp_online ? 'DS18B20 · aktif' : 'DS18B20 · belum terbaca') : 'Data simulasi');
  setText('rms-source', live ? (status.mpu_online ? 'MPU · RMS jendela 1 s' : 'MPU · belum terbaca') : 'Nilai simulasi');
  setText('rpm-source', live ? 'Tidak ada sensor RPM' : 'Data simulasi');
  setText('chart-source', (live ? 'Data MPU asli' : 'Data simulasi') + ' · 10 detik terakhir');
  setText('detail-mode', live ? 'USB serial · ' + status.port : 'Simulasi');
  setText('detail-operation', live ? 'Status motor belum diukur' : 'Motor berjalan (skenario)');
  setText('acc-detail-source', live ? 'MPU6050/6500 · USB' : 'Simulasi modul MPU');
  setText('temp-detail-source', live ? 'DS18B20 · USB' : 'Simulasi DS18B20');
  setText('rms-detail-source', live ? 'RMS akselerasi dinamis · 1 s' : 'Nilai dari simulator');
  setText('rpm-detail-source', live ? 'Tidak tersedia' : 'Skenario RPM simulasi');
  if (!mutationRunning && !live) scenarioControl.value = status.scenario;
  const severity = sample?.severity;
  const waiting = !sample || severity === 'unknown';
  byId('alarm-banner').dataset.kind = waiting || severity === 'warning' ? 'wait' : severity === 'critical' ? 'critical' : 'ready';
  setText('alarm-label', waiting ? (status.connection === 'offline' ? 'OFFLINE' : 'MENUNGGU DATA') : (labels[severity] || 'Menunggu').toUpperCase());
  setText('alarm-message', waiting ? 'Menunggu sampel sensor valid. Tidak menggunakan data simulasi pengganti.' :
    live ? 'Evaluasi hanya sensor yang terbaca, berdasarkan ambang demo yang belum divalidasi.' :
    severity === 'normal' ? 'Pembacaan simulasi berada dalam ambang demo.' :
    status.scenarios[status.scenario] + ' terdeteksi. Lihat Alarm / Event.');
  if (page === 'overview') plot('live-chart', status.points, status.server_ms - 10000, status.server_ms,
    [['x', '#138168'], ['y', '#366ed4'], ['z', '#af6912']], {range: live ? [-22, 22] : [-12, 12], live: true, gapMs: live ? 350 : 2600});
}

function drawHistory(history) {
  currentHistory = history;
  setText('history-context', history.points.length + (history.source === 'esp32' ? ' rekaman sensor asli · ' : ' sampel simulasi · ') + history.minutes + ' menit terakhir');
  plot('history-temp', history.points, history.start_ms, history.end_ms, [['temperature_c', '#b35334']]);
  plot('history-rms', history.points, history.start_ms, history.end_ms, [['vibration_rms', '#138168']], {minPadding: 0.2});
  plot('history-rpm', history.points, history.start_ms, history.end_ms, [['rpm', '#366ed4']], {minPadding: 30, decimals: 0});
}

function addRow(body, cells) {
  const row = body.insertRow();
  for (const value of cells) {
    const cell = row.insertCell();
    if (typeof value === 'string') cell.textContent = value;
    else if (value) cell.append(value);
  }
  return row;
}

function renderEvents(result) {
  const signature = JSON.stringify(result);
  if (signature === eventSignature) return;
  eventSignature = signature;
  const eventBody = byId('events');
  const ruleBody = byId('rules');
  const selectedAck = document.activeElement?.dataset?.ack;
  eventBody.replaceChildren();
  ruleBody.replaceChildren();
  if (!result.events.length) {
    const row = addRow(eventBody, [currentStatus?.source === 'esp32' ? 'Belum ada alarm atau event sensor.' : 'Belum ada alarm atau event. Coba skenario abnormal dari Overview.']);
    row.cells[0].colSpan = 5;
  }
  for (const event of result.events) {
    const tag = document.createElement('span');
    tag.className = 'tag';
    tag.dataset.tone = event.severity;
    tag.textContent = labels[event.severity];
    let status = event.severity === 'info' ? 'Tercatat' : event.cleared_ms ? 'Pulih' : 'Aktif';
    if (event.acknowledged_ms) status += ' · Diakui ' + localClock.format(event.acknowledged_ms);
    const value = event.value === null ? '' : ' · ' + event.value + ' ' + event.unit;
    let action = '—';
    if (event.severity !== 'info' && !event.cleared_ms && !event.acknowledged_ms) {
      action = document.createElement('button');
      action.type = 'button';
      action.className = 'action';
      action.dataset.ack = String(event.id);
      action.textContent = 'Akui alarm';
      action.setAttribute('aria-label', 'Akui alarm: ' + event.title);
    }
    addRow(eventBody, [localStamp.format(event.time_ms), event.title + value, tag, status, action]);
    if (selectedAck && typeof action !== 'string' && action.dataset.ack === selectedAck) action.focus();
  }
  for (const rule of result.rules) {
    const sign = rule.direction === 'high' ? '≥ ' : '≤ ';
    addRow(ruleBody, [rule.name, sign + rule.warning + ' ' + rule.unit, sign + rule.critical + ' ' + rule.unit]);
  }
}

async function refresh() {
  if (requestRunning || mutationRunning) return;
  requestRunning = true;
  const currentPage = page;
  const minutes = Number(minutesControl.value);
  try {
    const [status, details] = await Promise.all([
      api('/api/status'),
      currentPage === 'alarms' ? api('/api/events')
        : currentPage === 'history' ? api('/api/history?minutes=' + minutes) : null,
    ]);
    if (mutationRunning) return;
    showError('');
    renderStatus(status);
    if (page === currentPage && details) {
      if (page === 'alarms') renderEvents(details);
      if (page === 'history' && Number(minutesControl.value) === minutes) drawHistory(details);
    }
  } catch {
    showError('Backend lokal tidak merespons. Cek jendela terminal, lalu muat ulang halaman.');
    setText('link-state', 'Backend offline');
    setText('alarm-label', 'OFFLINE');
    setText('alarm-message', 'Tampilan terakhir bisa kedaluwarsa.');
    for (const id of ['temp', 'rms', 'rpm', 'detail-acc', 'detail-temp', 'detail-rms', 'detail-rpm']) setText(id, '—');
    byId('alarm-banner').dataset.kind = 'wait';
    byId('link-state').dataset.tone = 'offline';
  } finally {
    requestRunning = false;
  }
}

async function change(path, data, control) {
  if (mutationRunning) return;
  mutationRunning = true;
  control.disabled = true;
  let error;
  try {
    await api(path, data);
  } catch (reason) {
    error = reason;
  } finally {
    control.disabled = false;
    mutationRunning = false;
  }
  if (error) showError(error.message);
  else refresh();
}

scenarioControl.addEventListener('change', () => change('/api/scenario', {scenario: scenarioControl.value}, scenarioControl));
minutesControl.addEventListener('change', refresh);
byId('events').addEventListener('click', event => {
  const button = event.target.closest('button[data-ack]');
  if (button) change('/api/acknowledge', {id: Number(button.dataset.ack)}, button);
});
window.addEventListener('hashchange', route);
window.addEventListener('resize', () => {
  if (page === 'history' && currentHistory) drawHistory(currentHistory);
  if (page === 'overview' && currentStatus) renderStatus(currentStatus);
});
route();
setInterval(refresh, 1000);
