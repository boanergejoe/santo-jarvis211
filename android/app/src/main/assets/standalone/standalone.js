/* S.A.N.T.O standalone shell.
 *
 * This file is bundled inside the APK. It makes no browser network calls, has
 * no desktop URL and no API key: every privileged action goes through the
 * narrow SantoBridge. Model answers, phone tools, permissions and local
 * history are all native; there are no browser network requests in this file.
 */
(function () {
  'use strict';

  var bridge = window.SantoBridge;
  var state = {
    hasKey: false,
    model: '',
    models: [],
    muted: false,
    busy: false,
    listening: false,
    speaking: false,
    checkingKey: false
  };
  var pending = {};
  var seenTools = {};
  var confirmId = null;
  var seq = 0;
  var toastTimer = null;
  var keyTimer = null;
  var HOLO_KEY = 'santo_hologram_style';
  var HOLO_STYLES = ['suit', 'arc', 'hub'];
  var hologramStyle = 'suit';

  function $(id) { return document.getElementById(id); }

  function parse(raw, fallback) {
    try {
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) {
      return fallback;
    }
  }

  function native(method) {
    if (!bridge || typeof bridge[method] !== 'function') {
      throw new Error('The standalone native bridge is unavailable.');
    }
    return bridge[method].apply(bridge, Array.prototype.slice.call(arguments, 1));
  }

  function call(method) {
    return parse(native.apply(null, arguments), { ok: false, error: 'Invalid native response.' });
  }

  function toast(message, isError) {
    var node = $('toast');
    if (!node) return;
    node.textContent = message || '';
    node.className = isError ? 'show err' : 'show';
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { node.className = ''; }, 3200);
  }

  function setStatus(text, cls) {
    $('st').textContent = text;
    $('pill').className = 'pill' + (cls ? ' ' + cls : '');
  }

  function setKeyNote(message, isError) {
    var node = $('key-note');
    if (!node) return;
    node.textContent = message || '';
    node.className = isError ? 'hint err' : 'hint';
  }

  // Only complete Gemini-looking keys are stored. Partial typing and test
  // placeholders must never replace a working key already on the phone.
  function looksLikeKey(value) {
    return /^AIza[0-9A-Za-z_-]{20,}$/.test(value);
  }

  // A complete Gemini key is stored at once, without waiting for a network
  // check or a second tap. Users can paste a key and immediately send a command.
  function autoSaveKey() {
    keyTimer = null;
    var value = $('key').value.trim();
    if (!looksLikeKey(value)) return;
    var saved = call('saveKeyNow', value);
    if (!saved || !saved.ok) {
      setKeyNote((saved && saved.error) || 'Android could not store that key.', true);
      return;
    }
    state.hasKey = true;
    setStatus('LOCAL', 'on');
    avatarState('active');
    setKeyNote((saved.error || 'Key saved on this phone.')
      + ' You can close Settings and send a command.');
    $('key').value = '';
    openSettings(false);
    toast('Key saved on this phone. S.A.N.T.O is ready.');
  }

  function avatarState(name) {
    if (window.SantoAvatar && window.SantoAvatar.ready) window.SantoAvatar.setState(name);
  }

  // Hologram art is bundled with the APK and the shared avatar renderer owns
  // the images. This shell only remembers the choice and hands it over; the
  // avatar may be unavailable in tests, so applying a style never throws.
  function applyHologramStyle(style, persist) {
    hologramStyle = HOLO_STYLES.indexOf(style) === -1 ? 'suit' : style;
    if (persist) {
      try { localStorage.setItem(HOLO_KEY, hologramStyle); } catch (e) { /* private mode */ }
    }
    try {
      if (window.SantoAvatar && typeof window.SantoAvatar.setStyle === 'function') {
        window.SantoAvatar.setStyle(hologramStyle);
      }
    } catch (e) { /* the avatar keeps its current style */ }
    HOLO_STYLES.forEach(function (name) {
      var button = $('standalone-holo-' + name);
      if (!button) return;
      var active = name === hologramStyle;
      button.className = active ? 'active' : '';
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }

  function loadHologramStyle() {
    var saved = null;
    try { saved = localStorage.getItem(HOLO_KEY); } catch (e) { /* private mode */ }
    applyHologramStyle(saved, false);
  }

  function scrollBottom() {
    var feed = $('feed');
    feed.scrollTop = feed.scrollHeight;
  }

  function addMessage(role, text, extraClass) {
    var node = document.createElement('div');
    var kind = role === 'user' ? 'msg-u' : role === 'system' ? 'msg-sys' : 'msg-j';
    node.className = 'msg ' + kind + (extraClass ? ' ' + extraClass : '');
    var label = document.createElement('span');
    label.className = 'lbl';
    label.textContent = role === 'user' ? 'YOU' : role === 'system' ? '' : 'S.A.N.T.O';
    node.appendChild(label);
    var body = document.createElement('span');
    body.textContent = text;
    node.appendChild(body);
    $('feed').appendChild(node);
    scrollBottom();
  }

  function toolLine(name, text, ok) {
    var label = String(name || 'tool').replace(/_/g, ' ');
    var key = label + '|' + String(text || '');
    if (seenTools[key]) return;
    seenTools[key] = true;
    if (Object.keys(seenTools).length > 40) seenTools = {};
    addMessage('system', (ok === false ? 'Could not ' : 'Did ') + label + ': ' + (text || ''));
  }

  function renderHistory(items) {
    var feed = $('feed');
    feed.textContent = '';
    if (!items || !items.length) {
      addMessage('system', 'Standalone mode is ready. No desktop is needed. Add a Gemini key in Settings, then chat or tap the microphone.');
      return;
    }
    for (var i = 0; i < items.length; i++) {
      addMessage(items[i].role, items[i].text);
    }
  }

  function openSettings(show) {
    $('settings').className = show ? 'show' : '';
    if (show) $('key').focus();
  }

  function fillModels(models, current) {
    var select = $('model');
    select.textContent = '';
    var list = models && models.length ? models.slice() : [];
    // A model chosen by the live check may be newer than the pinned list.
    if (current && list.indexOf(current) === -1) list.unshift(current);
    if (!list.length) list = ['gemini-3.5-flash-lite'];
    for (var i = 0; i < list.length; i++) {
      var option = document.createElement('option');
      option.value = list[i];
      option.textContent = list[i];
      select.appendChild(option);
    }
    if (current) select.value = current;
  }

  function renderPermissions(items) {
    var holder = $('permissions');
    holder.textContent = '';
    var keys = items ? Object.keys(items) : [];
    if (!keys.length) {
      addMessage('system', 'Phone permissions could not be read. Reopen the app.');
      return;
    }
    keys.forEach(function (key) {
      var info = items[key] || {};
      var granted = !!info.granted;
      var row = document.createElement('div');
      row.className = 'perm' + (granted ? ' on' : '');
      var name = document.createElement('span');
      name.className = 'name';
      name.textContent = info.label || key;
      var stateLabel = document.createElement('span');
      stateLabel.className = 'state';
      stateLabel.textContent = granted ? 'ON' : 'OFF';
      var button = document.createElement('button');
      button.type = 'button';
      button.textContent = granted ? 'ON' : (info.special ? 'SETTINGS' : 'GRANT');
      button.setAttribute('aria-label', (granted ? 'Enabled: ' : 'Enable ') + (info.label || key));
      button.disabled = granted;
      button.addEventListener('click', function () {
        try {
          native('requestPermission', key);
          toast(info.special ? 'Open Android settings to enable this.' : 'Grant this permission on the next screen.');
        } catch (e) {
          toast(e.message || 'Android could not open the permission screen.', true);
        }
      });
      row.appendChild(name);
      row.appendChild(stateLabel);
      row.appendChild(button);
      holder.appendChild(row);
    });
  }

  function refreshPermissions() {
    var result = call('permissions');
    renderPermissions(result && result.ok !== false ? result : null);
  }

  function resetVoice() {
    state.listening = false;
    $('mic').className = '';
    setStatus(state.busy ? 'THINKING' : (state.hasKey ? 'LOCAL' : 'ADD KEY'),
      state.busy ? 'on' : (state.hasKey ? 'on' : 'warn'));
    avatarState(state.busy ? 'thinking' : 'active');
  }

  function closePanel() {
    $('panel').hidden = true;
    $('panel-body').textContent = '';
  }

  function renderPanel(panel) {
    if (!panel || typeof panel !== 'object') return;
    var body = $('panel-body');
    body.textContent = '';
    $('panel-kind').textContent = panel.kind === 'quiz' ? 'QUIZ' : 'REVIEW';

    var title = document.createElement('div');
    title.className = 'panel-title';
    title.textContent = panel.title || (panel.kind === 'quiz' ? 'Quick quiz' : 'Review');
    body.appendChild(title);

    if (panel.kind === 'quiz') {
      var questions = Array.isArray(panel.questions) ? panel.questions : [];
      if (!questions.length) {
        var empty = document.createElement('div');
        empty.className = 'panel-summary';
        empty.textContent = 'No questions were returned. Ask again with a topic.';
        body.appendChild(empty);
      }
      questions.forEach(function (q, index) {
        var prompt = document.createElement('div');
        prompt.className = 'q';
        prompt.textContent = (index + 1) + '. ' + (q.question || '');
        body.appendChild(prompt);
        var options = Array.isArray(q.options) ? q.options : [];
        options.forEach(function (option) {
          var button = document.createElement('button');
          button.type = 'button';
          button.className = 'opt';
          button.textContent = option;
          button.addEventListener('click', function () {
            $('inp').value = option;
            doSend();
          });
          body.appendChild(button);
        });
        if (q.note) {
          var note = document.createElement('div');
          note.className = 'note';
          note.textContent = q.note;
          body.appendChild(note);
        }
      });
    } else {
      var summary = document.createElement('div');
      summary.className = 'panel-summary';
      summary.textContent = panel.summary || '';
      body.appendChild(summary);
      var findings = Array.isArray(panel.findings) ? panel.findings : [];
      findings.forEach(function (finding) {
        var card = document.createElement('div');
        card.className = 'finding' + (finding.severity === 'serious' ? ' serious' :
          finding.severity === 'caution' ? ' caution' : '');
        var strong = document.createElement('strong');
        strong.textContent = finding.title || '';
        var detail = document.createElement('span');
        detail.textContent = finding.detail || '';
        card.appendChild(strong);
        card.appendChild(detail);
        body.appendChild(card);
      });
    }
    $('panel').hidden = false;
  }

  function handleReply(text) {
    var value = String(text || '').trim();
    var unwrapped = value.replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '').trim();
    var panel = null;
    if (unwrapped.charAt(0) === '{' && unwrapped.indexOf('santo_panel') !== -1) {
      var parsed = parse(unwrapped, null);
      if (parsed && parsed.santo_panel) panel = parsed.santo_panel;
    }
    if (panel) {
      renderPanel(panel);
      addMessage('assistant', 'I put the result in the panel above.');
    } else {
      addMessage('assistant', value);
    }
  }

  function send(text, showUser) {
    var value = String(text || '').trim();
    if (!value) return;
    if (!state.hasKey) {
      toast('Add your Gemini API key in Settings first.', true);
      openSettings(true);
      return;
    }
    if (state.busy) {
      toast('S.A.N.T.O is still answering. Please wait.');
      return;
    }
    if (showUser) addMessage('user', value);

    var id = 'r' + (++seq);
    pending[id] = function (result) {
      state.busy = false;
      if (result && result.ok) {
        // The user turn is already in the DOM and the native side has saved
        // both turns to local history. Re-rendering here would duplicate the
        // answer and lose the scroll position, so just show this reply.
        handleReply(result.text);
        if (Array.isArray(result.actions)) {
          result.actions.forEach(function (action) {
            toolLine(action.name, action.text, action.ok);
          });
        }
        if (!state.muted) native('speak', result.text || '');
      } else {
        addMessage('assistant', (result && result.error) || 'S.A.N.T.O could not answer that.', ' err');
      }
      resetVoice();
    };
    state.busy = true;
    setStatus('THINKING', 'on');
    avatarState('thinking');
    try {
      native('sendPrompt', value, id);
    } catch (e) {
      delete pending[id];
      state.busy = false;
      addMessage('assistant', e.message || 'The native bridge failed.', ' err');
      resetVoice();
    }
  }

  function doSend() {
    var input = $('inp');
    var value = input.value.trim();
    if (!value) return;
    input.value = '';
    send(value, true);
  }

  function refreshStatus() {
    var response = call('status');
    if (!response || !response.ok || !response.state) {
      setStatus('UNAVAILABLE', 'warn');
      addMessage('system', 'Standalone mode could not start. Reopen the app.');
      return false;
    }
    state.hasKey = !!response.state.hasKey;
    state.model = response.state.model || '';
    state.models = response.state.models || [];
    state.muted = !!response.state.muted;
    fillModels(state.models, state.model);
    $('speaking').checked = !state.muted;
    $('mute').textContent = state.muted ? '🔇' : '🔊';
    renderPermissions(response.state.permissions || {});
    var local = response.state.local || {};
    if ($('local-endpoint')) $('local-endpoint').value = local.endpoint || '';
    if ($('local-model')) $('local-model').value = local.model || '';
    if ($('prefer-local')) $('prefer-local').checked = !!local.prefer;
    if ($('offline-speech')) $('offline-speech').checked = response.state.offlineSpeech !== false;
    var speech = response.state.speech || {};
    if ($('speech-note')) $('speech-note').textContent = speech.note || '';
    var ready = state.hasKey || !!local.ready;
    setStatus(ready ? 'LOCAL' : 'ADD KEY', ready ? 'on' : 'warn');
    avatarState(ready ? 'active' : 'sleeping');
    if (!ready) openSettings(true);
    return true;
  }

  function loadHistory() {
    var items = call('history');
    renderHistory(Array.isArray(items) ? items : []);
  }

  function answerConfirm(allow) {
    if (!confirmId) return;
    var id = confirmId;
    confirmId = null;
    $('confirm').className = '';
    try {
      native('resolveConfirmation', id, allow);
    } catch (e) {
      toast(e.message || 'The approval could not be sent.', true);
    }
  }

  window.__santoNativeResult = function (id, raw) {
    var callback = pending[id];
    if (!callback) return;
    delete pending[id];
    callback(parse(raw, { ok: false, error: 'Invalid native response.' }));
  };

  window.__santoPermissions = function (raw) {
    var event = parse(raw, {});
    var events = Array.isArray(event.events) ? event.events : [event];
    var changed = false;
    events.forEach(function (item) {
      if (item && item.error) toast(item.error, true);
      else if (item && item.key) changed = true;
    });
    if (changed) refreshPermissions();
  };

  window.__santoAirGesture = function (raw) {
    var event = parse(raw, {});
    if (!event.gesture) return;
    var label = String(event.gesture).replace(/_/g, ' ');
    toast('AIR GESTURE: ' + label.toUpperCase() + ' — ' + (event.action || 'recognised'));
    var status = $('gesture-state');
    if (status) {
      status.textContent = 'Last: ' + label + ' → ' + (event.action || 'recognised')
        + ' (' + (event.count || 0) + ' total)';
    }
  };

  window.__santoTool = function (raw) {
    var event = parse(raw, {});
    if (!event.name) return;
    toolLine(event.name, event.text, event.ok);
  };

  window.__santoToolConfirm = function (raw) {
    var event = parse(raw, {});
    if (!event.id) return;
    confirmId = event.id;
    $('confirm-title').textContent = event.title || 'Allow this action?';
    $('confirm-detail').textContent = event.detail || '';
    $('confirm').className = 'show';
  };

  window.__santoVoice = function (raw) {
    var event = parse(raw, {});
    if (event.state === 'listening') {
      state.listening = true;
      $('mic').className = 'recording';
      setStatus('LISTENING', 'on');
      avatarState('listening');
      return;
    }
    if (event.state === 'processing') {
      state.listening = false;
      $('mic').className = '';
      setStatus('THINKING', 'on');
      avatarState('thinking');
      return;
    }
    if (event.state === 'idle') {
      resetVoice();
      return;
    }
    if (typeof event.speaking === 'boolean') {
      state.speaking = event.speaking;
      if (event.speaking && window.SantoAvatar && window.SantoAvatar.speak) {
        window.SantoAvatar.speak(0.55, 0.6);
      }
      avatarState(event.speaking ? 'active' : (state.busy ? 'thinking' : 'active'));
      return;
    }
    if (event.text) {
      resetVoice();
      $('inp').value = event.text;
      doSend();
      return;
    }
    if (event.error) {
      toast(event.error, true);
      resetVoice();
    }
  };

  // ── Stark Console (tasks, notes, gestures, chat deletion) ───────────────
  function openConsole(show) {
    var node = $('console');
    if (node) node.className = show ? 'show' : '';
    if (show) refreshConsole();
  }

  function consoleRow(label, detail, buttonText, onClick) {
    var row = document.createElement('div');
    row.className = 'perm';
    var name = document.createElement('div');
    name.className = 'name';
    name.textContent = label + (detail ? ' · ' + detail : '');
    var button = document.createElement('button');
    button.type = 'button';
    button.textContent = buttonText;
    button.addEventListener('click', onClick);
    row.appendChild(name);
    row.appendChild(button);
    return row;
  }

  function renderConsoleTasks(items) {
    var list = $('task-list');
    if (!list) return;
    list.textContent = '';
    if (!items.length) {
      var empty = document.createElement('div');
      empty.className = 'hint';
      empty.textContent = 'No daily tasks yet. Assign one above.';
      list.appendChild(empty);
      return;
    }
    items.forEach(function (task) {
      var ran = Number(task.runs || 0);
      list.appendChild(consoleRow(
        task.goal || 'Task',
        (task.time || '--:--') + ' daily' + (ran ? ' · ran ' + ran + '×' : '')
          + (task.enabled === false ? ' · off' : ''),
        task.enabled === false ? 'ON' : 'OFF',
        function () {
          var result = call('consoleToggleTask', task.id, task.enabled === false);
          toast(result.ok ? 'Task updated.' : 'Task could not be updated.', !result.ok);
          refreshConsole();
        }
      ));
      list.appendChild(consoleRow('', '', 'DELETE', function () {
        var result = call('consoleDeleteTask', task.id);
        toast(result.ok ? 'Task deleted.' : 'Task could not be deleted.', !result.ok);
        refreshConsole();
      }));
    });
  }

  function renderConsoleNotes(items) {
    var list = $('note-list');
    if (!list) return;
    list.textContent = '';
    if (!items.length) {
      var empty = document.createElement('div');
      empty.className = 'hint';
      empty.textContent = 'No notes saved on this phone.';
      list.appendChild(empty);
      return;
    }
    items.slice().reverse().forEach(function (note) {
      list.appendChild(consoleRow(note.title || 'Note', (note.text || '').slice(0, 80), 'DELETE',
        function () {
          var result = call('consoleDeleteNote', note.id);
          toast(result.ok ? 'Note deleted.' : 'Note could not be deleted.', !result.ok);
          refreshConsole();
        }));
    });
  }

  function renderWorkLog(items) {
    var list = $('work-list');
    if (!list) return;
    list.textContent = '';
    if (!items.length) {
      var empty = document.createElement('div');
      empty.className = 'hint';
      empty.textContent = 'No work recorded yet. Every tool call and answer appears here.';
      list.appendChild(empty);
      return;
    }
    items.slice(0, 40).forEach(function (entry) {
      var detail = String(entry.detail || '').slice(0, 90);
      var steps = Array.isArray(entry.steps) ? entry.steps : [];
      var result = String(entry.result || '').slice(0, 160);
      var label = String(entry.title || 'Task') + ' · ' + String(entry.status || 'done');
      if (detail) label += ' · ' + detail;
      if (steps.length) label += '\n' + steps.slice(0, 3).join('\n');
      if (result) label += '\nOutcome: ' + result;
      var row = document.createElement('div');
      row.className = 'perm';
      var name = document.createElement('div');
      name.className = 'name';
      name.style.whiteSpace = 'pre-wrap';
      name.textContent = label;
      row.appendChild(name);
      list.appendChild(row);
    });
  }

  function showResearch(result) {
    var node = $('research-result');
    if (!node) return;
    if (!result.ok) {
      node.textContent = result.text || 'Research could not run.';
      node.className = 'hint err';
      return;
    }
    node.className = 'hint';
    node.textContent = String(result.text || '').slice(0, 1200);
  }

  function refreshConsole() {
    var state = call('consoleState');
    renderConsoleTasks(Array.isArray(state.dailyTasks) ? state.dailyTasks : []);
    renderConsoleNotes(Array.isArray(state.notes) ? state.notes : []);
    renderWorkLog(Array.isArray(state.workLog) ? state.workLog : []);
    var local = state.local || {};
    if ($('local-endpoint')) $('local-endpoint').value = local.endpoint || '';
    if ($('local-model')) $('local-model').value = local.model || '';
    if ($('prefer-local')) $('prefer-local').checked = !!local.prefer;
    if ($('offline-speech')) $('offline-speech').checked = state.offlineSpeech !== false;
    var air = state.airGestures || {};
    var status = $('gesture-state');
    if (status) {
      status.textContent = air.enabled
        ? 'Proximity gestures armed.'
        : 'Proximity gestures off. Tap ARM to use hand waves.';
    }
  }

  function wire() {
    $('send').addEventListener('click', doSend);
    $('inp').addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        doSend();
      }
    });
    $('mic').addEventListener('click', function () {
      if (state.listening) native('stopVoice');
      else native('startVoice');
    });
    $('settings-btn').addEventListener('click', function () { openSettings(true); refreshPermissions(); });
    $('close-settings').addEventListener('click', function () { openSettings(false); });
    $('panel-close').addEventListener('click', closePanel);
    HOLO_STYLES.forEach(function (name) {
      var button = $('standalone-holo-' + name);
      if (button) button.addEventListener('click', function () { applyHologramStyle(name, true); });
    });
    // Save as soon as a complete key is entered. The debounce keeps partial
    // typing from replacing a working key already stored on the phone.
    $('key').addEventListener('input', function () {
      if (keyTimer) clearTimeout(keyTimer);
      keyTimer = setTimeout(autoSaveKey, 700);
    });
    $('save-key').addEventListener('click', function () {
      if (keyTimer) { clearTimeout(keyTimer); keyTimer = null; }
      var value = $('key').value.trim();
      if (!value) {
        // A pasted key may already have been auto-saved and its field cleared.
        if (state.hasKey) toast('Key already saved on this phone. S.A.N.T.O is ready.');
        else toast('Paste a Gemini API key first.', true);
        return;
      }
      var id = 'k' + (++seq);
      state.checkingKey = true;
      setStatus('CHECKING KEY', 'on');
      // A native check must never leave the panel stuck on CHECKING KEY.
      var checkTimer = setTimeout(function () {
        if (!pending[id]) return;
        delete pending[id];
        state.checkingKey = false;
        setStatus(state.hasKey ? 'LOCAL' : 'ADD KEY', state.hasKey ? 'on' : 'warn');
        toast('No reply from the key check. Check the internet connection and try again.', true);
      }, 45000);
      pending[id] = function (result) {
        clearTimeout(checkTimer);
        state.checkingKey = false;
        if (!result || !result.ok) {
          // Never throw away a real key when the check cannot confirm it: the
          // network may be down or the provider may be wrong. Keep it on screen
          // with the reason so the user can replace it if it is incorrect.
          var reason = (result && result.error) || 'That key could not be verified.';
          var stored = null;
          if (looksLikeKey(value)) {
            stored = call('saveKeyNow', value);
            state.hasKey = !!(stored && stored.hasKey);
          }
          setKeyNote(reason + (state.hasKey ? ' The key is saved; replace it if it is wrong.'
                                            : ' It was not stored on this phone.'), true);
          toast(reason, true);
          setStatus(state.hasKey ? 'LOCAL' : 'ADD KEY', state.hasKey ? 'on' : 'warn');
          avatarState(state.hasKey ? 'active' : 'sleeping');
          return;
        }
        if (result.model) { state.model = result.model; $('model').value = result.model; }
        var saved = call('setKey', value);
        state.hasKey = !!(result.hasKey || saved.hasKey);
        if (!state.hasKey) {
          var fallback = call('saveKeyNow', value);
          state.hasKey = !!(fallback && fallback.hasKey);
        }
        if (!state.hasKey) {
          var storedError = (saved && saved.error) || 'That key could not be stored on this phone.';
          setKeyNote(storedError, true);
          toast(storedError, true);
          setStatus('ADD KEY', 'warn');
          avatarState('sleeping');
          return;
        }
        setKeyNote('');
        $('key').value = '';
        openSettings(false);
        setStatus('LOCAL', 'on');
        avatarState('active');
        if (result.verified === false || result.note) {
          // Saved is still saved. Say plainly that the live check was incomplete
          // instead of claiming a verification that did not happen.
          toast(result.note || 'Key saved, but Gemini could not confirm it yet.', true);
        } else {
          toast('Key verified. S.A.N.T.O is ready on this phone.');
        }
      };
      try {
        native('checkKey', value, id);
      } catch (e) {
        delete pending[id];
        state.checkingKey = false;
        toast(e.message || 'The key could not be checked.', true);
      }
    });
    $('remove-key').addEventListener('click', function () {
      if (keyTimer) { clearTimeout(keyTimer); keyTimer = null; }
      call('clearKey');
      state.hasKey = false;
      $('key').value = '';
      setKeyNote('');
      setStatus('ADD KEY', 'warn');
      avatarState('sleeping');
      toast('Key removed from this device.');
    });
    $('model').addEventListener('change', function () {
      var result = call('selectModel', $('model').value);
      toast(result.ok ? 'Model updated.' : (result.error || 'Model could not be updated.'), !result.ok);
    });
    $('speaking').addEventListener('change', function () {
      var muted = !$('speaking').checked;
      state.muted = muted;
      call('setMuted', muted);
      $('mute').textContent = muted ? '🔇' : '🔊';
    });
    $('mute').addEventListener('click', function () {
      $('speaking').checked = !$('speaking').checked;
      $('speaking').dispatchEvent(new Event('change'));
    });
    $('clear-history').addEventListener('click', function () {
      call('clearHistory');
      renderHistory([]);
      closePanel();
      toast('Conversation cleared.');
    });
    $('console-btn').addEventListener('click', function () { openConsole(true); });
    $('console-close').addEventListener('click', function () { openConsole(false); });
    $('console-back').addEventListener('click', function () { openConsole(false); });
    $('task-add').addEventListener('click', function () {
      var result = call('consoleAddTask', $('task-goal').value, $('task-time').value);
      if (!result.ok) { toast(result.error || 'Task could not be assigned.', true); return; }
      $('task-goal').value = '';
      toast('Daily task assigned for ' + (result.task && result.task.time || 'the chosen time') + '.');
      refreshConsole();
    });
    $('note-add').addEventListener('click', function () {
      var result = call('consoleAddNote', $('note-title').value, $('note-text').value);
      if (!result.ok) { toast(result.error || 'Note could not be saved.', true); return; }
      $('note-title').value = '';
      $('note-text').value = '';
      toast('Note saved on this phone.');
      refreshConsole();
    });
    $('gesture-arm').addEventListener('click', function () {
      var result = call('airGesture', 'start');
      toast(result.supported === false ? 'This phone has no proximity sensor.'
        : (result.ok ? 'Proximity gestures armed.' : 'Gestures could not start.'), !result.ok);
      refreshConsole();
    });
    $('gesture-disarm').addEventListener('click', function () {
      call('airGesture', 'stop');
      toast('Proximity gestures disarmed.');
      refreshConsole();
    });
    $('gesture-test').addEventListener('click', function () {
      var result = call('airGesture', 'test');
      toast(result.ok ? 'Gesture test sent.' : 'Gesture test failed.', !result.ok);
    });
    $('console-clear-chat').addEventListener('click', function () {
      call('clearHistory');
      renderHistory([]);
      closePanel();
      toast('Previous chats deleted from this phone.');
    });
    $('call-open').addEventListener('click', function () {
      var result = call('consoleOpenChat', $('call-app').value, $('call-recipient').value);
      toast(result.ok ? result.text : (result.text || 'Chat could not be opened.'), !result.ok);
      refreshConsole();
    });
    $('call-dial').addEventListener('click', function () {
      var result = call('consoleDial', $('call-recipient').value, $('call-app').value);
      toast(result.ok ? result.text : (result.text || 'Dialler could not be opened.'), !result.ok);
      refreshConsole();
    });
    ['voice', 'video', 'join'].forEach(function (mode) {
      var button = $('call-' + mode);
      if (!button) return;
      button.addEventListener('click', function () {
        var result = call('consoleCall', $('call-app').value, $('call-recipient').value, mode);
        toast(result.ok ? result.text : (result.text || 'The call could not be started.'), !result.ok);
        refreshConsole();
      });
    });
    $('research-run').addEventListener('click', function () {
      showResearch(call('consoleResearch', $('research-topic').value));
      refreshConsole();
    });
    $('research-search').addEventListener('click', function () {
      showResearch(call('consoleSearch', $('research-topic').value));
      refreshConsole();
    });
    $('work-clear').addEventListener('click', function () {
      call('consoleClearWorkLog');
      refreshConsole();
      toast('Work log cleared.');
    });
    $('local-save').addEventListener('click', function () {
      var endpoint = call('setLocalEndpoint', $('local-endpoint').value);
      var model = call('setLocalModel', $('local-model').value);
      call('setPreferLocal', !!$('prefer-local').checked);
      toast(endpoint.ok && model.ok ? 'Local model settings saved on this phone.'
        : 'Local settings could not be saved.', !(endpoint.ok && model.ok));
      refreshStatus();
    });
    $('local-check').addEventListener('click', function () {
      var result = call('checkLocalModel');
      var note = $('local-note');
      if (note) {
        note.textContent = result.text || '';
        note.className = result.ok ? 'hint' : 'hint err';
      }
      toast(result.ok ? 'Local model answered.' : 'Local model is not ready.', !result.ok);
    });
    $('offline-speech').addEventListener('change', function () {
      var result = call('setOfflineSpeech', !!$('offline-speech').checked);
      toast(result.ok ? 'Speech preference saved.' : 'Speech preference could not be saved.', !result.ok);
      refreshStatus();
    });
    $('remote-btn').addEventListener('click', function () { native('openRemote'); });
    $('confirm-allow').addEventListener('click', function () { answerConfirm(true); });
    $('confirm-deny').addEventListener('click', function () { answerConfirm(false); });
  }

  if (!bridge) {
    setStatus('UNAVAILABLE', 'warn');
    document.body.insertAdjacentText('afterbegin', 'Standalone mode needs the S.A.N.T.O Android bridge.');
    return;
  }
  wire();
  loadHologramStyle();
  if (refreshStatus()) loadHistory();
})();
