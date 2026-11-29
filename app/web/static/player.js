(() => {
  const STORAGE_KEY = "music-catalog-player";
  const audio = document.getElementById("player-audio");
  const bar = document.getElementById("player");
  if (!audio || !bar) return;

  const title = document.getElementById("player-title");
  const artist = document.getElementById("player-artist");
  const position = document.getElementById("player-position");
  const previous = document.getElementById("player-prev");
  const next = document.getElementById("player-next");

  let state = { queue: [], index: 0, time: 0, playing: false };
  let pendingSeek = null;
  let lastSave = 0;
  let unloading = false;

  function save() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (_) {
      // Storage can be unavailable in private modes; playback still works.
    }
  }

  function load() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) state = JSON.parse(raw);
    } catch (_) {
      state = { queue: [], index: 0, time: 0, playing: false };
    }
    if (!Array.isArray(state.queue)) state.queue = [];
    state.index = Math.min(Math.max(Number(state.index) || 0, 0), Math.max(state.queue.length - 1, 0));
    state.time = Number(state.time) || 0;
    state.playing = Boolean(state.playing);
  }

  function current() {
    return state.queue[state.index];
  }

  function showInfo() {
    const track = current();
    if (!track) {
      bar.classList.add("hidden");
      return;
    }
    bar.classList.remove("hidden");
    title.textContent = track.title;
    artist.textContent = track.artist;
    position.textContent = `${state.index + 1} / ${state.queue.length}`;
  }

  function playCurrent(seek) {
    const track = current();
    if (!track) {
      bar.classList.add("hidden");
      return;
    }
    showInfo();
    pendingSeek = seek;
    audio.src = track.url;
    state.playing = true;
    save();
    audio.play().catch(() => {
      state.playing = false;
      save();
    });
  }

  function restore() {
    load();
    if (!state.queue.length) return;
    showInfo();
    pendingSeek = state.time;
    audio.src = current().url;
    if (state.playing) {
      audio.play().catch(() => {
        state.playing = false;
        save();
      });
    }
  }

  audio.addEventListener("loadedmetadata", () => {
    if (pendingSeek !== null && pendingSeek > 0 && pendingSeek < audio.duration) {
      audio.currentTime = pendingSeek;
    }
    pendingSeek = null;
  });

  audio.addEventListener("play", () => {
    state.playing = true;
    save();
  });

  audio.addEventListener("pause", () => {
    if (unloading) return;
    state.playing = false;
    save();
  });

  audio.addEventListener("timeupdate", () => {
    state.time = audio.currentTime;
    const now = Date.now();
    if (now - lastSave > 1000) {
      lastSave = now;
      save();
    }
  });

  audio.addEventListener("ended", () => {
    if (state.index < state.queue.length - 1) {
      state.index += 1;
      playCurrent(0);
    } else {
      state.playing = false;
      state.time = 0;
      save();
    }
  });

  previous.addEventListener("click", () => {
    if (!state.queue.length) return;
    if (audio.currentTime > 3 || state.index === 0) {
      audio.currentTime = 0;
    } else {
      state.index -= 1;
      playCurrent(0);
    }
  });

  next.addEventListener("click", () => {
    if (!state.queue.length) return;
    if (state.index < state.queue.length - 1) {
      state.index += 1;
      playCurrent(0);
    }
  });

  document.querySelectorAll("[data-track-index]").forEach((button) => {
    button.addEventListener("click", () => {
      const source = document.getElementById("track-queue");
      if (!source) return;
      state.queue = JSON.parse(source.textContent);
      state.index = Number(button.dataset.trackIndex) || 0;
      state.time = 0;
      playCurrent(0);
    });
  });

  const playAll = document.getElementById("play-all");
  if (playAll) {
    playAll.addEventListener("click", () => {
      const source = document.getElementById("track-queue");
      if (!source) return;
      const queue = JSON.parse(source.textContent);
      if (!queue.length) return;
      state.queue = queue;
      state.index = 0;
      state.time = 0;
      playCurrent(0);
    });
  }

  window.addEventListener("beforeunload", () => {
    unloading = true;
    save();
  });
  window.addEventListener("pagehide", () => {
    unloading = true;
    save();
  });
  restore();
})();
