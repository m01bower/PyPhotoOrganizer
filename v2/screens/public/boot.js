/* Before the page draws: the theme, accent and text size chosen on this computer, so it never starts in the
   wrong one and changes (CC-087). The engine's /screen-choices.js has just put them in the browser's storage.
   The same choices are read again by src/theme/useTheme.ts and src/settings/appearance.ts. */
(function () {
  var root = document.documentElement;
  var get = function (name) {
    try { return window.localStorage.getItem("pyphoto." + name); } catch (e) { return null; }
  };
  var theme = get("theme");
  if (theme !== "dark" && theme !== "light")
    theme = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  root.dataset.theme = theme;
  var accent = get("accent");
  if (accent === "violet" || accent === "green" || accent === "amber") root.dataset.accent = accent;
  if (get("textSize") === "large") root.dataset.textSize = "large";
})();
