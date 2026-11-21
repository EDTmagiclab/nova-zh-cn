// NOVA website: platform tabs (the page works without this script: all panels are shown)
document.documentElement.classList.remove('js-off');
document.querySelectorAll('.tabs').forEach(function (box) {
  var tabs = box.querySelectorAll('[role="tab"]');
  function show(tab) {
    tabs.forEach(function (t) {
      var on = t === tab;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = !on;
    });
  }
  tabs.forEach(function (t, i) {
    t.addEventListener('click', function () { show(t); });
    t.addEventListener('keydown', function (e) {
      var d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (!d) return;
      var n = tabs[(i + d + tabs.length) % tabs.length]; n.focus(); show(n);
    });
  });
  // pre-select the visitor's platform
  var ua = navigator.userAgent, pick = /Windows/.test(ua) ? 'win' : /Mac/.test(ua) ? 'mac' : /Linux/.test(ua) ? 'linux' : null;
  var start = pick && box.querySelector('[data-os="' + pick + '"]');
  show(start || tabs[0]);
});
