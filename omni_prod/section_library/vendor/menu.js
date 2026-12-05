/* 148AI section library menu (written by 148AI; no library needed, the motion is CSS with the contract's tokens).
   Without this file the <details> menu is a plain panel under the header and still works. With it, on a phone the menu
   is a drawer from the inline-start side (the right in Hebrew): a dimmed backdrop, the page behind it locked, focus kept
   inside, Escape, the backdrop, the close button and a link all close it. On a computer the header shrinks once the page
   is scrolled and the menu marks the section on screen. A visitor who asks for reduced motion gets state changes only. */
(function () {
  var d = document, root = d.documentElement, menu = d.querySelector("details.menu");
  var header = d.querySelector(".site-header");
  var still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  if (menu) {
    var summary = menu.querySelector("summary"), nav = menu.querySelector("nav");
    var back = d.createElement("div"), shut = d.createElement("button"), busy = null, last = null;
    back.setAttribute("data-menu-backdrop", "");
    back.setAttribute("aria-hidden", "true");
    shut.type = "button";
    shut.setAttribute("data-menu-close", "");
    shut.setAttribute("aria-label", "סגירת התפריט");
    shut.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
      'stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M6 6l12 12"/><path d="M18 6 6 18"/></svg>';
    nav.insertBefore(shut, nav.firstChild);
    menu.appendChild(back);
    if (nav.id) summary.setAttribute("aria-controls", nav.id);
    summary.setAttribute("aria-expanded", "false");
    menu.setAttribute("data-drawer", "");

    var shown = function () { return menu.hasAttribute("data-open"); };
    var focusable = function () {
      return Array.prototype.filter.call(nav.querySelectorAll("a[href], button"), function (el) { return el.offsetParent !== null; });
    };
    var finish = function () {
      if (busy) { clearTimeout(busy); busy = null; }
      if (shown()) return;
      menu.removeAttribute("open");
      if (header) header.removeAttribute("data-menu-active");
    };
    var open = function () {
      if (shown()) return;
      if (busy) { clearTimeout(busy); busy = null; }
      last = d.activeElement;
      if (header) header.setAttribute("data-menu-active", "");
      menu.setAttribute("open", "");
      root.setAttribute("data-menu-lock", "");
      summary.setAttribute("aria-expanded", "true");
      nav.getBoundingClientRect();                      // the drawer is laid out off-screen first, then slides in
      menu.setAttribute("data-open", "");
      shut.focus({ preventScroll: true });
    };
    var close = function (toggle) {
      if (!shown()) return;
      menu.removeAttribute("data-open");
      root.removeAttribute("data-menu-lock");
      summary.setAttribute("aria-expanded", "false");
      if (still) finish(); else busy = setTimeout(finish, 400);
      if (toggle) (last && last.focus ? last : summary).focus();
    };
    summary.addEventListener("click", function (ev) { ev.preventDefault(); if (shown()) close(true); else open(); });
    shut.addEventListener("click", function () { close(true); });
    back.addEventListener("click", function () { close(true); });
    nav.addEventListener("transitionend", function (ev) { if (ev.target === nav && !shown()) finish(); });
    nav.addEventListener("click", function (ev) {
      var a = ev.target.closest && ev.target.closest("a[href]");
      if (a) close(false);                              // the lock is gone before the browser scrolls to the link
    });
    d.addEventListener("keydown", function (ev) {
      if (!shown()) return;
      if (ev.key === "Escape") { ev.preventDefault(); close(true); return; }
      if (ev.key !== "Tab") return;
      var f = focusable(), first = f[0], end = f[f.length - 1];
      if (!f.length) { ev.preventDefault(); return; }
      if (!nav.contains(d.activeElement)) { ev.preventDefault(); first.focus(); }
      else if (ev.shiftKey && d.activeElement === first) { ev.preventDefault(); end.focus(); }
      else if (!ev.shiftKey && d.activeElement === end) { ev.preventDefault(); first.focus(); }
    });
    d.addEventListener("focusin", function (ev) { if (shown() && !nav.contains(ev.target)) focusable()[0].focus(); });
    window.addEventListener("resize", function () {
      if (shown() && getComputedStyle(menu).display === "none") { close(false); finish(); }   // the window grew past the phone's width
    });
  }

  if (!("IntersectionObserver" in window)) return;
  if (header) {
    var edge = d.createElement("div");                  // 3rem at the top of the page: out of view = scrolled
    edge.setAttribute("aria-hidden", "true");
    edge.style.cssText = "position:absolute;top:0;inset-inline-start:0;width:1px;height:3rem;visibility:hidden;pointer-events:none";
    d.body.insertBefore(edge, d.body.firstChild);
    new IntersectionObserver(function (es) {
      var gone = !es[es.length - 1].isIntersecting;
      if (gone) header.setAttribute("data-compact", ""); else header.removeAttribute("data-compact");
    }).observe(edge);
  }
  var links = Array.prototype.slice.call(d.querySelectorAll('.nav a[href^="#"], .menu nav a[href^="#"]'));
  var targets = [];
  links.forEach(function (a) {
    var id = a.getAttribute("href").slice(1), el = id && d.getElementById(id);
    if (el && targets.indexOf(el) < 0) targets.push(el);
  });
  if (targets.length) {
    var on = [];
    var mark = function () {
      var now = targets.filter(function (el) { return on.indexOf(el) >= 0; }).pop();
      links.forEach(function (a) {
        if (now && a.getAttribute("href") === "#" + now.id) a.setAttribute("aria-current", "location");
        else if (a.getAttribute("aria-current") === "location") a.removeAttribute("aria-current");
      });
    };
    var seen = new IntersectionObserver(function (es) {
      es.forEach(function (x) {
        var i = on.indexOf(x.target);
        if (x.isIntersecting && i < 0) on.push(x.target); else if (!x.isIntersecting && i >= 0) on.splice(i, 1);
      });
      mark();
    }, { rootMargin: "-25% 0px -65% 0px" });             // a thin band near the top of the screen: the section being read
    targets.forEach(function (el) { seen.observe(el); });
  }
})();
