const $ = id => document.getElementById(id);
const FEED_ORIGIN = `${location.protocol}//${location.hostname || '127.0.0.1'}:8766`;

const feed = $('feed');
const stage = $('stage');
const offline = $('offline');
const offlineHint = $('offlineHint');
const feedPill = $('feedPill');
const feedPillText = feedPill.querySelector('b');
const feedMeta = $('feedMeta');
const modelPill = $('modelPill');
const phaseText = $('phaseText');
const phaseDot = $('phaseDot');
const stopButton = $('stop');
const thread = $('thread');
const subtitle = $('subtitle');
const subtitleText = $('subtitleText');
const legacyWarn = $('legacyWarn');
const form = $('composer');
const input = $('input');
const sendButton = $('send');
const toastEl = $('toast');

let snapshot = null;
let pollingState = false;
let stateFailures = 0;
let messageKey = '';
let previousMessageCount = 0;
let firstSnapshot = true;
let largestActionId = 0;
let legacyWarned = false;
let sending = false;
let toastTimer = 0;

let feedStarted = false;
let feedWasOk = false;
let feedOfflinePolls = 0;
let pollingFeed = false;

function toast(text) {
  toastEl.textContent = text;
  toastEl.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove('show'), 3200);
}

function timeLabel(at) {
  if (!Number.isFinite(at)) return '';
  const date = new Date(at * 1000);
  return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false });
}

function buildMessage(message) {
  const article = document.createElement('article');
  article.className = `msg ${message.role}`;
  const meta = document.createElement('div');
  meta.className = 'msg-meta';
  const who = document.createElement('strong');
  who.textContent = message.role === 'user' ? '你' : '数字人';
  meta.append(who);
  const t = timeLabel(message.at);
  if (t) {
    const time = document.createElement('span');
    time.textContent = t;
    meta.append(time);
  }
  const text = document.createElement('div');
  text.className = 'msg-text';
  text.textContent = message.text || '';
  article.append(meta, text);
  return article;
}

function renderThread(messages) {
  const list = (messages || [])
    .filter(m => (m.role === 'user' || m.role === 'assistant') && (m.text || '').trim())
    .slice(-60);
  const key = list.map(m => `${m.id}\u001f${m.role}\u001f${m.text || ''}`).join('\u001e');
  if (key === messageKey) return;

  const nearBottom = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 110;
  const shouldFollow = previousMessageCount === 0 || nearBottom || list.length > previousMessageCount;
  const fragment = document.createDocumentFragment();
  if (!list.length) {
    const empty = document.createElement('p');
    empty.className = 'thread-empty';
    empty.textContent = '还没有对话。在下面说第一句话吧。';
    fragment.append(empty);
  } else {
    for (const message of list) fragment.append(buildMessage(message));
  }
  thread.replaceChildren(fragment);
  messageKey = key;
  previousMessageCount = list.length;
  if (shouldFollow) thread.scrollTop = thread.scrollHeight;
}

const phaseLabels = {
  idle: '数字人在线，听你说',
  thinking: '数字人正在想…',
  speaking: '数字人正在说话…',
  reading: '数字人正在看东西…',
  initiating: '数字人想主动说句话…',
};

function render(snapshot) {
  document.body.dataset.phase = snapshot.phase || 'idle';
  phaseText.textContent = phaseLabels[snapshot.phase] || '数字人在线';
  stopButton.hidden = !['thinking', 'speaking', 'reading'].includes(snapshot.phase);

  const model = snapshot.model || {};
  modelPill.textContent = `DeepSeek · ${model.status || '连接中'}`;
  modelPill.title = [model.display || 'DeepSeek', model.error || ''].filter(Boolean).join(' · ');

  const messages = Array.isArray(snapshot.messages) ? snapshot.messages : [];
  renderThread(messages);
  const lastAssistant = [...messages].reverse().find(m => m.role === 'assistant' && (m.text || '').trim());
  subtitle.hidden = !lastAssistant;
  if (lastAssistant) subtitleText.textContent = lastAssistant.text;

  const actions = Array.isArray(snapshot.actions) ? snapshot.actions : [];
  if (firstSnapshot) {
    largestActionId = Math.max(0, ...actions.map(a => Number(a.id) || 0));
    firstSnapshot = false;
  } else {
    const fresh = actions.filter(a => (Number(a.id) || 0) > largestActionId);
    if (fresh.some(a => /\bweb\b/.test(String(a.detail || '')))) legacyWarned = true;
    largestActionId = Math.max(largestActionId, ...actions.map(a => Number(a.id) || 0));
  }
  legacyWarn.hidden = !legacyWarned;
}

