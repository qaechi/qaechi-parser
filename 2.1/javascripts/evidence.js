// Home page demo: pointing at a value highlights the text it was read from, and back.
// Works with Material's instant navigation (document$ fires on every page load).
(function () {
  function wire(root) {
    root.querySelectorAll("[data-evidence]").forEach(function (box) {
      if (box.dataset.wired) return;
      box.dataset.wired = "1";
      var items = box.querySelectorAll(".qaechi-ev");
      function show(key) {
        items.forEach(function (el) {
          el.classList.toggle("is-on", el.dataset.ev === key);
        });
        box.classList.toggle("is-null", key === "none");
      }
      function clear() {
        items.forEach(function (el) { el.classList.remove("is-on"); });
        box.classList.remove("is-null");
      }
      items.forEach(function (el) {
        el.addEventListener("mouseenter", function () { show(el.dataset.ev); });
        el.addEventListener("focus", function () { show(el.dataset.ev); });
        el.addEventListener("click", function () { show(el.dataset.ev); });
        el.addEventListener("mouseleave", clear);
        el.addEventListener("blur", clear);
      });
    });
  }
  if (typeof document$ !== "undefined") {
    document$.subscribe(function () { wire(document); });
  } else {
    document.addEventListener("DOMContentLoaded", function () { wire(document); });
  }
})();
