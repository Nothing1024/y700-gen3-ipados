// SPDX-License-Identifier: BSD-2-Clause-Patent
// Node-only simulation. stdin contains the inline script with a four-byte placeholder.
'use strict';
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('node:fs').readFileSync(0, 'utf8');

function target() {
  const events = new Map();
  return {
    events,
    addEventListener(name, fn) {
      assert(!events.has(name));
      events.set(name, fn);
    },
    removeEventListener(name, fn) {
      assert.equal(events.get(name), fn);
      events.delete(name);
    },
    emit(name, data = {}) { if (events.has(name)) events.get(name)(data); }
  };
}

function fixture(mode = '') {
  const ids = Object.fromEntries('play clip cover status source playing first count clock quality'.split(' ')
    .map(id => [id, target()]));
  const {clip, play} = ids;
  const document = Object.assign(target(), {
    getElementById: id => ids[id], visibilityState: 'visible'
  });
  const window = target();
  let time = 100, frame = null, timer = null, reject = null, created = 0, revoked = 0, plays = 0;
  let paused = 0, unloaded = 0, cancelled = 0, read = 0;
  const blob = 'blob:fake';
  const log = [];
  Object.assign(clip, {
    muted: false, defaultMuted: false, volume: 1, ended: false, currentTime: 0,
    play() {
      plays++;
      log.push([this.src, this.muted, this.defaultMuted, this.volume]);
      if (mode === 'throw') throw new Error();
      return {catch(fn) { reject = fn; }};
    },
    pause() { paused++; this.emit('pause'); },
    removeAttribute(key) { assert.equal(key, 'src'); delete this.src; },
    load() { unloaded++; this.currentTime = 0; this.emit('error'); }
  });
  if (mode === 'iOS') Object.defineProperty(clip, 'volume', {set() { throw new Error(); }});
  if (mode !== 'missing') Object.assign(clip, {
    requestVideoFrameCallback(fn) {
      if (mode === 'unsupported') throw new Error();
      assert.equal(frame, null);
      frame = fn;
      return 0;
    },
    cancelVideoFrameCallback(ticket) { assert.equal(ticket, 0); frame = null; cancelled++; },
    getVideoPlaybackQuality() {
      read++;
      if (mode === 'unsupported') throw new Error();
      if (mode === 'invalid') return {totalVideoFrames: 4, droppedVideoFrames: 5};
      return {totalVideoFrames: 30, droppedVideoFrames: 0};
    }
  });

  vm.runInNewContext(source, {
    document, window, performance: {now: () => time},
    setTimeout(fn, delay) { assert.equal(delay, 6000); assert.equal(timer, null); timer = fn; return 0; },
    clearTimeout(id) { assert.equal(id, 0); timer = null; },
    atob(text) {
      assert.equal(text, 'AAECAw==');
      if (mode === 'bad') throw new Error();
      time += mode === 'slow' ? 6001 : 5;
      return '\x00\x01\x02\x03';
    },
    Blob: class {
      constructor(parts, options) {
        assert.deepEqual(Array.from(parts[0]), [0, 1, 2, 3]);
        assert.equal(options.type, 'video/mp4');
      }
    },
    URL: {
      createObjectURL() { created++; return blob; },
      revokeObjectURL(url) {
        assert.equal(url, blob);
        assert.equal(clip.src, undefined);
        assert.equal(unloaded, 1);
        revoked++;
      }
    }
  }, {timeout: 1000});
  function tap(trusted = true) { play.emit('click', {isTrusted: trusted}); }
  function idle() {
    assert.equal(play.disabled, false);
    assert.equal(timer, null);
    assert.equal(clip.src, undefined);
    assert.equal(created + plays, 0);
  }
  idle();
  tap(false);
  idle();
  function start() {
    tap();
    tap();
    assert.equal(play.disabled, true);
    assert.equal(created, 1);
    assert.equal(plays, 1);
    assert.deepEqual(log, [[blob, true, true, mode === 'iOS' ? undefined : 0]]);
  }
  function tick(at) {
    time = 100 + at;
    const callback = frame;
    frame = null;
    callback();
  }
  function check(expected, n = 1) {
    assert.match(ids.status.textContent, expected);
    assert.equal(ids.cover.hidden, false);
    assert.equal(play.disabled, true);
    for (const t of [clip, play, document, window]) assert.equal(t.events.size, 0);
    assert.equal(timer, null);
    assert.equal(frame, null);
    assert.equal(clip.src, undefined);
    const saved = JSON.stringify(ids);
    tap();
    if (reject) reject();
    clip.emit('ended');
    window.emit('pagehide');
    assert.equal(JSON.stringify(ids), saved);
    assert.deepEqual([created, plays, revoked, paused, unloaded], [n, n, n, 1, 1]);
  }
  return {
    ids, clip, document, window, tap, start, check, tick, elapse: at => { time = at+100; },
    late() {
      const callbacks = [timer, frame, reject].filter(Boolean);
      return () => callbacks.forEach(fn => fn());
    },
    timeout() { timer(); }, reject() { reject(); },
    cancelled: () => cancelled, read: () => read
  };
}

