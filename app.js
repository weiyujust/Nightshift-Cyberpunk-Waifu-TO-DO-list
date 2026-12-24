(function () {
  const listEl = document.getElementById("list");
  const whoEl = document.getElementById("who");
  const lineEl = document.getElementById("line");
  const subEl = document.getElementById("sub");
  const portrait = document.getElementById("portrait-wrap");
  const input = document.getElementById("input");
  const form = document.getElementById("composer");
  const pinBtn = document.getElementById("pin");
  const bootBtn = document.getElementById("boot");
  const bootNote = document.getElementById("boot-note");
  const tabOpen = document.getElementById("tab-open");
  const tabDone = document.getElementById("tab-done");
  const countOpen = document.getElementById("count-open");
  const countDone = document.getElementById("count-done");
  const grip = document.getElementById("grip");

  let tasks = [];
  let tab = "open";
  let onTop = true;
  let autostart = true;
  let characters = [];
  let characterId = "ori";
  let lineOverride = null;
  let lineTimer = 0;

  const params = new URLSearchParams(location.search);
  const preview = params.get("preview");

  function bridge() {
    return window.pywebview && window.pywebview.api;
  }

  function counts() {
    let open = 0;
    let done = 0;
    for (const task of tasks) {
      if (task.done) done += 1;
      else open += 1;
    }
    return { open, done };
  }

  function mood() {
    const { open, done } = counts();
    if (tab === "done") {
      return {
        pleased: false,
        line: "Old receipts.",
        sub: done === 0 ? "Nothing filed." : done === 1 ? "1 filed" : done + " filed",
      };
    }
    if (open === 0 && done > 0) {
      return { pleased: true, line: "Bar's clear.", sub: "Nothing open." };
    }
    if (open === 0) {
      return { pleased: false, line: "Quiet night.", sub: "Add the first order." };
    }
    return {
      pleased: false,
      line: "Orders are up.",
      sub: open === 1 ? "1 still open" : open + " still open",
    };
  }

  function renderSpeech() {
    const state = mood();
    const shown = lineOverride || state;
    lineEl.textContent = shown.line;
    subEl.textContent = shown.sub;
    const smiling = lineOverride ? !!lineOverride.pleased : state.pleased;
    portrait.classList.toggle("pleased", smiling);
    showFace();
  }

  function packCharacter(id) {
    return {
      id: id,
      label: id.charAt(0).toUpperCase() + id.slice(1),
      idle: "assets/" + id + "-idle.jpg",
      smile: "assets/" + id + "-smile.jpg",
      blink: "assets/" + id + "-blink.jpg",
      smileBlink: "assets/" + id + "-smile-blink.jpg",
    };
  }

  function currentCharacter() {
    for (const character of characters) {
      if (character.id === characterId) return character;
    }
    return characters[0] || null;
  }

  function applyCharacter() {
    const character = currentCharacter();
    if (!character) return;
    const frames = {
      "idle open": character.idle,
      "idle shut": character.blink || character.idle,
      "smile open": character.smile,
      "smile shut": character.smileBlink || character.smile,
    };
    portrait.querySelectorAll(".face").forEach(function (img) {
      const key = (img.classList.contains("smile") ? "smile" : "idle") + " " + (img.classList.contains("shut") ? "shut" : "open");
      if (img.getAttribute("src") !== frames[key]) img.src = frames[key];
    });
    whoEl.textContent = character.label + ":";
    portrait.setAttribute("aria-label", "Switch character, now " + character.label);
  }

  function useCast(list, selected) {
    characters = Array.isArray(list) && list.length ? list : [packCharacter("ori")];
    characterId = selected && characters.some(function (character) { return character.id === selected; })
      ? selected
      : characters[0].id;
    applyCharacter();
  }

  function showFace() {
    const pleased = portrait.classList.contains("pleased");
    const shut = portrait.classList.contains("blink");
    const active = pleased ? (shut ? "smile shut" : "smile open") : (shut ? "idle shut" : "idle open");
    portrait.querySelectorAll(".face").forEach(function (img) {
      img.classList.toggle("show", img.classList.contains(active.split(" ")[0]) && img.classList.contains(active.split(" ")[1]));
    });
  }

  portrait.addEventListener("click", function () {
    if (characters.length < 2) return;
    const index = characters.findIndex(function (character) { return character.id === characterId; });
    characterId = characters[(index + 1) % characters.length].id;
    applyCharacter();
    showFace();
    const api = bridge();
    if (api) api.set_character(characterId);
  });

  function scheduleBlink() {
    const wait = 2600 + Math.random() * 3400;
    window.setTimeout(function () {
      portrait.classList.add("blink");
      showFace();
      window.setTimeout(function () {
        portrait.classList.remove("blink");
        showFace();
        if (Math.random() < 0.28) {
          window.setTimeout(function () {
            portrait.classList.add("blink");
            showFace();
            window.setTimeout(function () {
              portrait.classList.remove("blink");
              showFace();
              scheduleBlink();
            }, 90);
          }, 130);
        } else {
          scheduleBlink();
        }
      }, 120);
    }, wait);
  }

  const QUIPS = {
    add: [
      ["On the tab.", "I'll keep that cold."],
      ["Noted.", "Another one for the rail."],
      ["Coming right up.", "Don't let it sit."],
      ["Got it.", "Written where I can see it."],
    ],
    finish: [
      ["Down the hatch.", "That one's done."],
      ["Clean glass.", "Nice work."],
      ["Tab's lighter.", "One less on the rail."],
      ["There we go.", "You can breathe."],
    ],
    drop: [
      ["Spilled it.", "Gone. No charge."],
      ["Wiped.", "Pretend it never landed."],
      ["Scratch that.", "Some orders walk out."],
      ["Dumped.", "Not every drink gets served."],
    ],
  };

  function flash(line, sub, smile) {
    lineOverride = { line: line, sub: sub, pleased: !!smile };
    renderSpeech();
    window.clearTimeout(lineTimer);
    lineTimer = window.setTimeout(function () {
      lineOverride = null;
      renderSpeech();
    }, 2200);
  }

  function say(kind) {
    const lines = QUIPS[kind];
    const pair = lines[Math.floor(Math.random() * lines.length)];
    flash(pair[0], pair[1], true);
  }

  function applyPin() {
    pinBtn.classList.toggle("on", onTop);
    pinBtn.setAttribute("aria-pressed", onTop ? "true" : "false");
    pinBtn.title = onTop ? "Stays on top" : "Keep on top";
    pinBtn.setAttribute("aria-label", pinBtn.title);
  }

  function applyBoot() {
    bootBtn.classList.toggle("on", autostart);
    bootBtn.textContent = autostart ? "AUTO ON" : "AUTO OFF";
    bootBtn.setAttribute("aria-pressed", autostart ? "true" : "false");
    const label = autostart ? "Opens when the computer starts" : "Does not open when the computer starts";
    bootBtn.title = label;
    bootBtn.setAttribute("aria-label", label);
    bootNote.textContent = autostart ? "Door's unlocked at sign-in" : "Bar stays dark";
    document.querySelector(".app").classList.toggle("shift-on", autostart);
    bootBtn.closest(".bootbar").classList.toggle("live", autostart);
  }

  function visibleTasks() {
    return tasks
      .filter(function (task) {
        return tab === "done" ? task.done : !task.done;
      })
      .sort(function (a, b) {
        if (tab === "done") return (b.finished || 0) - (a.finished || 0);
        return (b.created || 0) - (a.created || 0);
      });
  }

  function renderList() {
    const { open, done } = counts();
    countOpen.textContent = String(open);
    countDone.textContent = String(done);
    tabOpen.classList.toggle("active", tab === "open");
    tabDone.classList.toggle("active", tab === "done");
    tabOpen.setAttribute("aria-selected", tab === "open" ? "true" : "false");
    tabDone.setAttribute("aria-selected", tab === "done" ? "true" : "false");

    listEl.replaceChildren();
    const rows = visibleTasks();
    if (rows.length === 0) {
      const empty = document.createElement("p");
      empty.className = "empty";
      if (tab === "done") empty.textContent = "Nothing finished yet.";
      else if (done > 0) empty.textContent = "All poured.";
      else empty.textContent = "No orders yet.";
      listEl.appendChild(empty);
      return;
    }

    for (const task of rows) {
      const row = document.createElement("div");
      row.className = "task" + (task.done ? " done" : "");
      row.dataset.id = task.id;
      row.setAttribute("role", "listitem");

      const check = document.createElement("button");
      check.type = "button";
      check.className = "check" + (task.done ? " on" : "");
      check.setAttribute("aria-label", task.done ? "Move back to open" : "Mark done");
      check.title = task.done ? "Move back to open" : "Mark done";
      check.addEventListener("click", function () {
        onToggle(task.id);
      });

      const text = document.createElement("p");
      text.className = "text";
      text.textContent = task.text;
      text.title = "Double-click to edit";
      text.addEventListener("dblclick", function () {
        onEdit(task.id, text);
      });

      const del = document.createElement("button");
      del.type = "button";
      del.className = "del";
      del.textContent = "DEL";
      del.setAttribute("aria-label", "Delete task");
      del.title = "Delete";
      del.addEventListener("mousedown", function (event) {
        event.stopPropagation();
      });
      del.addEventListener("click", function () {
        onDelete(task.id);
      });

      row.append(check, text, del);
      listEl.appendChild(row);
    }

    if (tab === "done") {
      const footer = document.createElement("div");
      footer.className = "clear-row";
      const clear = document.createElement("button");
      clear.type = "button";
      clear.className = "clear";
      clear.textContent = "CLEAR DONE";
      clear.addEventListener("click", clearDone);
      footer.appendChild(clear);
      listEl.appendChild(footer);
    }
  }

  function render() {
    renderSpeech();
    renderList();
    applyPin();
    applyBoot();
    applyCharacter();
  }

  function newId() {
    return "t" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  }

  async function persist() {
    const api = bridge();
    if (!api) return;
    try {
      await api.save_tasks(tasks.map(function (task) {
        return {
          id: task.id,
          text: task.text,
          done: !!task.done,
          created: task.created || Date.now(),
          finished: task.finished || null,
        };
      }));
    } catch (err) {
      flash("Save failed.", "Try that again.");
    }
  }

  function onToggle(id) {
    const task = tasks.find(function (item) { return item.id === id; });
    if (!task) return;
    const finishing = !task.done;
    const row = listEl.querySelector('[data-id="' + CSS.escape(task.id) + '"]');
    const apply = function () {
      task.done = finishing;
      task.finished = finishing ? Date.now() : null;
      if (finishing) say("finish");
      else flash("Back in the queue.", "Still open.");
      render();
      persist();
    };
    if (row) {
      row.classList.add("leaving");
      window.setTimeout(apply, 170);
    } else {
      apply();
    }
  }

  function onDelete(id) {
    const row = listEl.querySelector('[data-id="' + CSS.escape(id) + '"]');
    const apply = function () {
      tasks = tasks.filter(function (task) { return task.id !== id; });
      say("drop");
      render();
      persist();
    };
    if (row) {
      row.classList.add("leaving");
      window.setTimeout(apply, 170);
    } else {
      apply();
    }
  }

  function onEdit(id, textNode) {
    const task = tasks.find(function (item) { return item.id === id; });
    if (!task) return;
    const field = document.createElement("input");
    field.className = "edit";
    field.value = task.text;
    field.maxLength = 240;
    field.setAttribute("aria-label", "Edit task");
    textNode.replaceWith(field);
    field.focus();
    field.select();
    let closed = false;
    const finish = function (save) {
      if (closed) return;
      closed = true;
      if (save) {
        const next = field.value.trim();
        if (next) task.text = next;
      }
      render();
      persist();
    };
    field.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        finish(true);
      } else if (event.key === "Escape") {
        event.preventDefault();
        finish(false);
      }
    });
    field.addEventListener("blur", function () { finish(true); });
  }

  function clearDone() {
    tasks = tasks.filter(function (task) { return !task.done; });
    say("drop");
    render();
    persist();
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    tasks.unshift({
      id: newId(),
      text: text,
      done: false,
      created: Date.now(),
      finished: null,
    });
    input.value = "";
    tab = "open";
    say("add");
    render();
    persist();
  });

  tabOpen.addEventListener("click", function () {
    tab = "open";
    lineOverride = null;
    render();
  });

  tabDone.addEventListener("click", function () {
    tab = "done";
    lineOverride = null;
    render();
  });

  document.querySelectorAll(".win").forEach(function (btn) {
    btn.addEventListener("mousedown", function (event) {
      event.stopPropagation();
    });
  });

  bootBtn.addEventListener("mousedown", function (event) {
    event.stopPropagation();
  });

  bootBtn.addEventListener("click", function () {
    autostart = !autostart;
    applyBoot();
    const turningOn = autostart;
    flash(
      turningOn ? "Lights up." : "Lights down.",
      turningOn ? "I'll be here when you sign in." : "The bar stays dark."
    );
    const api = bridge();
    if (!api) return;
    api.set_autostart(turningOn).then(function (result) {
      autostart = !!(result && result.autostart);
      applyBoot();
    }).catch(function () {
      autostart = !turningOn;
      applyBoot();
      flash("Couldn't change it.", "Startup shortcut stayed put.");
    });
  });

  pinBtn.addEventListener("click", function () {
    onTop = !onTop;
    applyPin();
    const api = bridge();
    if (!api) return;
    api.set_on_top(onTop).catch(function () {
      onTop = !onTop;
      applyPin();
    });
  });

  document.getElementById("min").addEventListener("click", function () {
    const api = bridge();
    if (api) api.minimize();
  });

  document.getElementById("close").addEventListener("click", function () {
    const api = bridge();
    if (api) api.close_window();
  });

  grip.addEventListener("pointerdown", async function (event) {
    const api = bridge();
    if (!api || event.button !== 0) return;
    event.preventDefault();
    grip.setPointerCapture(event.pointerId);
    const bounds = await api.get_bounds();
    const origin = { sx: event.screenX, sy: event.screenY, w: bounds.width, h: bounds.height };
    let queued = false;
    let pending = null;
    function queue(w, h) {
      pending = [w, h];
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () {
        queued = false;
        api.set_size(Math.round(pending[0]), Math.round(pending[1]));
      });
    }
    function move(ev) {
      queue(origin.w + (ev.screenX - origin.sx), origin.h + (ev.screenY - origin.sy));
    }
    function up() {
      grip.removeEventListener("pointermove", move);
      grip.removeEventListener("pointerup", up);
      api.remember_bounds();
    }
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", up);
  });

  function seedPreview() {
    const now = Date.now();
    tasks = [
      { id: "a", text: "Restock lime syrup", done: false, created: now - 3000, finished: null },
      { id: "b", text: "Wipe the counter", done: false, created: now - 2000, finished: null },
      { id: "c", text: "Check the ice machine", done: false, created: now - 1000, finished: null },
      { id: "d", text: "Lock the back door", done: true, created: now - 8000, finished: now - 1000 },
    ];
    if (preview === "done") tab = "done";
    if (preview === "clear") {
      tab = "open";
      tasks = tasks.filter(function (task) { return task.done; });
    }
  }

  async function boot() {
    document.body.classList.remove("loading");
    if (preview) {
      if (preview === "shut") autostart = false;
      useCast([packCharacter("Nina"), packCharacter("ori")], preview === "ori" ? "ori" : "Nina");
      seedPreview();
      render();
      if (preview === "smile") say("finish");
      return;
    }
    const api = bridge();
    if (!api) {
      render();
      return;
    }
    try {
      const state = await api.load_state();
      tasks = Array.isArray(state.tasks) ? state.tasks : [];
      onTop = state.on_top !== false;
      autostart = state.autostart !== false;
      useCast(state.characters, state.character);
    } catch (err) {
      tasks = [];
    }
    render();
  }

  if (preview) boot();
  else if (bridge()) boot();
  else window.addEventListener("pywebviewready", boot);
  scheduleBlink();
})();
