const $ = id => document.getElementById(id);
let refreshing = false;
let accounts = [];

const adminTopbar = document.querySelector('.topbar');
function updateAdminHeaderHeight() {
  document.documentElement.style.setProperty('--admin-header-height', `${adminTopbar.getBoundingClientRect().height}px`);
}
updateAdminHeaderHeight();
if (typeof ResizeObserver === 'function') new ResizeObserver(updateAdminHeaderHeight).observe(adminTopbar);
else window.addEventListener('resize', updateAdminHeaderHeight);

function safeText(value) {
  return String(value ?? '');
}

function setFeedback(element, message, error = false) {
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle('error', error);
}

function formatTime(value) {
  if (!value) return 'Ainda não executou';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? safeText(value) : date.toLocaleString('pt-BR');
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, { cache: 'no-store', ...options });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || `Falha HTTP ${response.status}`);
  return body;
}

function showAccounts(data) {
  accounts = data.accounts.filter(account => !['admin', 'cledson'].includes(account.username));
  const counts = { ativo: 0, pausado: 0, vencido: 0 };
  for (const account of accounts) counts[account.status] = (counts[account.status] || 0) + 1;
  $('accountCounts').textContent = `${accounts.length} contas · ${counts.ativo || 0} ativas · ${counts.pausado || 0} pausadas · ${counts.vencido || 0} vencidas`;
  const body = $('accountsBody');
  if (!accounts.length) {
    body.innerHTML = '<tr><td colspan="7">Nenhuma conta cadastrada.</td></tr>';
    return;
  }
  body.replaceChildren(...accounts.map(account => {
    const row = document.createElement('tr');
    const isSpecial = account.username === 'admin' || account.dfu_enabled;
    const role = account.is_master ? 'Master' : (isSpecial ? 'Conta especial' : 'Cliente');
    const statusClass = account.status === 'ativo' ? 'ok' : (account.status === 'pausado' ? 'warn' : 'error');
    const cells = [
      account.username,
      account.name || account.username,
      role,
      account.status,
      account.expires_at || 'Sem limite',
      account.last_login_at || 'Nunca acessou'
    ];
    for (const value of cells) {
      const cell = document.createElement('td');
      cell.textContent = safeText(value);
      if (value === account.status) {
        const pill = document.createElement('span');
        pill.className = `status-pill ${statusClass}`;
        pill.textContent = safeText(value);
        cell.replaceChildren(pill);
      }
      row.append(cell);
    }
    const actions = document.createElement('td');
    const buttons = document.createElement('div');
    buttons.className = 'account-actions';
    const addAction = (label, action, danger = false) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = `small-button${danger ? ' danger' : ''}`;
      button.dataset.action = action;
      button.dataset.username = account.username;
      button.textContent = label;
      buttons.append(button);
    };
    if (!account.is_master) addAction(account.active ? 'Pausar' : 'Ativar', 'toggle');
    addAction('Senha', 'password');
    if (!account.is_master) addAction('Vencimento', 'expiry');
    if (!account.is_master && !isSpecial) addAction('Remover', 'delete', true);
    actions.append(buttons);
    row.append(actions);
    return row;
  }));
}

async function loadAccounts() {
  const result = await requestJson('/api/accounts');
  if (!Array.isArray(result.accounts)) throw new Error('Resposta de contas inválida.');
  showAccounts(result);
}

async function loadSecurityAlerts() {
  const result = await requestJson('/api/admin/security-alerts');
  if (!Array.isArray(result.alerts)) throw new Error('Resposta de segurança inválida.');
  const body = $('securityAlertsBody');
  if (!result.alerts.length) {
    body.innerHTML = '<tr><td colspan="3">Nenhuma atividade suspeita registrada.</td></tr>';
    return;
  }
  body.replaceChildren(...result.alerts.map(alert => {
    const row = document.createElement('tr');
    const reasons = {
      ips: `${alert.magnitude} IPs distintos em 30 minutos`,
      rapid_ip: `${alert.magnitude} IPs distintos em 5 minutos`,
      contacts: `${alert.magnitude} fornecedores distintos em 5 minutos`,
      failed_login: `${alert.magnitude} tentativas de login sem sucesso em 10 minutos`,
    };
    const date = new Date(Number(alert.observed) * 1000);
    const when = Number.isNaN(date.getTime()) ? 'Horário indisponível' : date.toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo' });
    for (const value of [alert.username, reasons[alert.kind] || 'Motivo indisponível', when]) {
      const cell = document.createElement('td');
      cell.textContent = safeText(value);
      row.append(cell);
    }
    return row;
  }));
}

