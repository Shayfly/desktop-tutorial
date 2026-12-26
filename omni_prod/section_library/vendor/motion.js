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
  // first click on a menu link moved the page 2 px and stopped (2026-12-25). scrollend where the browser has it (Safari since 26.2); where it
  // has not (older Safari), 200 ms without a scroll event. With no scroll at all, 200 ms.
  function whenStill(fn) {
    var done = false, t = 0, native = "onscrollend" in window;
    function go() {
      if (done) return;
      done = true; clearTimeout(t);
      window.removeEventListener("scroll", moved); window.removeEventListener("scrollend", go);
      fn();
    }
    function moved() { clearTimeout(t); if (!native) t = setTimeout(go, 200); }   // with scrollend, only scrollend ends a scroll
    if (native) window.addEventListener("scrollend", go);
    window.addEventListener("scroll", moved, { passive: true });
    t = setTimeout(go, 200);
  }
  // Nothing starts before the page has loaded and stopped scrolling. ScrollTrigger refreshes itself on the window's load event, and a
  // refresh during a scroll cancels it: a menu link clicked while a picture was still loading, or the browser's own scroll to the section of
  // an address with a hash, stopped short (and the hash's section stayed hidden). The first scroll after the start is the visitor's.
  function begin() { whenStill(start); }
  if (document.readyState === "complete") begin(); else window.addEventListener("load", begin, { once: true });
})();
