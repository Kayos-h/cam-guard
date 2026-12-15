(() => {
  "use strict";

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  document.querySelectorAll("[data-year]").forEach((node) => {
    node.textContent = new Date().getFullYear();
  });

  const header = document.querySelector("[data-header]");
  const progress = document.querySelector("[data-progress]");
  let scrollQueued = false;

  const updateScrollState = () => {
    if (header) header.classList.toggle("is-scrolled", window.scrollY > 24);
    if (progress) {
      const max = document.documentElement.scrollHeight - window.innerHeight;
      const value = max > 0 ? Math.min(1, window.scrollY / max) : 0;
      progress.style.transform = `scaleX(${value})`;
    }
    scrollQueued = false;
  };

  const onScroll = () => {
    if (scrollQueued) return;
    scrollQueued = true;
    window.requestAnimationFrame(updateScrollState);
  };

  updateScrollState();
  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", updateScrollState);

  const menuToggle = document.querySelector("[data-menu-toggle]");
  const nav = document.querySelector("[data-nav]");
  if (menuToggle && nav) {
    const closeMenu = () => {
      nav.classList.remove("is-open");
      menuToggle.setAttribute("aria-expanded", "false");
      document.body.classList.remove("is-locked");
    };

    menuToggle.addEventListener("click", () => {
      const open = nav.classList.toggle("is-open");
      menuToggle.setAttribute("aria-expanded", String(open));
      document.body.classList.toggle("is-locked", open);
    });

    nav.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", closeMenu);
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeMenu();
    });

    window.addEventListener("resize", () => {
      if (window.innerWidth > 720) closeMenu();
    });
  }

  if (reduceMotion || !("IntersectionObserver" in window)) {
    return;
  }

  document.documentElement.classList.add("motion-ready");

  const animateCount = (element) => {
    if (element.dataset.counted === "true") return;
    const target = Number(element.dataset.count || 0);
    if (!Number.isFinite(target) || target <= 0) return;
    element.dataset.counted = "true";
    const duration = 900;
    const start = performance.now();
    const format = (value) => `Rs ${Math.round(value).toLocaleString("en-IN")}`;

    const tick = (now) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      element.textContent = format(target * eased);
      if (t < 1) window.requestAnimationFrame(tick);
    };
    window.requestAnimationFrame(tick);
  };

  const selectors = [
    ".section-head",
    ".make-card",
    ".product-card",
    ".outcome-card",
    ".process-step",
    ".about-grid > div",
    ".contact-card"
  ];

  const elements = Array.from(document.querySelectorAll(selectors.join(",")));
  elements.forEach((element) => element.setAttribute("data-reveal", ""));

  elements.forEach((element) => {
    const siblings = Array.from(element.parentElement?.children || []).filter(
      (child) => child.hasAttribute("data-reveal")
    );
    const index = siblings.indexOf(element);
    element.style.setProperty("--delay", `${Math.min(index, 5) * 70}ms`);
  });

  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add("is-visible");
        entry.target
          .querySelectorAll("[data-count]")
          .forEach((counter) => animateCount(counter));
        observer.unobserve(entry.target);
      });
    },
    { threshold: 0.12, rootMargin: "0px 0px -8% 0px" }
  );

  elements.forEach((element) => observer.observe(element));
})();
