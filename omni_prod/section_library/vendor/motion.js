/* 148AI section library motion (written by 148AI; needs gsap.min.js and ScrollTrigger.min.js beside it).
   Nothing is hidden until the visitor first scrolls, so a page that is only looked at (a crawler, a screenshot, a
   print) shows every section. A visitor who asks for reduced motion gets none of it. */
(function () {
  var g = window.gsap, S = window.ScrollTrigger;
  if (!g || !S || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  function start() {
    g.registerPlugin(S);
    document.querySelectorAll("[data-parallax]").forEach(function (img) {
      g.to(img, { yPercent: -12, ease: "none", scrollTrigger: { trigger: img.parentNode, start: "top top", end: "bottom top", scrub: true } });
    });
    window.addEventListener("scroll", arm, { passive: true, once: true });
  }
  var armed = false;
  function arm() {
    if (armed) return;
    armed = true;
    document.querySelectorAll("[data-reveal]").forEach(function (el) {
      if (el.getBoundingClientRect().top < window.innerHeight) return;
      g.fromTo(el, { autoAlpha: 0, y: 24 }, { autoAlpha: 1, y: 0, duration: 0.6, ease: "power2.out",
        scrollTrigger: { trigger: el, start: "top 92%", once: true } });
    });
    whenStill(function () { S.refresh(); });
  }
  // The refresh waits until the scroll has ended: called during the first scroll it cancelled a smooth scroll in progress, so a visitor's
  // first click on a menu link moved the page 2 px and stopped (2026-12-25). scrollend where the browser has it (Safari since 26.2), and a
  // quiet time of 200 ms after the last scroll event everywhere (older Safari has no scrollend); whichever comes first, once.
  function whenStill(fn) {
    var done = false, t = 0;
    function go() {
      if (done) return;
      done = true; clearTimeout(t);
      window.removeEventListener("scroll", wait); window.removeEventListener("scrollend", go);
      fn();
    }
    function wait() { clearTimeout(t); t = setTimeout(go, 200); }
    if ("onscrollend" in window) window.addEventListener("scrollend", go);
    window.addEventListener("scroll", wait, { passive: true });
    wait();
  }
  // An address with a hash: the browser scrolls to its section as the page loads. ScrollTrigger refreshes itself on the window's load event,
  // which cancelled that scroll (the page stopped short and the section stayed hidden), so with a hash nothing starts before the page has
  // loaded and stopped scrolling; the first scroll after that is the visitor's.
  if (location.hash) {
    var begin = function () { whenStill(start); };
    if (document.readyState === "complete") begin(); else window.addEventListener("load", begin, { once: true });
  } else {
    start();
  }
})();
