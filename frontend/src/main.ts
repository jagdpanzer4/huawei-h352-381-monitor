import { ApiClient, ApiError, type DeviceInformation, type Incident, type StatusResponse, type TrafficResponse } from './api';
import {
  buildDailyTrafficMetrics,
  buildTelemetrySnapshot,
  formatDeviceUptime,
  formatTrafficAmount,
  isSnapshotStale,
  renderDashboardCharts,
  transformDashboardData,
  type DashboardChartController,
  type DashboardChartData,
  type SnapshotMetric,
  type TelemetryMetric,
} from './charts';
import { availableRanges, rangeBounds, selectDefaultRange } from './ranges';
import { TabSession } from './session';
import './style.css';

const app = document.querySelector<HTMLElement>('#app');
if (!app) throw new Error('Dashboard root is missing.');

app.innerHTML = `
  <main class="shell">
    <header class="topbar">
      <a class="brand" href="#" aria-label="Huiwatch dashboard">
        <span class="brand-mark" aria-hidden="true"><span></span></span>
        <span class="brand-copy"><strong>HUIWATCH</strong><small>LOCAL NETWORK MONITOR</small></span>
      </a>
      <div class="topbar-actions">
        <span class="local-indicator"><span aria-hidden="true"></span> PRIVATE LAN</span>
        <button id="refresh-button" class="button button-quiet" type="button" hidden>Refresh</button>
        <button id="signout-button" class="button button-quiet" type="button" hidden>Disconnect</button>
        <button id="reconnect-button" class="button button-reconnect" type="button" hidden>Reconnect network</button>
        <button id="reboot-button" class="button button-reboot" type="button" hidden>Reboot device</button>
      </div>
    </header>

    <section id="auth-panel" class="auth-panel" aria-labelledby="auth-title">
      <div class="auth-icon" aria-hidden="true">⌁</div>
      <p class="eyebrow">SECURE LOCAL ACCESS</p>
      <h1 id="auth-title">Your network, in view.</h1>
      <p class="auth-copy">Enter your API token to open the private modem dashboard. It is saved for this browser tab and sent only to this service.</p>
      <form id="token-form" class="token-form">
        <label for="api-token">API token</label>
        <div class="token-control">
          <input id="api-token" name="token" type="password" autocomplete="off" spellcheck="false" autocapitalize="off" required aria-describedby="token-help auth-error" />
          <button class="button button-primary" type="submit">Connect <span aria-hidden="true">↗</span></button>
        </div>
        <p id="token-help" class="field-help">Your service administrator can provide this token.</p>
        <p id="auth-error" class="form-error" role="alert" hidden></p>
      </form>
      <p class="security-note"><span aria-hidden="true">●</span> No cloud relay · Tab session</p>
    </section>

    <section id="dashboard" hidden aria-labelledby="page-title">
      <div class="page-heading">
        <div>
          <p class="eyebrow">HOME NETWORK · LIVE TELEMETRY</p>
          <h1 id="page-title">Connection overview</h1>
          <p id="last-sample" class="subheading">Waiting for the first sample…</p>
        </div>
        <div class="status-chip" id="service-status"><span class="status-dot" aria-hidden="true"></span><span>Connecting</span></div>
      </div>

      <div id="data-error" class="error-banner" role="status" hidden></div>
      <div id="session-warning" class="error-banner" role="status" hidden></div>

      <section class="status-grid" aria-label="Current connection status">
        <article class="status-card">
          <div class="card-heading"><span class="status-icon modem-icon" aria-hidden="true">⌂</span><span>MODEM LINK</span></div>
          <p class="status-value" id="modem-status">Unavailable</p>
          <p class="card-caption">Local connection to modem</p>
          <p class="card-caption">Device uptime: <strong id="device-uptime">Unavailable</strong></p>
        </article>
        <article class="status-card">
          <div class="card-heading"><span class="status-icon internet-icon" aria-hidden="true">◎</span><span>INTERNET</span></div>
          <p class="status-value" id="internet-status">Unavailable</p>
          <p class="card-caption">External connectivity probes</p>
          <dl class="traffic-summary" aria-label="Internet traffic volume">
            <div><dt>Today</dt><dd id="traffic-today">Unavailable</dd></div>
            <div><dt>This month</dt><dd id="traffic-month">Unavailable</dd></div>
          </dl>
          <p class="card-caption">Europe/Warsaw · partial = incomplete data</p>
        </article>
        <article class="status-card signal-card">
          <div class="card-heading"><span class="status-icon signal-icon" aria-hidden="true">⌁</span><span>RADIO SNAPSHOT</span></div>
          <div id="signal-snapshot" class="signal-snapshot"><span class="card-caption">Radio metrics unavailable</span></div>
        </article>
      </section>

      <section class="panel device-panel" aria-labelledby="device-title">
        <div class="panel-heading">
          <div><p class="eyebrow">MODEM</p><h2 id="device-title">Device information</h2></div>
          <button id="acknowledge-device" class="button button-quiet" type="button" hidden>Acknowledge changes</button>
        </div>
        <p id="device-read-at" class="card-caption">Device information unavailable</p>
        <dl id="device-information" class="device-information"></dl>
      </section>

      <section class="panel telemetry-panel" aria-labelledby="telemetry-title">
        <div class="panel-heading">
          <div>
            <p class="eyebrow">HISTORY</p>
            <h2 id="telemetry-title">Telemetry</h2>
          </div>
          <div class="export-actions" aria-label="Export CSV">
            <button class="button button-quiet export-button" data-export="samples" type="button">Export samples CSV</button>
            <button class="button button-quiet export-button" data-export="incidents" type="button">Export incidents CSV</button>
          </div>
        </div>
        <div class="range-row">
          <div class="range-controls" role="group" aria-label="Telemetry time range">
            <button class="range-button" data-hours="1" type="button" aria-pressed="false">1H</button>
            <button class="range-button" data-hours="6" type="button" aria-pressed="false">6H</button>
            <button class="range-button" data-hours="24" type="button" aria-pressed="true">24H</button>
            <button class="range-button" data-hours="168" type="button" aria-pressed="false">7D</button>
            <button class="range-button" data-hours="720" type="button" aria-pressed="false">30D</button>
          </div>
          <p id="range-caption" class="range-caption">Last 24 hours · local time</p>
        </div>
        <div class="telemetry-workbench">
          <fieldset id="metric-controls" class="metric-controls">
            <legend>Telemetry metrics</legend>
            <details class="radio-help">
              <summary aria-label="Help explaining radio parameters">ⓘ Radio parameter help</summary>
              <div class="radio-help-bubble">
                <p><strong>RSRP:</strong> signal power from the serving cell; less negative is generally stronger.</p>
                <p><strong>RSRQ:</strong> signal quality, affected by interference and load; less negative is generally better.</p>
                <p><strong>RSSI:</strong> total received power, including interference; a stronger value alone does not guarantee quality.</p>
                <p><strong>SINR:</strong> signal compared with interference and noise; higher is generally better.</p>
                <p><strong>CQI:</strong> reported channel quality; higher generally permits faster transmission.</p>
              </div>
            </details>
            <div id="radio-metric-controls" class="metric-group"></div>
            <div id="transfer-metric-controls" class="metric-group"></div>
          </fieldset>
          <div class="telemetry-chart-column">
            <div class="telemetry-chart-scroll">
              <div id="telemetry-chart" class="chart chart-telemetry" role="img"
                aria-label="Selected modem radio and data transfer metrics"></div>
            </div>
          </div>
        </div>
        <div class="chart-section connectivity-section">
          <div class="chart-title"><h3>Reachability</h3><span>Modem and independent internet probes</span></div>
          <div id="connectivity-chart" class="chart chart-connectivity" role="img" aria-label="Availability lanes for modem and individual internet probes"></div>
        </div>
        <p class="chart-footnote"><span class="legend-line" aria-hidden="true"></span> Incident start <span class="legend-recovery" aria-hidden="true"></span> Recovery · Unavailable or missing readings are shown as gaps</p>
      </section>

      <section class="panel incidents-panel" aria-labelledby="incidents-title">
        <div class="panel-heading">
          <div>
            <p class="eyebrow">EVENT LOG</p>
            <h2 id="incidents-title">Incidents &amp; recoveries</h2>
          </div>
          <span id="incident-count" class="count-badge">0 events</span>
        </div>
        <ul id="incident-list" class="incident-list" aria-live="polite"></ul>
      </section>

      <footer class="page-footer"><span>HUIWATCH</span><span>Created by : JagdPanzer ad. 2026</span><span>Data remains on your local network</span></footer>
      <dialog id="reconnect-dialog" aria-labelledby="reconnect-dialog-title" aria-describedby="reconnect-dialog-description">
        <h2 id="reconnect-dialog-title">Reconnect network?</h2>
        <p id="reconnect-dialog-description">The connection may be temporarily unavailable. The current network selection will not be changed.</p>
        <p id="reconnect-output" role="status" aria-live="polite"></p>
        <p id="reconnect-suggestion" hidden>If the connection does not recover, consider rebooting the modem.</p>
        <div class="dialog-actions">
          <button id="reconnect-close" class="button button-quiet" type="button">Cancel</button>
          <button id="reconnect-reboot" class="button button-reboot" type="button" hidden>Reboot device</button>
          <button id="reconnect-confirm" class="button button-primary" type="button">Reconnect</button>
        </div>
      </dialog>
      <dialog id="reboot-dialog" aria-labelledby="reboot-dialog-title" aria-describedby="reboot-dialog-description">
        <h2 id="reboot-dialog-title">Reboot device?</h2>
        <p id="reboot-dialog-description">The modem and internet connection will be temporarily unavailable.</p>
        <p id="reboot-error" class="form-error" role="alert" hidden></p>
        <div class="dialog-actions">
          <button id="reboot-cancel" class="button button-quiet" type="button">Cancel</button>
          <button id="reboot-confirm" class="button button-reboot" type="button">Reboot</button>
        </div>
      </dialog>
    </section>
  </main>
`;