function brainDown(error) {
  stateFailures += 1;
  if (stateFailures < 2) return;
  modelPill.textContent = '大脑 · 离线';
  phaseText.textContent = '大脑暂时离线，正在重连…';
  document.body.dataset.phase = '';
}

async function pollState() {
  if (pollingState) return;
  pollingState = true;
  try {
    const response = await fetch('/api/state', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    snapshot = await response.json();
    stateFailures = 0;
    render(snapshot);
  } catch (error) {
    brainDown(error);
  } finally {
    pollingState = false;
    setTimeout(pollState, document.hidden ? 2000 : 700);
  }
}

function setFeedBadge(online, text) {
  feedPill.classList.toggle('online', online);
  feedPillText.textContent = text;
}

function feedUnavailable(status) {
  offline.hidden = false;
  offline.querySelector('.offline-ring').style.display = '';
  if (status?.window_minimized) {
    offlineHint.textContent = 'UE 编辑器窗口被最小化了。请还原 UE 窗口（不必放在最前），画面会自动回来。';
  } else if (status?.closed) {
    offlineHint.textContent = 'UE 编辑器已关闭或重启。请重新打开身体工程并进入 Simulate。';
  } else {
    offlineHint.textContent = '请保持 UE 编辑器运行并处于 Simulate 状态。';
  }
  setFeedBadge(false, '等待 UE 画面');
  feedMeta.textContent = '正在等待 UE 视口…';
  if (feedWasOk) {
    feedOfflinePolls += 1;
    if (feedOfflinePolls >= 3) {
      // Stop holding a dead MJPEG connection; retry opening it when status recovers.
      feedStarted = false;
      feedWasOk = false;
      feedOfflinePolls = 0;
      feed.removeAttribute('src');
    }
  }
}

function feedAvailable(status) {
  offline.hidden = true;
  feedOfflinePolls = 0;
  if (!feedStarted) {
    feedStarted = true;
    feed.src = `${FEED_ORIGIN}/ue-live.mjpg?session=${Date.now()}`;
  }
  feedWasOk = true;
  const fps = Number(status.fps) || 0;
  setFeedBadge(true, `UE 实时画面 · ${fps ? `${fps} fps` : '已连接'}`);
  feedMeta.textContent = `实时视口 ${status.out_width || 960}×${status.out_height || 516} · ${fps || '—'} fps`;
}

async function pollFeed() {
  if (pollingFeed) return;
  pollingFeed = true;
  let status = null;
  try {
    const options = { cache: 'no-store' };
    if ('AbortSignal' in window && AbortSignal.timeout) options.signal = AbortSignal.timeout(1600);
    const response = await fetch(`${FEED_ORIGIN}/status`, options);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    status = await response.json();
    if (status.ok) feedAvailable(status);
    else feedUnavailable(status);
  } catch (error) {
    feedUnavailable(null);
  } finally {
    pollingFeed = false;
    setTimeout(pollFeed, document.hidden ? 3500 : 1300);
  }
}

function autoGrow() {
  input.style.height = 'auto';
  input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
}

async function sendMessage() {
  const text = input.value.trim();
  if (!text || sending) return;
  sending = true;
  sendButton.disabled = true;
  input.disabled = true;
  try {
    const response = await fetch('/api/say', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        text,
        id: `ue-web-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        modality: 'text',
      }),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || result.accepted === false) {
      throw new Error(result.detail ? String(result.detail) : '大脑没有接受这条消息');
    }
    input.value = '';
    autoGrow();
    toast('已发送给数字人');
    await pollState();
  } catch (error) {
    toast(`没有发出去：${error.message || error}`);
  } finally {
    sending = false;
    sendButton.disabled = false;
    input.disabled = false;
    input.focus();
  }
}

form.addEventListener('submit', event => {
  event.preventDefault();
  void sendMessage();
});
input.addEventListener('input', autoGrow);
input.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    form.requestSubmit();
  }
});
for (const button of document.querySelectorAll('.suggestions button')) {
  button.addEventListener('click', () => {
    input.value = button.dataset.text || '';
    autoGrow();
    input.focus();
  });
}
stopButton.addEventListener('click', async () => {
  try {
    const response = await fetch('/api/stop', { method: 'POST' });
    const result = await response.json().catch(() => ({}));
    toast(result.interrupted ? '已经在打断了' : '数字人现在没在说话');
    await pollState();
  } catch (error) {
    toast('打断请求没有送达');
  }
});
feed.addEventListener('error', () => {
  feedStarted = false;
  feedOfflinePolls = 0;
  feedUnavailable(null);
});
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) {
    void pollState();
    void pollFeed();
  }
});

autoGrow();
void pollState();
void pollFeed();
