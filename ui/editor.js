(() => {
  window.promptCompilerEditor?.disconnect();
  let input = null;
  let controls = null;
  let gutter = null;
  let listener = null;
  let redraw = null;
  let renderedValue = null;
  let renderedLines = null;
  function attach() {
    const workspace = document.querySelector(".st-key-pc_prompt_workspace");
    const nextInput = workspace?.querySelector("textarea");
    const nextControls = workspace?.querySelector("[data-pc-editor]");
    if (input === nextInput && controls === nextControls) {
      if (input && controls && (input.value !== renderedValue || controls.dataset.lines !== renderedLines)) redraw?.();
      return;
    }
    listener?.abort();
    gutter?.remove();
    input?.classList.remove("pc-numbered");
    input = nextInput;
    controls = nextControls;
    if (!input || !controls) return;
    listener = new AbortController();
    const options = { signal: listener.signal };
    input.classList.add("pc-numbered");
    const box = input.closest("[data-testid=stTextArea]").querySelector("[data-baseweb=textarea]") || input.parentElement;
    box.classList.add("pc-editor-box");
    gutter = document.createElement("div");
    gutter.className = "pc-gutter";
    gutter.setAttribute("aria-hidden", "true");
    const rows = document.createElement("div");
    gutter.append(rows);
    box.append(gutter);
    function scroll() { rows.style.transform = "translateY(" + (-input.scrollTop) + "px)"; }
    function render() {
      renderedValue = input.value;
      renderedLines = controls.dataset.lines;
      const marked = new Set(renderedLines.split(","));
      rows.replaceChildren(...input.value.split("\n").map((_, index) => {
        const line = document.createElement("div");
        line.textContent = String(index + 1);
        if (marked.has(line.textContent)) line.className = "pc-highlight";
        return line;
      }));
      controls.querySelector(".pc-count").textContent =
        [...input.value].length + " / " + controls.dataset.limit + " " + controls.dataset.chars;
      scroll();
    }
    redraw = render;
    input.addEventListener("input", render, options);
    input.addEventListener("scroll", scroll, options);
    controls.querySelector("button").addEventListener("click", async event => {
      const button = event.currentTarget;
      try {
        await navigator.clipboard.writeText(input.value);
        const label = button.textContent;
        button.textContent = controls.dataset.copied;
        window.setTimeout(() => { button.textContent = label; }, 1400);
      } catch {
        input.focus();
        input.select();
        controls.querySelector(".pc-count").textContent = controls.dataset.copyFailed;
      }
    }, options);
    render();
  }
  const observer = new MutationObserver(attach);
  observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-lines"] });
  window.promptCompilerEditor = {
    disconnect() {
      observer.disconnect();
      listener?.abort();
      gutter?.remove();
      input?.classList.remove("pc-numbered");
    }
  };
  attach();
})();