function getElement<T extends HTMLElement>(selector: string): T {
  const element = document.querySelector<T>(selector);
  if (!element) throw new Error(`Missing dashboard element: ${selector}`);
  return element;
}

const authPanel = getElement<HTMLElement>('#auth-panel');
const dashboard = getElement<HTMLElement>('#dashboard');
const tokenForm = getElement<HTMLFormElement>('#token-form');
const tokenInput = getElement<HTMLInputElement>('#api-token');
const authError = getElement<HTMLElement>('#auth-error');
const refreshButton = getElement<HTMLButtonElement>('#refresh-button');
const signoutButton = getElement<HTMLButtonElement>('#signout-button');
const serviceStatus = getElement<HTMLElement>('#service-status');
const dataError = getElement<HTMLElement>('#data-error');
const sessionWarning = getElement<HTMLElement>('#session-warning');
const incidentList = getElement<HTMLUListElement>('#incident-list');
const rangeCaption = getElement<HTMLElement>('#range-caption');
const reconnectButton = getElement<HTMLButtonElement>('#reconnect-button');
const reconnectDialog = getElement<HTMLDialogElement>('#reconnect-dialog');
const reconnectConfirm = getElement<HTMLButtonElement>('#reconnect-confirm');
const reconnectClose = getElement<HTMLButtonElement>('#reconnect-close');
const reconnectReboot = getElement<HTMLButtonElement>('#reconnect-reboot');
const reconnectOutput = getElement<HTMLElement>('#reconnect-output');
const reconnectSuggestion = getElement<HTMLElement>('#reconnect-suggestion');
const rebootButton = getElement<HTMLButtonElement>('#reboot-button');
const rebootDialog = getElement<HTMLDialogElement>('#reboot-dialog');
const rebootConfirm = getElement<HTMLButtonElement>('#reboot-confirm');
const rebootCancel = getElement<HTMLButtonElement>('#reboot-cancel');
const rebootError = getElement<HTMLElement>('#reboot-error');
const acknowledgeDevice = getElement<HTMLButtonElement>('#acknowledge-device');

