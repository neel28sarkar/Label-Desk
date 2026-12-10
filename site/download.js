// Picks the right download for this device and fills in the newest release's files from GitHub.
// Without the network (or before the first release) every link still goes to the Releases page.
(function () {
  'use strict';
  var REPO = 'neel28sarkar/Label-Desk';
  var $ = function (s) { return document.querySelector(s); };

  var MATCH = {
    mac: /-mac-universal\.dmg$/i,
    win: /^Label-Desk-Setup-.*\.exe$/i,
    'linux-x64': /-linux-(x64|x86_64)\.AppImage$/i,
    'linux-arm64': /-linux-(arm64|aarch64)\.AppImage$/i,
    android: /\.apk$/i,
    sums: /^SHA256SUMS\.txt$/i
  };
  var LABEL = { mac: 'Download for Mac', win: 'Download for Windows', 'linux-x64': 'Download for Linux', 'linux-arm64': 'Download for Linux (ARM)', android: 'Download for Android' };

  function detect() {
    var ua = navigator.userAgent || '', p = ((navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || '');
    if (/iPhone|iPad|iPod/.test(ua) || (/Mac/.test(p) && navigator.maxTouchPoints > 1)) return 'ios';
    if (/Android/i.test(ua)) return 'android';
    if (/Win/i.test(p) || /Windows/.test(ua)) return 'win';
    if (/Mac/i.test(p) || /Mac OS X/.test(ua)) return 'mac';
    if (/CrOS/.test(ua)) return 'web';
    if (/Linux/i.test(p) || /Linux/.test(ua)) return /aarch64|arm/i.test(p + ' ' + ua) ? 'linux-arm64' : 'linux-x64';
    return '';
  }
  function size(n) { return n >= 1048576 ? Math.round(n / 1048576) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB'; }

  var kind = detect();
  var main = $('#mainBtn'), meta = $('#mainMeta');

  // open the matching install steps
  var group = kind.indexOf('linux') === 0 ? 'linux' : kind;
  var d = document.querySelector('.help details[data-kind="' + group + '"]'); if (d) d.open = true;
  var row = document.querySelector('#files li[data-kind="' + kind + '"]'); if (row) row.classList.add('mine');

  if (kind === 'ios') {
    main.textContent = 'Not available on iPhone or iPad yet';
    main.removeAttribute('href'); main.classList.add('off');
    meta.textContent = 'Apple doesn’t let iPhone and iPad browsers or apps like this reach Bluetooth label printers. Use Label Desk on a Mac, PC or Android phone.';
    $('#altLine').hidden = true;
  } else if (kind === 'web') {
    main.textContent = 'Open the web app'; main.href = 'app/';
    meta.textContent = 'Runs in Chrome and works offline.';
  } else if (LABEL[kind]) {
    main.textContent = LABEL[kind];
  } else {
    main.textContent = 'See all downloads'; main.href = '#all'; meta.textContent = '';
  }

  var x = new XMLHttpRequest();
  x.open('GET', 'https://api.github.com/repos/' + REPO + '/releases/latest');
  x.setRequestHeader('Accept', 'application/vnd.github+json');
  x.timeout = 8000;
  x.onload = function () {
    var r; try { r = JSON.parse(x.responseText); } catch (e) { r = null; }
    if (x.status !== 200 || !r || !r.assets) return fail();
    var v = String(r.tag_name || '').replace(/^v/, '');
    $('#ver').textContent = v ? 'version ' + v : '';
    var found = {};
    r.assets.forEach(function (a) { Object.keys(MATCH).forEach(function (k) { if (!found[k] && MATCH[k].test(a.name)) found[k] = a; }); });
    Array.prototype.forEach.call(document.querySelectorAll('#files li[data-kind]'), function (li) {
      var k = li.getAttribute('data-kind'), a = found[k], link = li.querySelector('.get');
      if (k === 'web') return;
      if (a) { link.href = a.browser_download_url; link.title = a.name + ' (' + size(a.size) + ')'; link.textContent = link.textContent + ' · ' + size(a.size); }
      else { li.classList.add('none'); link.textContent = 'Not in this release'; link.removeAttribute('href'); }
    });
    if (found.sums) {
      var s = $('#sums'), l = document.createElement('a');
      l.href = found.sums.browser_download_url; l.textContent = 'SHA256SUMS.txt';
      s.textContent = 'Check your download against '; s.appendChild(l); s.appendChild(document.createTextNode('.'));
    }
    if (LABEL[kind]) {
      var a = found[kind];
      if (a) { main.href = a.browser_download_url; meta.textContent = 'Version ' + v + ' · ' + size(a.size) + (kind === 'mac' ? ' · one app for Apple Silicon and Intel' : ''); }
      else { main.href = r.html_url || main.href; meta.textContent = 'Version ' + v + ' doesn’t include this one yet. See all downloads below.'; }
    }
  };
  function fail() {
    if (LABEL[kind]) meta.textContent = 'Opens the Releases page on GitHub.';
    $('#ver').textContent = '';
  }
  x.onerror = x.ontimeout = fail;
  x.send();
})();
