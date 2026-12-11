"use strict";

(() => {
  const get = id => document.getElementById(id);
  const tabs = [...document.querySelectorAll(".desk-tabs [role=tab]")];
  const tabBar = tabs[0].parentElement;

  function select(tab, focus = false) {
    for (const option of tabs) {
      const active = option === tab;
      option.setAttribute("aria-selected", String(active));
      option.tabIndex = active ? 0 : -1;
      get(option.getAttribute("aria-controls")).hidden = !active;
    }
    if (focus) tab.focus();
  }
  tabBar.addEventListener("click", event => {
    const tab = event.target.closest("[role=tab]");
    if (tab) select(tab);
  });
  tabBar.addEventListener("keydown", event => {
    const i = tabs.indexOf(document.activeElement);
    const step = {ArrowLeft: -1, ArrowRight: 1}[event.key];
    if (i < 0 || (!step && event.key !== "Home" && event.key !== "End")) return;
    event.preventDefault();
    const position = step ? (i + step + tabs.length) % tabs.length : event.key === "Home" ? 0 : tabs.length - 1;
    select(tabs[position], true);
  });

  const chartDialog = get("chart-dialog");
  const chartPanel = get("chart-panel");
  const expand = get("chart-expand");
  expand.addEventListener("click", () => {
    get("chart-overlay-slot").append(chartPanel);
    chartDialog.showModal();
  });
  chartDialog.addEventListener("close", () => {
    get("chart-slot").append(chartPanel);
    expand.focus({preventScroll: true});
  });
  const openers = new WeakMap();
  for (const dialog of document.querySelectorAll("dialog")) {
    dialog.addEventListener("close", () => {
      const opener = openers.get(dialog);
      if (opener?.isConnected && !opener.disabled) opener.focus({preventScroll: true});
    });
  }
  document.addEventListener("click", event => {
    const opener = event.target.closest("button[data-dialog]");
    const closer = event.target.closest("button[data-dismiss]");
    const link = event.target.closest("button[data-focus]");
    if (opener) {
      const dialog = get(opener.dataset.dialog);
      openers.set(dialog, opener);
      dialog.showModal();
    } else if (closer) {
      closer.closest("dialog").close();
    } else if (link) {
      const target = get(link.dataset.focus);
      target.focus({preventScroll: true});
      target.scrollIntoView({block: "nearest"});
    }
  });
  get("guide-dialog").addEventListener("close", () => get("hero-film").pause());

  const statusSource = get("engine-status");
  const statusDialog = get("status-dialog");
  function updateStatusDetails() {
    if (!statusDialog.open) return;
    const phase = statusDialog.querySelector("[data-status-phase]");
    const message = statusDialog.querySelector("[data-status-message]");
    phase.textContent = get("engine-state").textContent;
    message.textContent = get("engine-message").textContent;
  }
  new MutationObserver(updateStatusDetails).observe(statusSource, {childList: true, subtree: true});
  statusDialog.addEventListener("toggle", updateStatusDetails);

  const presets = [...document.querySelectorAll(".amount-presets [data-budget]")];
  const amount = get("amount");
  function presetState() {
    for (const preset of presets) {
      const value = Number(preset.dataset.budget);
      preset.disabled = Boolean(amount.max && value > Number(amount.max));
      preset.setAttribute("aria-pressed", String(Number(amount.value) === value));
    }
  }
  for (const preset of presets) {
    preset.addEventListener("click", () => {
      amount.value = preset.dataset.budget;
      amount.dispatchEvent(new Event("input", {bubbles: true}));
    });
  }
  amount.addEventListener("input", presetState);
  document.addEventListener("proofline:state", presetState);
  document.addEventListener("proofline:plan", () => {
    const plan = get("review-title");
    plan.parentElement.parentElement.scrollIntoView({block: "nearest"});
  });
  document.addEventListener("proofline:reset", () => get("settings-dialog").close());
})();