let client: ApiClient | null = null;
let rangeHours = 24;
let retentionDays: number | null = null;
let chartController: DashboardChartController | null = null;
let currentChartData: DashboardChartData | null = null;
const selectedMetricKeys = new Set<string>();
const knownMetricKeys = new Set<string>();
let metricControlSignature: string | null = null;
let refreshTimer: number | undefined;
let requestSequence = 0;
let warnedOutage = false;
let hoveredMetric: string | null = null;
let focusedMetric: string | null = null;
let deviceInformationRevision: number | null = null;
let lastSnapshotStatus: StatusResponse | null = null;
let lastSnapshotMetrics: SnapshotMetric[] = [];
const tabSession = new TabSession(() => window.sessionStorage);

const rangeLabels = new Map([
  [1, '1 hour'],
  [6, '6 hours'],
  [24, '24 hours'],
  [168, '7 days'],
  [720, '30 days'],
]);

function localDateTime(value: string | null): string {
  if (!value) return 'Unavailable';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return 'Unavailable';
  return parsed.toLocaleString(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  });
}

function displayReachability(value: boolean | null): string {
  if (value === true) return 'Connected';
  if (value === false) return 'Offline';
  return 'Unavailable';
}

function setReachability(element: HTMLElement, value: boolean | null): void {
  element.textContent = displayReachability(value);
  element.classList.toggle('is-online', value === true);
  element.classList.toggle('is-offline', value === false);
  element.classList.toggle('is-unavailable', value === null);
}

function updateServiceStatus(label: string, state: 'online' | 'offline' | 'loading'): void {
  serviceStatus.className = `status-chip state-${state}`;
  const text = serviceStatus.querySelector('span:last-child');
  if (text) text.textContent = label;
}

