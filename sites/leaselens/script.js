(() => {
  "use strict";

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)").matches;

  document.querySelectorAll("[data-year]").forEach((node) => {
    node.textContent = new Date().getFullYear();
  });

  const header = document.querySelector("[data-header]");
  const onScroll = () => {
    if (header) header.classList.toggle("is-scrolled", window.scrollY > 24);
  };
  onScroll();
  window.addEventListener("scroll", onScroll, { passive: true });

  const menuToggle = document.querySelector("[data-menu-toggle]");
  const nav = document.querySelector("[data-nav]");
  if (menuToggle && nav) {
    menuToggle.addEventListener("click", () => {
      const open = nav.classList.toggle("is-open");
      menuToggle.setAttribute("aria-expanded", String(open));
      document.body.classList.toggle("is-locked", open);
    });
    nav.querySelectorAll("a").forEach((link) =>
      link.addEventListener("click", () => {
        nav.classList.remove("is-open");
        menuToggle.setAttribute("aria-expanded", "false");
        document.body.classList.remove("is-locked");
      })
    );
  }

  if (finePointer && !reduceMotion) {
    const glow = document.querySelector(".cursor-glow");
    if (glow) {
      const xTo = gsap.quickTo(glow, "x", { duration: 0.55, ease: "power3" });
      const yTo = gsap.quickTo(glow, "y", { duration: 0.55, ease: "power3" });
      window.addEventListener(
        "pointermove",
        (event) => {
          xTo(event.clientX);
          yTo(event.clientY);
        },
        { passive: true }
      );
    }

    document.querySelectorAll(".btn").forEach((button) => {
      button.addEventListener("pointermove", (event) => {
        const rect = button.getBoundingClientRect();
        const x = (event.clientX - rect.left - rect.width / 2) * 0.08;
        const y = (event.clientY - rect.top - rect.height / 2) * 0.12;
        gsap.to(button, { x, y, duration: 0.25, ease: "power2.out" });
      });
      button.addEventListener("pointerleave", () => {
        gsap.to(button, { x: 0, y: 0, duration: 0.35, ease: "power2.out" });
      });
    });
  }

  if (reduceMotion) {
    document.documentElement.classList.add("no-motion");
    document.querySelectorAll("[data-reveal], [data-hero]").forEach((el) => {
      el.style.opacity = "1";
      el.style.transform = "none";
    });
    return;
  }

  if (!window.gsap || !window.ScrollTrigger) {
    document.querySelectorAll("[data-reveal], [data-hero]").forEach((el) => {
      el.style.opacity = "1";
      el.style.transform = "none";
    });
    return;
  }

  gsap.registerPlugin(ScrollTrigger);

  const heroTimeline = gsap.timeline({ defaults: { ease: "power3.out" } });
  heroTimeline
    .from("[data-hero]", { y: 26, opacity: 0, duration: 0.9, stagger: 0.09 })
    .from(
      "[data-hero-visual]",
      { y: 30, opacity: 0, scale: 0.96, duration: 1.1 },
      "-=0.6"
    );

  gsap.utils.toArray("[data-reveal]").forEach((element) => {
    gsap.from(element, {
      y: 32,
      opacity: 0,
      duration: 0.85,
      ease: "power3.out",
      scrollTrigger: {
        trigger: element,
        start: "top 88%",
        once: true
      }
    });
  });

  const howPin = document.querySelector("[data-how-pin]");
  const steps = gsap.utils.toArray(".how-step");
  const panels = gsap.utils.toArray(".how-panel");

  function activateStep(index) {
    steps.forEach((step, i) => step.classList.toggle("is-active", i === index));
    panels.forEach((panel, i) => panel.classList.toggle("is-active", i === index));
  }

  if (howPin && steps.length && panels.length) {
    const media = gsap.matchMedia();
    media.add("(min-width: 981px)", () => {
      ScrollTrigger.create({
        trigger: howPin,
        start: "top 92px",
        end: "+=200%",
        pin: true,
        anticipatePin: 1,
        onUpdate: (self) => {
          const index = Math.min(
            steps.length - 1,
            Math.floor(self.progress * steps.length)
          );
          activateStep(index);
        }
      });
    });
    media.add("(max-width: 980px)", () => {
      steps.forEach((step, index) => {
        ScrollTrigger.create({
          trigger: step,
          start: "top 70%",
          onEnter: () => activateStep(index),
          onEnterBack: () => activateStep(index)
        });
      });
    });
  }

  document.querySelectorAll(".faq-list details").forEach((detail) => {
    detail.addEventListener("toggle", () => {
      if (detail.open) {
        document.querySelectorAll(".faq-list details").forEach((other) => {
          if (other !== detail) other.open = false;
        });
      }
    });
  });

  window.addEventListener("load", () => ScrollTrigger.refresh());
})();
