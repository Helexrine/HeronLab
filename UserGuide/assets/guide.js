/* HeronLab UserGuide — Synchronized Day/Night & Bilingual Controller */
(function () {
  var THEME_KEY = "heron.guide.theme";
  var LANG_KEY = "heron.guide.lang";

  function getStored(key, fallback) {
    try {
      return localStorage.getItem(key) || fallback;
    } catch (e) {
      return fallback;
    }
  }

  function setStored(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (e) {}
  }

  function applyTheme(theme) {
    var resolved = theme === "day" || theme === "night" ? theme : "day";
    document.documentElement.dataset.theme = resolved;
    document.documentElement.style.colorScheme = resolved === "night" ? "dark" : "light";
    var btn = document.getElementById("theme-toggle-btn");
    if (btn) {
      var lang = document.documentElement.dataset.lang || "zh";
      if (resolved === "day") {
        btn.textContent = lang === "zh" ? "☀ 白天 · 景泰蓝" : "☀ Day · Cloisonné";
      } else {
        btn.textContent = lang === "zh" ? "☾ 夜间 · 深夜钴蓝" : "☾ Night · Cobalt";
      }
    }
  }

  function applyLang(lang) {
    var resolved = lang === "en" ? "en" : "zh";
    document.documentElement.dataset.lang = resolved;
    document.documentElement.lang = resolved === "zh" ? "zh-CN" : "en";
    var btn = document.getElementById("lang-toggle-btn");
    if (btn) {
      btn.textContent = resolved === "zh" ? "中文 / EN" : "EN / 中文";
    }
    applyTheme(document.documentElement.dataset.theme || "day");
  }

  function initTocHighlight() {
    var links = Array.prototype.slice.call(document.querySelectorAll(".toc-list a[href^='#']"));
    if (links.length === 0) return;

    var sections = links
      .map(function (a) {
        return document.getElementById(a.getAttribute("href").slice(1));
      })
      .filter(Boolean);

    function onScroll() {
      var scrollY = window.scrollY + 120;
      var activeId = sections[0] ? sections[0].id : "";
      for (var i = 0; i < sections.length; i++) {
        if (sections[i].offsetTop <= scrollY) {
          activeId = sections[i].id;
        }
      }
      links.forEach(function (a) {
        a.classList.toggle("active", a.getAttribute("href") === "#" + activeId);
      });
    }

    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  document.addEventListener("DOMContentLoaded", function () {
    var initialTheme = getStored(
      THEME_KEY,
      window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "night"
        : "day"
    );
    var initialLang = getStored(LANG_KEY, "zh");

    applyTheme(initialTheme);
    applyLang(initialLang);

    var themeBtn = document.getElementById("theme-toggle-btn");
    if (themeBtn) {
      themeBtn.addEventListener("click", function () {
        var next = document.documentElement.dataset.theme === "night" ? "day" : "night";
        setStored(THEME_KEY, next);
        applyTheme(next);
      });
    }

    var langBtn = document.getElementById("lang-toggle-btn");
    if (langBtn) {
      langBtn.addEventListener("click", function () {
        var next = document.documentElement.dataset.lang === "zh" ? "en" : "zh";
        setStored(LANG_KEY, next);
        applyLang(next);
      });
    }

    initTocHighlight();
  });
})();