function renderStatus(status: StatusResponse, metrics: SnapshotMetric[]): void {
  setReachability(getElement('#modem-status'), status.modem_reachable);
  setReachability(getElement('#internet-status'), status.internet_available);
  getElement('#device-uptime').textContent = status.modem_reachable
    ? formatDeviceUptime(status.metrics['device.information.uptime'])
    : 'Unavailable';
  getElement('#last-sample').textContent = status.last_sample_at
    ? `Latest sample · ${localDateTime(status.last_sample_at)}`
    : 'No telemetry sample has been recorded yet';
  renderRadioSnapshot(status, metrics);
}

function renderRadioSnapshot(status: StatusResponse, metrics: SnapshotMetric[]): void {
  const snapshot = getElement('#signal-snapshot');
  snapshot.replaceChildren();
  if (metrics.length === 0) {
    const unavailable = document.createElement('span');
    unavailable.className = 'card-caption';
    unavailable.textContent = 'No variable radio metrics are available for this range.';
    snapshot.append(unavailable);
    return;
  }
  const trendLabels: Record<SnapshotMetric['trend'], string> = {
    'strong-improvement': 'Strong improvement',
    improving: 'Improving',
    stable: 'Stable',
    worsening: 'Worsening',
    'strong-degradation': 'Strong degradation',
    'insufficient-history': 'Insufficient history',
  };
  const levelLabels: Record<SnapshotMetric['level'], string> = {
    'above-typical': 'Above typical',
    typical: 'Typical',
    'below-typical': 'Below typical',
  };
  const nowMs = Date.now();
  for (const metric of metrics) {
    const stale = isSnapshotStale(
      metric.timestamp, status.last_sample_at, status.sample_interval_seconds, nowMs,
    );
    const measuredAt = new Date(metric.timestamp).toLocaleString(undefined, {
      dateStyle: 'short',
      timeStyle: 'medium',
    });
    const item = document.createElement('div');
    item.className = 'snapshot-metric';
    item.setAttribute('role', 'group');
    item.setAttribute(
      'aria-label',
      `${metric.label}: latest value ${metric.value} ${metric.unit}; measured ${measuredAt}; ${stale ? 'stale' : 'current'}; trend ${trendLabels[metric.trend]}; relative level ${levelLabels[metric.level]}`,
    );
    const label = document.createElement('span');
    label.className = 'snapshot-label';
    label.textContent = metric.label;
    const number = document.createElement('strong');
    number.textContent = `${metric.value}${metric.unit ? ` ${metric.unit}` : ''}`;
    const trend = document.createElement('span');
    trend.className = `snapshot-trend trend-${metric.trend}`;
    trend.textContent = trendLabels[metric.trend];
    const level = document.createElement('span');
    level.className = 'snapshot-level';
    level.textContent = levelLabels[metric.level];
    const timestamp = document.createElement('span');
    timestamp.className = stale ? 'snapshot-timestamp snapshot-stale' : 'snapshot-timestamp';
    timestamp.textContent = `${stale ? 'Stale · ' : 'Measured · '}${measuredAt}`;
    item.append(label, number, trend, level, timestamp);
    snapshot.append(item);
  }
}

function renderDeviceInformation(info: DeviceInformation): void {
  deviceInformationRevision = info.revision;
  const labels: Record<string, string> = {
    DeviceName: 'Model', Imei: 'IMEI', SerialNumber: 'Serial number',
    HardwareVersion: 'Hardware version', SoftwareVersion: 'Software version',
    WebUIVersion: 'Web UI version', Iccid: 'ICCID', ProductFamily: 'Product family',
  };
  const container = getElement<HTMLDListElement>('#device-information');
  container.replaceChildren();
  for (const [key, label] of Object.entries(labels)) {
    const value = info.values[key];
    if (value === undefined || value === null || value === '') continue;
    const row = document.createElement('div');
    const term = document.createElement('dt');
    const detail = document.createElement('dd');
    term.textContent = label;
    detail.textContent = String(value);
    detail.classList.toggle('device-changed', info.changed.includes(key));
    row.append(term, detail);
    container.append(row);
  }
  getElement('#device-read-at').textContent = info.read_at
    ? `Last read · ${localDateTime(info.read_at)}`
    : 'Device information unavailable';
  acknowledgeDevice.hidden = info.changed.length === 0;
}

function renderTraffic(traffic: TrafficResponse): void {
  for (const [id, amount] of [['#traffic-today', traffic.today], ['#traffic-month', traffic.month]] as const) {
    getElement(id).textContent =
      `↓ ${formatTrafficAmount(amount.download_bytes, amount.download_partial)} · ` +
      `↑ ${formatTrafficAmount(amount.upload_bytes, amount.upload_partial)}`;
  }
}

