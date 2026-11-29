(() => {
  const input = document.getElementById("root");
  const dialog = document.getElementById("folder-picker");
  if (!input || !dialog) return;

  const browse = document.getElementById("browse-folders");
  const pathLabel = document.getElementById("picker-path");
  const list = document.getElementById("picker-list");
  const error = document.getElementById("picker-error");
  const up = document.getElementById("picker-up");
  const home = document.getElementById("picker-home");
  const library = document.getElementById("picker-library");
  const select = document.getElementById("picker-select");
  const cancel = document.getElementById("picker-cancel");
  const close = document.getElementById("picker-close");
  const libraryRoot = dialog.dataset.library || "";
  const rootDir = dialog.dataset.root || input.value;
  const defaultRoot = libraryRoot || rootDir;

  let current = null;
  let parent = null;

  function setError(message) {
    error.textContent = message || "";
    error.classList.toggle("hidden", !message);
  }

  function render(data) {
    current = data.path;
    parent = data.parent;
    pathLabel.textContent = data.path;
    up.disabled = !parent;
    list.replaceChildren();

    if (!data.directories.length) {
      const empty = document.createElement("li");
      empty.className = "px-3 py-2 text-sm text-slate-500";
      empty.textContent = "No subfolders.";
      list.append(empty);
      return;
    }

    for (const dir of data.directories) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "block w-full rounded-md px-3 py-2 text-left font-mono text-sm text-slate-200 transition hover:bg-slate-800 hover:text-white";
      button.textContent = `${dir.name}/`;
      button.addEventListener("click", () => load(dir.path));
      item.append(button);
      list.append(item);
    }
  }

  async function load(path) {
    setError("");
    list.replaceChildren();
    try {
      const url = new URL("/scan/browse", window.location.origin);
      if (path) url.searchParams.set("path", path);
      const response = await fetch(url, { headers: { Accept: "application/json" } });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        setError(data.error || "Could not list that folder.");
        return;
      }
      render(data);
    } catch (_) {
      setError("Could not reach the server.");
    }
  }

  function open() {
    setError("");
    if (!dialog.open) dialog.showModal();
    load(input.value.trim() || defaultRoot);
  }

  browse.addEventListener("click", open);
  up.addEventListener("click", () => {
    if (parent) load(parent);
  });
  home.addEventListener("click", () => load(rootDir));
  if (library) library.addEventListener("click", () => load(libraryRoot));
  select.addEventListener("click", () => {
    if (!current) return;
    input.value = current;
    dialog.close();
  });
  cancel.addEventListener("click", () => dialog.close());
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
})();
