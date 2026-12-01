/* 148AI section library motion (written by 148AI; needs gsap.min.js and ScrollTrigger.min.js beside it).
   Nothing is hidden until the visitor first scrolls, so a page that is only looked at (a crawler, a screenshot, a
   print) shows every section. A visitor who asks for reduced motion gets none of it. */
(function () {
  var g = window.gsap, S = window.ScrollTrigger;
  if (!g || !S || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  g.registerPlugin(S);
  document.querySelectorAll("[data-parallax]").forEach(function (img) {
    g.to(img, { yPercent: -12, ease: "none", scrollTrigger: { trigger: img.parentNode, start: "top top", end: "bottom top", scrub: true } });
  });
  var armed = false;
  function arm() {
    if (armed) return;
    armed = true;
    document.querySelectorAll("[data-reveal]").forEach(function (el) {
      if (el.getBoundingClientRect().top < window.innerHeight) return;
      g.fromTo(el, { autoAlpha: 0, y: 24 }, { autoAlpha: 1, y: 0, duration: 0.6, ease: "power2.out",
        scrollTrigger: { trigger: el, start: "top 92%", once: true } });
    });
    S.refresh();
  }
  window.addEventListener("scroll", arm, { passive: true, once: true });
})();
