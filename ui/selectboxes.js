(() => {
  window.promptCompilerSelects?.disconnect();
  const selector = '[data-testid="stSelectbox"] input[role="combobox"][inputmode="none"]:not([readonly])';
  function lockTextEntry() {
    for (const input of document.querySelectorAll(selector)) {
      input.readOnly = true;
    }
  }
  // Streamlit can replace controls after a rerun. Keep pasted and composed text out of each new input.
  const observer = new MutationObserver(lockTextEntry);
  observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["inputmode"] });
  window.promptCompilerSelects = observer;
  lockTextEntry();
})();