function statusPill(status, isError = false) {
  const pill = document.createElement('span');
  const tone = isError || ['ERRO', 'CRITICO', 'ATRASADO'].includes(status)
    ? 'error'
    : status === 'OK' || status === 'MONITORANDO' || status === 'FORNECEDOR' || status === 'EXECUTANDO'
      ? 'ok'
      : 'warn';
  pill.className = `status-pill ${tone}`;
  pill.textContent = safeText(status);
  return pill;
}

function showRobots(robots) {
  const body = $('robotsBody');
  const rows = Object.entries(robots || {});
  if (!rows.length) {
    body.innerHTML = '<tr><td colspan="5">Nenhum estado de robô disponível.</td></tr>';
    return;
  }
  body.replaceChildren(...rows.map(([key, robot]) => {
    const row = document.createElement('tr');
    const detail = robot.lastError || robot.detail || 'Sem pendências recentes';
    const duration = Number(robot.durationSeconds);
    const hasDuration = robot.durationSeconds !== null && robot.durationSeconds !== undefined && Number.isFinite(duration);
    const durationText = hasDuration ? ` · última execução ${duration.toFixed(1)} s` : '';
    const values = [robot.label || key, robot.intervalLabel || 'Sob demanda'];
    for (const value of values) {
      const cell = document.createElement('td');
      cell.textContent = safeText(value);
      row.append(cell);
    }
    const status = document.createElement('td');
    status.append(statusPill(robot.status || 'AGUARDANDO', robot.status === 'ERRO'));
    row.append(status);
    const checked = document.createElement('td');
    checked.textContent = formatTime(robot.lastRun);
    row.append(checked);
    const details = document.createElement('td');
    details.textContent = safeText(`${detail}${durationText}`);
    if (robot.status === 'ERRO') details.className = 'robot-error';
    row.append(details);
    return row;
  }));
}

function showWeeklyObservation(observation) {
  const data = observation || {};
  const status = data.status || 'AGUARDANDO';
  const badge = $('weeklyObservationBadge');
  badge.textContent = status;
  badge.className = `badge ${status === 'OBSERVANDO' ? 'warn' : status === 'CONCLUÍDA' ? 'ok' : ''}`;
  const start = data.startedAt ? formatTime(data.startedAt) : 'aguardando início';
  const end = data.endsAt ? formatTime(data.endsAt) : '—';
  const latest = data.latest;
  let summary = `${data.sampleCount ?? 0} amostras · início: ${start} · revisão: ${end}`;
  if (latest) {
    summary += ` · WhatsApp: ${latest.whatsappStatus} · fila: ${latest.queuePending ?? '—'} pendentes / ${latest.queueFailed ?? '—'} falhas`;
    const reasons = Object.entries(latest.pendingReasons || {}).map(([reason, count]) => `${reason.replaceAll('_', ' ')}: ${count}`);
    if (reasons.length) summary += ` · pendências: ${reasons.join(', ')}`;
  }
  $('weeklyObservationSummary').textContent = summary;

  const body = $('weeklyObservationDays');
  const days = Array.isArray(data.days) ? data.days : [];
  if (!days.length) {
    body.innerHTML = '<tr><td colspan="8">Aguardando dados da semana…</td></tr>';
    return;
  }
  body.replaceChildren(...days.map(day => {
    const row = document.createElement('tr');
    const values = [
      day.day, day.samples, day.robotErrorSamples, day.offersConfirmedMax,
      day.offersMissingMax, day.reviewPendingMax, day.coverageUnmonitoredMax,
      Number.isFinite(Number(day.robotDurationMax)) ? `${Number(day.robotDurationMax).toFixed(1)} s` : '—',
    ];
    for (const value of values) {
      const cell = document.createElement('td');
      cell.textContent = safeText(value ?? 0);
      row.append(cell);
    }
    return row;
  }));
}