function openRebootDialog(outage: boolean): void {
  if (rebootDialog.open) return;
  getElement('#reboot-dialog-title').textContent = outage ? 'Internet unavailable' : 'Reboot device?';
  getElement('#reboot-dialog-description').textContent = outage
    ? 'Both connectivity checks failed twice. Reboot the modem? The connection will be temporarily unavailable.'
    : 'The modem and internet connection will be temporarily unavailable. Reboot the device?';
  rebootError.hidden = true;
  rebootDialog.showModal();
}

function updateOutageWarning(status: StatusResponse): void {
  if (status.internet_available === true) warnedOutage = false;
  if (status.outage_warning && !warnedOutage && !rebootDialog.open && !reconnectDialog.open) {
    warnedOutage = true;
    openRebootDialog(true);
  }
}

function renderIncidents(incidents: Incident[]): void {
  incidentList.replaceChildren();
  const visible = [...incidents]
    .sort(
      (left, right) =>
        Date.parse(right.started_at) - Date.parse(left.started_at),
    )
    .slice(0, 12);
  getElement('#incident-count').textContent =
    `${incidents.length} ${incidents.length === 1 ? 'event' : 'events'}`;

  if (visible.length === 0) {
    const empty = document.createElement('li');
    empty.className = 'incident-empty';
    empty.textContent = 'No incidents in this time range.';
    incidentList.append(empty);
    return;
  }
  for (const incident of visible) {
    const item = document.createElement('li');
    item.className = 'incident-item';
    const marker = document.createElement('span');
    marker.className = `incident-marker ${incident.recovered_at ? 'recovered' : 'open'}`;
    marker.setAttribute('aria-hidden', 'true');
    const detail = document.createElement('div');
    detail.className = 'incident-detail';
    const title = document.createElement('strong');
    title.textContent = incident.incident_type
      ? incident.incident_type[0].toUpperCase() + incident.incident_type.slice(1)
      : 'Network';
    const times = document.createElement('span');
    times.textContent = incident.recovered_at
      ? `${localDateTime(incident.started_at)} — recovered ${localDateTime(incident.recovered_at)}`
      : `${localDateTime(incident.started_at)} — ongoing`;
    const state = document.createElement('span');
    state.className = `incident-state ${incident.recovered_at ? 'recovered' : 'open'}`;
    state.textContent = incident.recovered_at ? 'RECOVERED' : 'ONGOING';
    detail.append(title, times);
    item.append(marker, detail, state);
    incidentList.append(item);
  }
}

function updateRangeControls(): void {
  const available = retentionDays === null ? [] : availableRanges(retentionDays);
  for (const button of document.querySelectorAll<HTMLButtonElement>('.range-button')) {
    const selected = Number(button.dataset.hours) === rangeHours;
    button.setAttribute('aria-pressed', String(selected));
    button.disabled = !available.includes(Number(button.dataset.hours));
  }
  rangeCaption.textContent = `Last ${rangeLabels.get(rangeHours)} · local time`;
}

function currentRange(): [Date, Date] {
  if (retentionDays === null) throw new Error('Retention is not available');
  return rangeBounds(rangeHours, retentionDays);
}

function updateMetricGroupCheckboxes(): void {
  for (const group of ['radio', 'transfer'] as const) {
    const container = getElement<HTMLElement>(`#${group}-metric-controls`);
    const groupMetrics = currentChartData?.telemetryMetrics.filter(
      (metric) => metric.group === group,
    ) ?? [];
    const selectedCount = groupMetrics.filter((metric) =>
      selectedMetricKeys.has(metric.key),
    ).length;
    const groupCheckbox = container.querySelector<HTMLInputElement>(
      '[data-select-group]',
    );
    if (groupCheckbox) {
      groupCheckbox.checked =
        groupMetrics.length > 0 && selectedCount === groupMetrics.length;
      groupCheckbox.indeterminate =
        selectedCount > 0 && selectedCount < groupMetrics.length;
    }
    for (const checkbox of container.querySelectorAll<HTMLInputElement>(
      '[data-metric-key]',
    )) {
      checkbox.checked = selectedMetricKeys.has(checkbox.dataset.metricKey ?? '');
    }
  }
}

function updateChartSelection(): void {
  if (currentChartData) {
    chartController?.update(currentChartData, selectedMetricKeys);
  }
}