const good = fixture();
good.start();
const {ids, clip} = good;
clip.emit('loadedmetadata');
good.elapse(12);
clip.emit('playing');
good.tick(22);
good.tick(69);
clip.emit('playing');
clip.currentTime = 1;
clip.ended = true;
clip.emit('pause');
assert.equal(clip.src, 'blob:fake');
const stale = good.late();
clip.emit('ended');
stale();
good.check(/结束事件/);
assert.equal(good.read(), 1);
assert.equal(good.cancelled(), 1);
assert.deepEqual(['source','playing','first','count','clock','quality'].map(k => ids[k].textContent),
  ['已读元数据','12.0 ms','22.0 ms','2','1.000 s','30 / 0']);

for (const mode of ['missing', 'unsupported', 'invalid', 'iOS']) {
  const q = fixture(mode);
  q.start();
  q.clip.emit('loadedmetadata');
  q.clip.currentTime = NaN;
  q.clip.emit('ended');
  q.check(/结束事件/);
  assert.equal(q.ids.quality.textContent, mode === 'iOS' ? '30 / 0' : '缺测');
  assert.equal(q.ids.playing.textContent, '未收到');
  assert.equal(q.ids.clock.textContent, '缺测');
  assert.equal(q.ids.count.textContent, ['missing', 'unsupported'].includes(mode) ? '缺测' : '0');
}

for (const name of ['abort','stalled','seeking','pause','webkitbeginfullscreen','enterpictureinpicture',
                    'error','pagehide','blur','visibilitychange','volumechange',
                    'webkitcurrentplaybacktargetiswirelesschanged','reject','timeout','late']) {
  const q = fixture();
  q.start();
  const late = q.late();
  if (name === 'visibilitychange') {
    q.document.emit(name);
    assert.equal(q.clip.src, 'blob:fake');
    q.document.visibilityState = 'hidden';
    q.document.emit(name);
  } else if (name === 'pagehide' || name === 'blur') q.window.emit(name);
  else if (name === 'reject') q.reject();
  else if (name === 'timeout') q.timeout();
  else if (name === 'late') { q.elapse(6000); q.clip.emit('ended'); }
  else {
    if (name === 'error') q.clip.error = {code: 3};
    if (name === 'volumechange') q.clip.muted = false;
    if (name.startsWith('webkitcurrent')) q.clip.webkitCurrentPlaybackTargetIsWireless = true;
    q.clip.emit(name);
  }
  late();
  q.check(name === 'error' ? /解码失败（3）/ : ['late','timeout'].includes(name) ? /6 秒时限/ : /停止|暂停|未完成/);
  assert.equal(q.read(), 0);
  assert.equal(q.ids.source.textContent, '曾绑定');
  assert.equal(q.ids.quality.textContent, '缺测');
  assert.equal(q.ids.first.textContent, '未收到');
  assert.equal(q.cancelled(), 1);
}
const before = fixture();
before.window.emit('pagehide');
before.check(/离开前台/, 0);
const hidden = fixture();
hidden.document.visibilityState = 'hidden';
hidden.tap();
hidden.check(/离开前台/, 0);
const slow = fixture('slow');
slow.tap();
slow.check(/6 秒时限/, 0);
const bad = fixture('bad');
bad.tap();
bad.check(/失败/, 0);
const thrown = fixture('throw');
thrown.start();
thrown.check(/失败/);