function showDailyReview(review) {
  const data = review || {};
  const status = data.status || 'AGUARDANDO';
  const badge = $('dailyReviewBadge');
  badge.textContent = status;
  badge.className = `badge ${status === 'OK' ? 'ok' : status === 'ERRO' ? 'error' : status === 'ALERTA' ? 'warn' : ''}`;
  const checkedAt = data.checkedAt ? ` · última execução: ${formatTime(data.checkedAt)}` : '';
  $('dailyReviewSummary').textContent = `${data.summary || 'Aguardando a primeira revisão diária.'}${checkedAt}`;

  const body = $('dailyReviewChecks');
  const checks = Array.isArray(data.checks) ? data.checks : [];
  if (!checks.length) {
    body.innerHTML = '<tr><td colspan="3">Aguardando a primeira revisão diária.</td></tr>';
    return;
  }
  body.replaceChildren(...checks.map(check => {
    const row = document.createElement('tr');
    const name = document.createElement('td');
    name.textContent = safeText(check.name);
    const state = document.createElement('td');
    state.append(statusPill(check.status || 'ERRO'));
    const detail = document.createElement('td');
    detail.textContent = safeText(check.detail);
    row.append(name, state, detail);
    return row;
  }));
}

function showGroups(data) {
  const wa = data.whatsapp || {};
  const connected = wa.status === 'CONNECTED';
  const badge = $('whatsappBadge');
  badge.textContent = connected ? 'WhatsApp conectado' : safeText(wa.status || 'Desconectado');
  badge.className = `badge ${connected ? 'ok' : wa.status === 'QR_READY' ? 'warn' : 'error'}`;
  $('capturePending').textContent = safeText(wa.capture?.pending ?? 0);
  $('captureFailed').textContent = safeText(wa.capture?.failed ?? 0);
  $('productsToday').textContent = safeText(data.productsTodayCount ?? 0);
  $('invitesPending').textContent = safeText(wa.pendingInvites ?? 0);
  const lastReceived = wa.lastReceivedAt ? formatTime(wa.lastReceivedAt) : 'Sem mensagem recebida nesta sessão';
  const lastProcessed = wa.capture?.lastProcessedAt ? formatTime(wa.capture.lastProcessedAt) : 'Nenhuma lista processada nesta sessão';
  $('captureDetail').textContent = `Última mensagem recebida: ${lastReceived} · Última lista processada: ${lastProcessed}${wa.capture?.lastError ? ` · Erro: ${wa.capture.lastError}` : ''}`;
  const publication = wa.capture?.lastPublication;
  if (publication) $('captureDetail').textContent += ` · Última publicação: fornecedor ${formatTime(publication.sentAt)}, recebida ${formatTime(publication.receivedAt)}, confirmada ${formatTime(publication.publishedAt)}`;
  if (wa.capture?.oldestPendingSeconds >= 60) $('captureDetail').textContent += ` · Atenção: lista na fila há ${wa.capture.oldestPendingSeconds}s (${wa.capture.pendingReason || 'processamento em andamento'})`;
  $('updatedAt').textContent = `Atualizado em ${formatTime(data.updatedAt)} · atualiza automaticamente a cada 15 segundos`;

  const coverage = data.coverageAudit || {};
  const coverageStatus = coverage.status || 'AGUARDANDO';
  const issues = Array.isArray(coverage.issues) ? coverage.issues : [];
  $('coverageSummary').textContent = `Cobertura: ${coverageStatus} · ${coverage.participatingGroups ?? '—'} grupos participantes · ${coverage.unmonitoredGroupsCount ?? '—'} fora do monitoramento${issues.length ? ` · ${issues.join(' · ')}` : ''}`;
  $('groupsUpdated').textContent = data.groupsCheckedAt
    ? `Lista consultada em ${formatTime(data.groupsCheckedAt)}${data.groupsError ? ` · Erro: ${data.groupsError}` : ''}`
    : (data.groupsError || 'Aguardando conexão para consultar os grupos.');
  const body = $('groupsBody');
  const groups = Array.isArray(data.groups) ? data.groups : [];
  if (!groups.length) {
    body.innerHTML = `<tr><td colspan="5">${connected ? 'Nenhum grupo retornado pela consulta.' : 'Conecte o WhatsApp para listar os grupos.'}</td></tr>`;
    return;
  }
  body.replaceChildren(...groups.map(group => {
    const row = document.createElement('tr');
    const cells = [group.subject || group.id, group.id, group.size ?? 0];
    for (const value of cells) {
      const cell = document.createElement('td');
      cell.textContent = safeText(value);
      row.append(cell);
    }
    const scope = document.createElement('td');
    scope.append(statusPill(group.blacklisted ? 'FORA DO ESCOPO' : group.decision?.allowed ? 'FORNECEDOR' : 'REVISAR'));
    row.append(scope);
    const capture = document.createElement('td');
    capture.append(statusPill(group.monitored ? 'MONITORANDO' : 'NÃO CONFIRMADO', !group.monitored));
    row.append(capture);
    return row;
  }));
}