function renderMetricControls(metrics: TelemetryMetric[]): void {
  const signature = metrics.map((metric) =>
    `${metric.group}:${metric.key}:${Boolean(metric.partialTimestamps?.length)}`,
  ).join('\0');
  if (signature === metricControlSignature) {
    updateMetricGroupCheckboxes();
    return;
  }
  metricControlSignature = signature;
  const groups = [
    { key: 'radio', label: 'Radio' },
    { key: 'transfer', label: 'Data transfer' },
  ] as const;
  for (const group of groups) {
    const container = getElement<HTMLElement>(`#${group.key}-metric-controls`);
    const groupMetrics = metrics.filter((metric) => metric.group === group.key);
    const headingId = `${group.key}-metrics-title`;
    container.setAttribute('role', 'group');
    container.setAttribute('aria-labelledby', headingId);
    container.replaceChildren();

    const heading = document.createElement('div');
    heading.className = 'metric-group-heading';
    const title = document.createElement('h3');
    title.id = headingId;
    title.textContent = group.label;
    const selectAllLabel = document.createElement('label');
    selectAllLabel.className = 'metric-select-all';
    const selectAll = document.createElement('input');
    selectAll.type = 'checkbox';
    selectAll.dataset.selectGroup = group.key;
    selectAll.setAttribute('aria-label', `Select all ${group.label} metrics`);
    selectAll.disabled = groupMetrics.length === 0;
    selectAllLabel.append(selectAll, document.createTextNode('All'));
    heading.append(title, selectAllLabel);
    container.append(heading);

    if (groupMetrics.length === 0) {
      const empty = document.createElement('p');
      empty.className = 'metric-empty';
      empty.textContent = group.key === 'transfer'
        ? 'Variable transfer data is not yet available.'
        : 'No variable radio metrics are available for this range.';
      container.append(empty);
      continue;
    }

    for (const metric of groupMetrics) {
      const label = document.createElement('label');
      label.className = 'metric-option';
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.dataset.metricKey = metric.key;
      checkbox.setAttribute(
        'aria-label',
        `${metric.label}${metric.unit ? ` (${metric.unit})` : ''}`,
      );
      checkbox.checked = selectedMetricKeys.has(metric.key);
      checkbox.addEventListener('change', () => {
        if (checkbox.checked) selectedMetricKeys.add(metric.key);
        else selectedMetricKeys.delete(metric.key);
        updateMetricGroupCheckboxes();
        updateChartSelection();
      });
      label.addEventListener('mouseenter', () => {
        hoveredMetric = metric.key;
        chartController?.highlight(hoveredMetric);
      });
      label.addEventListener('mouseleave', () => {
        hoveredMetric = null;
        chartController?.highlight(focusedMetric);
      });
      checkbox.addEventListener('focus', () => {
        focusedMetric = metric.key;
        chartController?.highlight(hoveredMetric ?? focusedMetric);
      });
      checkbox.addEventListener('blur', () => {
        focusedMetric = null;
        chartController?.highlight(hoveredMetric);
      });
      label.append(checkbox, document.createTextNode(
        `${metric.label}${metric.partialTimestamps?.length ? ' (partial)' : ''}`,
      ));
      container.append(label);
    }

    selectAll.addEventListener('change', () => {
      for (const metric of groupMetrics) {
        if (selectAll.checked) selectedMetricKeys.add(metric.key);
        else selectedMetricKeys.delete(metric.key);
      }
      updateMetricGroupCheckboxes();
      updateChartSelection();
    });
  }
  updateMetricGroupCheckboxes();
}

function showAuthError(message: string): void {
  authError.textContent = message;
  authError.hidden = false;
  tokenInput.focus();
}

function clearRefreshTimer(): void {
  if (refreshTimer !== undefined) {
    window.clearInterval(refreshTimer);
    refreshTimer = undefined;
  }
}

function showAuthPanel(message?: string): void {
  let clearFailed = false;
  try {
    tabSession.clear();
  } catch {
    clearFailed = true;
  }
  requestSequence += 1;
  client = null;
  retentionDays = null;
  clearRefreshTimer();
  chartController?.dispose();
  chartController = null;
  currentChartData = null;
  dashboard.hidden = true;
  authPanel.hidden = false;
  refreshButton.hidden = true;
  signoutButton.hidden = true;
  reconnectButton.hidden = true;
  rebootButton.hidden = true;
  if (reconnectDialog.open) reconnectDialog.close();
  if (rebootDialog.open) rebootDialog.close();
  warnedOutage = false;
  deviceInformationRevision = null;
  lastSnapshotStatus = null;
  lastSnapshotMetrics = [];
  sessionWarning.hidden = true;
  tokenInput.value = '';
  if (clearFailed) {
    showAuthError(
      `${message ? `${message} ` : ''}The browser could not clear the saved token. Close this tab and clear site data.`,
    );
  } else if (message) showAuthError(message);
  else {
    authError.hidden = true;
    authError.textContent = '';
  }
}

function handleApiError(error: unknown): void {
  if (error instanceof ApiError && error.status === 401) {
    showAuthPanel('Token rejected. Check it and try again.');
    return;
  }
  dataError.textContent =
    error instanceof ApiError
      ? error.message
      : 'Could not load dashboard data. Please try again.';
  dataError.hidden = false;
  updateServiceStatus('Data unavailable', 'offline');
}

async function loadDashboard(): Promise<void> {
  const activeClient = client;
  if (!activeClient) return;
  const sequence = ++requestSequence;
  dataError.hidden = true;
  refreshButton.disabled = true;
  updateServiceStatus('Refreshing', 'loading');

  try {
    const status = await activeClient.getStatus();
    if (sequence !== requestSequence || activeClient !== client) return;
    try {
      tabSession.confirm();
    } catch {
      sessionWarning.textContent = 'The browser could not save the session. You may need to enter the token again after a reload.';
      sessionWarning.hidden = false;
    }
    const available = availableRanges(status.retention_days);
    if (retentionDays === null || !available.includes(rangeHours)) {
      rangeHours = selectDefaultRange(status.retention_days);
    }
    retentionDays = status.retention_days;
    updateRangeControls();
    const [start, end] = currentRange();
    const [samples, incidents, probes, deviceInformation, traffic] = await Promise.all([
      activeClient.getSamples(start, end),
      activeClient.getIncidents(start, end),
      activeClient.getProbes(start, end),
      activeClient.getDeviceInformation(),
      activeClient.getTraffic(start, end),
    ]);
    if (sequence !== requestSequence || activeClient !== client) return;
    const chartData = transformDashboardData(
      samples,
      incidents,
      probes,
      status.probe_interval_seconds,
    );
    chartData.telemetryMetrics.push(...buildDailyTrafficMetrics(traffic.points));
    for (const metric of chartData.telemetryMetrics) {
      if (!knownMetricKeys.has(metric.key)) {
        selectedMetricKeys.add(metric.key);
        knownMetricKeys.add(metric.key);
      }
    }
    currentChartData = chartData;
    lastSnapshotStatus = status;
    lastSnapshotMetrics = buildTelemetrySnapshot(
      chartData.telemetryMetrics.filter((metric) => metric.group === 'radio'),
    );
    renderStatus(status, lastSnapshotMetrics);
    renderIncidents(incidents);
    renderTraffic(traffic);
    renderDeviceInformation(deviceInformation);
    updateOutageWarning(status);
    renderMetricControls(chartData.telemetryMetrics);
    updateServiceStatus('Live', 'online');
    if (chartController) {
      chartController.update(chartData, selectedMetricKeys);
    } else {
      chartController = renderDashboardCharts(
        getElement('#telemetry-chart'),
        getElement('#connectivity-chart'),
        chartData,
        selectedMetricKeys,
      );
    }
  } catch (error) {
    if (sequence === requestSequence && activeClient === client) {
      handleApiError(error);
    }
  } finally {
    if (sequence === requestSequence && activeClient === client) {
      refreshButton.disabled = false;
    }
  }
}

function connect(token: string): void {
  authError.hidden = true;
  authError.textContent = '';
  sessionWarning.hidden = true;
  tabSession.begin(token);
  client = new ApiClient(token);
  tokenInput.value = '';
  authPanel.hidden = true;
  dashboard.hidden = false;
  refreshButton.hidden = false;
  signoutButton.hidden = false;
  reconnectButton.hidden = false;
  rebootButton.hidden = false;
  updateRangeControls();
  void loadDashboard();
  clearRefreshTimer();
  refreshTimer = window.setInterval(() => {
    if (document.visibilityState === 'visible') {
      if (lastSnapshotStatus) renderRadioSnapshot(lastSnapshotStatus, lastSnapshotMetrics);
      void loadDashboard();
    }
  }, 30_000);
}

tokenForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const token = tokenInput.value;
  if (!token.trim()) {
    showAuthError('Enter your API token to connect.');
    return;
  }
  connect(token);
});