let knownAppVersion = null;
function isAdminFormBusy() {
  const active = document.activeElement;
  if (active && ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName)) return true;
  for (const input of document.querySelectorAll('form input:not([type=hidden]):not([type=submit]):not([type=button]), form textarea')) {
    if (String(input.value || '').trim()) return true;
  }
  return false;
}
function handleAppVersion(ver) {
  if (!ver) return;
  if (!knownAppVersion) { knownAppVersion = ver; return; }
  if (ver !== knownAppVersion && !isAdminFormBusy()) window.location.reload();
}

async function refreshPanel() {
  if (refreshing) return;
  refreshing = true;
  $('refreshButton').disabled = true;
  try {
    const [stateResult, accountsResult, securityResult] = await Promise.allSettled([
      requestJson('/api/panel-state'),
      loadAccounts(),
      loadSecurityAlerts()
    ]);
    const securityError = securityResult.status === 'rejected' ? (securityResult.reason?.message || 'Falha ao carregar os avisos.') : '';
    setFeedback($('securityError'), securityError, Boolean(securityError));
    if (securityError) $('securityAlertsBody').innerHTML = '<tr><td colspan="3">Não foi possível carregar os avisos.</td></tr>';
    if (stateResult.status === 'rejected') throw stateResult.reason;
    const state = stateResult.value;
    handleAppVersion(state.appVersion);
    showGroups(state);
    showRobots(state.robots);
    showWeeklyObservation(state.weeklyObservation);
    showDailyReview(state.dailyReview);
    const accountsError = accountsResult.status === 'rejected' ? (accountsResult.reason?.message || 'Falha ao carregar as contas.') : '';
    const monitorError = state.groupsError || state.whatsappError || accountsError;
    setFeedback($('monitorError'), monitorError, Boolean(monitorError));
  } catch (error) {
    setFeedback($('monitorError'), error.message || 'Falha ao atualizar o painel.', true);
  } finally {
    refreshing = false;
    $('refreshButton').disabled = false;
  }
}

$('createAccountForm').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = Object.fromEntries(new FormData(form));
  try {
    const result = await requestJson('/api/accounts/create', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    form.reset();
    setFeedback($('accountFeedback'), `Acesso de ${result.account.username} criado.`);
    await loadAccounts();
  } catch (error) {
    setFeedback($('accountFeedback'), error.message, true);
  }
});

$('accountsBody').addEventListener('click', async event => {
  const button = event.target.closest('button[data-action]');
  if (!button) return;
  const username = button.dataset.username;
  const account = accounts.find(item => item.username === username);
  if (!account) return;
  let endpoint, payload;
  if (button.dataset.action === 'toggle') {
    endpoint = '/api/accounts/pause';
    payload = { username, active: !account.active };
  } else if (button.dataset.action === 'password') {
    const password = prompt(`Nova senha para ${username} (mínimo 3 caracteres):`);
    if (password === null) return;
    endpoint = '/api/accounts/password';
    payload = { username, password };
  } else if (button.dataset.action === 'expiry') {
    const expires_at = prompt(`Vencimento para ${username} (AAAA-MM-DD ou vazio):`, account.expires_at || '');
    if (expires_at === null) return;
    endpoint = '/api/accounts/expiry';
    payload = { username, expires_at };
  } else if (button.dataset.action === 'delete') {
    if (!confirm(`Remover permanentemente a conta ${username}?`)) return;
    endpoint = '/api/accounts/delete';
    payload = { username };
  } else return;
  try {
    await requestJson(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    setFeedback($('accountFeedback'), `Acesso de ${username} atualizado.`);
    await loadAccounts();
  } catch (error) {
    setFeedback($('accountFeedback'), error.message, true);
  }
});

$('auditButton').addEventListener('click', async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await requestJson('/api/coverage-audit', { method: 'POST' });
    await refreshPanel();
  } catch (error) {
    setFeedback($('monitorError'), error.message, true);
  } finally {
    button.disabled = false;
  }
});