refreshButton.addEventListener('click', () => void loadDashboard());
signoutButton.addEventListener('click', () => showAuthPanel());
reconnectButton.addEventListener('click', () => {
  if (reconnectDialog.open || rebootDialog.open) return;
  reconnectOutput.textContent = '';
  reconnectSuggestion.hidden = true;
  reconnectReboot.hidden = true;
  reconnectConfirm.hidden = false;
  reconnectClose.textContent = 'Cancel';
  reconnectDialog.showModal();
});
reconnectClose.addEventListener('click', () => reconnectDialog.close());
reconnectDialog.addEventListener('cancel', (event) => {
  if (reconnectConfirm.disabled) event.preventDefault();
});
reconnectReboot.addEventListener('click', () => {
  reconnectDialog.close();
  openRebootDialog(false);
});
reconnectConfirm.addEventListener('click', async () => {
  const activeClient = client;
  if (!activeClient) return;
  reconnectConfirm.disabled = true;
  reconnectClose.disabled = true;
  reconnectReboot.hidden = true;
  reconnectSuggestion.hidden = true;
  reconnectOutput.textContent = 'Sending request to the modem…';
  try {
    await activeClient.reconnect();
    if (activeClient !== client) return;
    reconnectOutput.textContent = 'Modem response: OK. The request was accepted; network recovery is not yet confirmed.';
    reconnectConfirm.hidden = true;
  } catch (error) {
    if (activeClient !== client) return;
    if (error instanceof ApiError && error.status === 401) {
      handleApiError(error);
      return;
    }
    reconnectOutput.textContent = error instanceof ApiError && error.status === 501
      ? 'The modem does not support this reconnect request.'
      : error instanceof ApiError && error.status === 409
        ? 'Another modem action is already in progress.'
        : error instanceof ApiError && error.status === 0
          ? 'The service could not be reached. The outcome is unknown; check the connection before retrying.'
          : 'The reconnect request failed or the modem returned an unexpected response.';
    if (!(error instanceof ApiError && error.status === 409)) {
      reconnectSuggestion.hidden = false;
      reconnectReboot.hidden = false;
    }
  } finally {
    reconnectConfirm.disabled = false;
    reconnectClose.disabled = false;
    reconnectClose.textContent = 'Close';
  }
});
rebootButton.addEventListener('click', () => openRebootDialog(false));
rebootCancel.addEventListener('click', () => rebootDialog.close());
rebootDialog.addEventListener('cancel', (event) => {
  if (rebootConfirm.disabled) event.preventDefault();
});
rebootConfirm.addEventListener('click', async () => {
  const activeClient = client;
  if (!activeClient) return;
  rebootConfirm.disabled = true;
  rebootCancel.disabled = true;
  rebootError.hidden = true;
  try {
    await activeClient.reboot();
    if (activeClient !== client) return;
    rebootDialog.close();
    dataError.textContent = 'Reboot request accepted. The modem may take several minutes to reconnect.';
    dataError.hidden = false;
  } catch (error) {
    if (activeClient !== client) return;
    if (error instanceof ApiError && error.status === 401) {
      handleApiError(error);
    } else {
      rebootError.textContent = error instanceof ApiError ? error.message : 'Reboot request failed.';
      rebootError.hidden = false;
    }
  } finally {
    rebootConfirm.disabled = false;
    rebootCancel.disabled = false;
  }
});
acknowledgeDevice.addEventListener('click', async () => {
  const activeClient = client;
  const revision = deviceInformationRevision;
  if (!activeClient || revision === null) return;
  acknowledgeDevice.disabled = true;
  try {
    await activeClient.acknowledgeDeviceInformation(revision);
    const updated = await activeClient.getDeviceInformation();
    if (activeClient === client) renderDeviceInformation(updated);
  } catch (error) {
    if (activeClient !== client) return;
    if (error instanceof ApiError && error.status === 409) {
      try {
        const updated = await activeClient.getDeviceInformation();
        if (activeClient === client) {
          renderDeviceInformation(updated);
          dataError.textContent = 'Device information changed. Review the updated values before acknowledging.';
          dataError.hidden = false;
        }
      } catch (refreshError) {
        if (activeClient === client) handleApiError(refreshError);
      }
    } else {
      handleApiError(error);
    }
  } finally {
    acknowledgeDevice.disabled = false;
  }
});

for (const button of document.querySelectorAll<HTMLButtonElement>('.range-button')) {
  button.addEventListener('click', () => {
    const selected = Number(button.dataset.hours);
    if (retentionDays === null || !availableRanges(retentionDays).includes(selected)) return;
    rangeHours = selected;
    updateRangeControls();
    void loadDashboard();
  });
}

for (const button of document.querySelectorAll<HTMLButtonElement>('.export-button')) {
  button.addEventListener('click', async () => {
    if (!client || retentionDays === null) return;
    const kind = button.dataset.export;
    if (kind !== 'samples' && kind !== 'incidents') return;
    const activeClient = client;
    const [start, end] = currentRange();
    button.disabled = true;
    try {
      const blob = await activeClient.exportCsv(kind, start, end);
      if (activeClient !== client) return;
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${kind}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      if (activeClient === client) handleApiError(error);
    } finally {
      button.disabled = false;
    }
  });
}

window.addEventListener('beforeunload', () => {
  clearRefreshTimer();
  chartController?.dispose();
});

try {
  const token = tabSession.restore();
  if (token) connect(token);
} catch {
  showAuthError('The browser could not access the tab session. You may need to enter the token again after a reload.');
}