$('joinCommunityForm').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  if (!confirm('O convite será validado antes de solicitar entrada. Continuar?')) return;
  const button = form.querySelector('button');
  button.disabled = true;
  try {
    const invite = new FormData(form).get('invite');
    const result = await requestJson('/api/join-community', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ linkOrCode: invite })
    });
    setFeedback($('monitorError'), result.result?.status || 'Convite processado.', false);
    form.reset();
    await refreshPanel();
  } catch (error) {
    setFeedback($('monitorError'), error.message, true);
  } finally {
    button.disabled = false;
  }
});

$('refreshButton').addEventListener('click', refreshPanel);
$('logoutButton').addEventListener('click', async () => {
  await fetch('/api/auth/logout', { method: 'POST' });
  window.location.href = '/login';
});
refreshPanel();
setInterval(() => { if (!document.hidden) refreshPanel(); }, 15000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshPanel(); });

let macReport = { rows: [] };
let macLimit = 50;

function renderMacReview() {
  const search = $('macReviewSearch').value.trim().toLocaleLowerCase('pt-BR');
  const status = $('macReviewStatus').value;
  const rows = macReport.rows.filter(row => (status === 'Todos' || row.status === status)
    && (row.supplier + ' ' + row.model).toLocaleLowerCase('pt-BR').includes(search));
  const counts = new Map();
  for (const row of macReport.rows) counts.set(row.status, (counts.get(row.status) || 0) + 1);
  $('macReviewSummary').textContent = macReport.checked
    ? 'Releitura das ' + macReport.checked + ' (Brasília) · ' +
      Array.from(counts, ([label, count]) => label + ' ' + count).join(' · ') +
      ' · ' + rows.length + ' no filtro'
    : 'Aguardando a primeira releitura completa de hoje.';
  $('macReviewRows').replaceChildren(...rows.slice(0, macLimit).map(row => {
    const tr = document.createElement('tr');
    const time = new Date(row.timestamp * 1000).toLocaleTimeString('pt-BR', {timeZone: 'America/Sao_Paulo'});
    const reason = row.reason === 'variante_mac_a_conferir'
      ? 'variante sem correspondência na leitura' : row.reason.replaceAll('_', ' ');
    for (const value of [row.supplier + ' · ' + time,
      [row.model, row.capacity === '-' ? '' : row.capacity, row.color].filter(Boolean).join(' · '),
      'L' + row.line + ' · ' + row.quote, [row.status, reason].filter(Boolean).join(' · ')]) {
      const cell = document.createElement('td');
      cell.textContent = value;
      tr.append(cell);
    }
    if (row.context?.length) {
      const source = document.createElement('details');
      const title = document.createElement('summary');
      title.textContent = 'Ver trecho original';
      source.append(title);
      for (const text of row.context) {
        const part = document.createElement('div');
        part.textContent = text;
        source.append(part);
      }
      tr.children[2].append(source);
    }
    if (row.reason === 'variante_mac_a_conferir' && row.message) {
      const button = document.createElement('button');
      button.textContent = 'Localizar evidência com IA';
      const evidence = document.createElement('p');
      button.addEventListener('click', async () => {
        button.disabled = true;
        try {
          const result = await requestJson('/api/admin/mac-evidence', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ message: row.message, line: row.line }),
          });
          evidence.textContent = result.lines.join(' · ') || 'Evidência inconclusiva.';
        } catch (error) {
          evidence.textContent = error.message;
          button.disabled = false;
        }
      });
      tr.lastElementChild.append(document.createElement('br'), button, evidence);
    }
    return tr;
  }));
  $('macReviewMore').hidden = macLimit >= rows.length;
}

async function loadMacReview() {
  const button = $('macReviewReload');
  if (button.disabled) return;
  button.disabled = true;
  try {
    macReport = await requestJson('/api/admin/mac-review');
    macLimit = 50;
    renderMacReview();
  } catch (error) {
    $('macReviewSummary').textContent = error.message;
    $('macReviewRows').replaceChildren();
    macReport = { rows: [] };
    $('macReviewMore').hidden = true;
  } finally {
    button.disabled = false;
  }
}
$('macReview').addEventListener('toggle', () => { if ($('macReview').open) loadMacReview(); });
$('macReviewReload').addEventListener('click', loadMacReview);
$('macReviewMore').addEventListener('click', () => { macLimit += 50; renderMacReview(); });
for (const id of ['macReviewSearch', 'macReviewStatus']) {
  $(id).addEventListener('input', () => { macLimit = 50; renderMacReview(); });
}
