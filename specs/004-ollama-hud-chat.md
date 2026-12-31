# 004: Ollama Chat HUD (`hud_menu.py --show chat`)

- **Status:** Implemented
- **Date:** 2026-12-30

---

## 1. Goal & Context

Add a fast, keyboard-first Ollama chat view (`chat`) to [hud_menu.py](../arch/hypr/scripts/hud_menu.py) so you can press `Super + A` (or click the Chat button in SwayNC) to immediately type a quick question, stream an answer from local Ollama, copy replies, and ask follow-ups—while staying faithful to the repository's opaque monochrome HUD aesthetic and zero-bloat constraints.

### Repository & Architecture Invariants
- **No new runtime dependencies:** Use Python stdlib (`urllib.request`, `urllib.error`, `json`, `threading`) to talk to Ollama's local HTTP API (`$OLLAMA_HOST`, defaulting to `http://127.0.0.1:11434`).
- **Preserve GTK4 / Cairo invariants ([layer_common.py](../arch/hypr/scripts/layer_common.py)):** Keep lazy GTK initialization (`_ensure_gtk()`) in `hud_menu.py`; never import GTK at module top-level so CLI `--show chat` stays fast.
- **Monochrome HUD aesthetic (`AGENTS.md`):** `#000000` card (`#141414` / `#0d0d0d` message surfaces, `#262626` 1px borders, `#ffffff` primary text/buttons, `#8a8a8a` muted metadata), `JetBrainsMono Nerd Font`, zero blur, zero shadows.
- **HUD positioning (`003`):** Inherits `hud-menu`'s `exclusive_zone = 0` with `8px` top/right margins (`8px` from corner without Waybar, `8px` below Waybar when Waybar is open) and `_suppress_waybar_shift()`.
- **No hardcoded `/home/<user>` paths** in tracked files (`scripts/verify.sh`).
- **No overengineering (`AGENTS.md`):** Keep the UI minimal (no markdown AST parsers, no SQLite history databases, no WebView/HTML, no settings dialogs).

---

## 2. Non-Goals

- Persisting chat logs to disk across reboots or daemon restarts (in-memory session history inside the persistent `hud_menu.py` daemon is sufficient, with a `Clear` button).
- Managing Ollama model downloads (`ollama pull`) or modelfile editing from the HUD.
- Replacing `swaync`'s existing `Ollama` service toggle (`systemctl start/stop ollama.service`).

---

## 3. Design & Edge-Case Mitigations

### 3.1 Entry Points & Keybinds
- **CLI & IPC:** Add `"chat"` to `VALID_VIEWS` in [hud_menu.py](../arch/hypr/scripts/hud_menu.py) and register `"chat": self._open_chat` in `self.views`.
- **Hyprland keybind ([arch/hypr/hyprland.lua](../arch/hypr/hyprland.lua)):**
  - `SUPER + A` (`mainMod .. " + A"`) -> `$HOME/.config/hypr/scripts/hud_menu.py --show chat` (`Ask`).
- **SwayNC grid ([arch/swaync/config.json](../arch/swaync/config.json)):**
  - Expand `buttons-grid` from `3×3` (9 buttons) to a balanced `5×2` (`"buttons-per-row": 5`, 10 buttons across 2 rows—saving vertical space for notifications with zero orphan cells):
    - **Row 1:** `Wi-Fi` (`󰖩`), `Bluetooth` (``), `Display` (`󰍹`), `Mic Mute` (`󰍬`), `Awake` (`󰅶`)
    - **Row 2:** `Ollama` (`󰚩`, service toggle), `Ask Ollama` (`󰭹`, `hud_menu.py --show chat`), `Screenshot` (`󰄀`), `Screen Record` (`󰑊`), `Clipboard` (`󰅌`)
  - Opening `chat` from SwayNC automatically dismisses SwayNC via `_dismiss_swaync()`.

### 3.2 Card Layout & Controls (`hud_menu.py`)
- **Card sizing (`HUD_CSS`):** Add `.hud-card.chat { min-width: 420px; max-width: 460px; }` (wider than `.wide` `330px` so multi-line replies read cleanly without horizontal cramping) and message/bubble styles matching `hud-row` / `hud-pw-box`.
- **Header (`_build_header`):**
  - Title: `ASK OLLAMA`
  - Subtitle: active model name (or `Service off` / `No models`)
  - Right header buttons:
    1. **Model cycle pill** (compact button e.g. `󰚩` or `Switch` when `len(models) > 1`): cycles through installed models from `/api/tags` on click—avoiding `Gtk.DropDown` / `Gtk.Popover` positioning bugs under `gtk4-layer-shell` `OVERLAY`!
    2. **Clear button** (`󰃢`): clears `self.chat_messages` (and cancels any active stream).
    3. **Refresh button** (`󰑐`): re-queries `/api/tags`.
- **Transcript area (`Gtk.ScrolledWindow` `hud-scroll`, `max_height = 380`):**
  - When `self.chat_messages` is empty and service is ready: concise muted hint (`"Ask anything · Enter to send · Esc to close"`).
  - Render each turn cleanly:
    - **User prompt:** compact muted header/label (`YOU`) + prompt text (`set_wrap(True)`, `Pango.WrapMode.WORD_CHAR`).
    - **Assistant reply:** card container with subtle border (`#141414`, `1px solid #262626`), model/streaming label (`OLLAMA` or `Thinking...`), response `Gtk.Label` (`set_wrap(True)`, `Pango.WrapMode.WORD_CHAR`, `set_xalign(0.0)`), and a compact **Copy** button (`󰅌`, runs `wl-copy` with the raw response text and sets status `"Copied to clipboard"`).
    - **Auto-scroll:** During new messages/streaming, scroll the `ScrolledWindow` `vadjustment` to bottom on idle **only if** the user was already near the bottom (`val + page_size >= upper - 24`), so manually scrolling up to read an earlier turn isn't fought by incoming tokens.
- **Prompt input bar (bottom):**
  - `Gtk.Entry` (`hud-entry`, placeholder `"Ask Ollama..."`, `hexpand=True`) + action button (`Send` `hud-submit`, or `Stop` while `self.chat_streaming` is `True`).
  - Pressing `Enter` (`activate` signal on `Gtk.Entry`) submits the prompt (if non-empty and not already streaming).
  - On `_open_chat()`: call `GLib.idle_add(self.chat_entry.grab_focus)` so the user can type immediately without clicking.

### 3.3 Ollama Service & API Edge Cases
1. **`OLLAMA_HOST` normalization:**
   - Read `os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").strip()`.
   - If missing scheme (e.g. `127.0.0.1:11434` or `:11434`), normalize cleanly (`:11434` -> `http://127.0.0.1:11434`, `host:port` -> `http://host:port`), stripping trailing `/`.
2. **Service stopped when `chat` opens:**
   - `ollama.service` is disabled by default (`systemctl is-enabled ollama.service` -> `disabled`).
   - Do **not** auto-start `ollama.service` on HUD open (avoids unexpected polkit prompts or GPU VRAM allocation if pressed accidentally).
   - Instead, when `/api/tags` fails with connection refused/timeout, display a clean `"Ollama service is off"` message and an inline **"Start Ollama"** button (`systemctl start ollama.service` with `self.auth_active = True` while polkit runs, then wait briefly / poll `/api/tags` up to `3s` and auto-refresh into the ready prompt!).
3. **No models pulled (`models == []`):**
   - Show `"No models installed (run: ollama pull <model>)"`, keep input disabled or warn clearly if submitted.
4. **Streaming `/api/chat` (`stream: true`):**
   - Send bounded conversation context (e.g., last `12` messages from `self.chat_messages`) to `POST /api/chat` with `{"model": model, "messages": payload_msgs, "stream": true}` and reasonable timeout (e.g., `timeout=60`).
   - Parse NDJSON chunks line-by-line (`res.readline()`), appending `chunk.get("message", {}).get("content", "")` (and handling `chunk.get("error")` if Ollama returns an API error JSON).
   - Throttle GTK main-thread updates (e.g., push text updates at most every `~40ms` via `GLib.idle_add`, plus a final update on `done` / error / cancel) so fast token streams never saturate GTK layout.
5. **Cancellation & View-Switch / Hide Races (CRITICAL):**
   - Maintain `self.chat_generation` (monotonic integer) and `self.chat_cancel_event` (`threading.Event`) plus `self.chat_response_stream` reference.
   - Any `GLib.idle_add` callback from the streaming worker MUST check `req_gen == self.chat_generation` and `not cancel_event.is_set()` before mutating any widget.
   - If the user presses `Stop`, clicks `Clear`, hides the HUD (`Esc` / backdrop click), or switches to another HUD view (`Super+P` / Waybar click) while streaming:
     - Increment `self.chat_generation`, set `self.chat_cancel_event.set()`, and close the active HTTP response object so the blocking `readline()` unblocks immediately and Ollama aborts inference.
     - Preserve completed/partial assistant reply in `self.chat_messages` when hiding (`hide()`), unless `Clear` was clicked (and strip trailing empty assistant placeholder if aborted before first token).
6. **Hover-hide & `Esc` behavior while typing/streaming (CRITICAL):**
   - `_should_hold_open()` MUST return `True` whenever `self.active_view == "chat"` and (`self.chat_streaming` is `True` or `(self.chat_entry is not None and bool(self.chat_entry.get_text().strip()))`)—and even better, also while `self.chat_entry` has focus or pointer is inside, so brushing off the card while composing a question doesn't accidentally close the HUD! Explicit `Esc` or clicking outside on `self.backdrop` still closes immediately.
   - **`Esc` key behavior (`_on_key_pressed`):**
     - If `self.active_view == "chat"` and `self.chat_streaming`: first `Esc` cancels the active stream (keeping the HUD open); second `Esc` calls `self.hide()`.
7. **Clipboard copy failure fallback:**
   - If `wl-copy` is missing or fails, show the error cleanly in `_append_status(..., is_error=True)` without crashing.
8. **Input focus after clicking header/copy buttons:**
   - After clicking `Clear`, `Copy`, or `Switch Model`, call `GLib.idle_add(self.chat_entry.grab_focus)` so keyboard flow stays seamless.

---

## 4. Config & Script Changes

- `arch/hypr/scripts/hud_menu.py`: Add `"chat"` view (`VALID_VIEWS`, `HUD_CSS`, `ollama_base_url()`, `query_ollama_models()`, `stream_ollama_chat()`, `_open_chat()`, `_render_chat()`, `_send_chat_prompt()`, `_cancel_chat_stream()`, `_copy_chat_text()`, `_start_ollama_service()`, `_should_hold_open()` & `_on_key_pressed()` updates, and `hide()`/`show_menu()` stream cleanup).
- `arch/hypr/hyprland.lua`: Bind `SUPER + A` (`mainMod .. " + A"`) to `hud_menu.py --show chat`.
- `arch/swaync/config.json`: Switch `buttons-grid` to `buttons-per-row: 5` (5×2) adding `Ask Ollama` (`󰭹`, `$HOME/.config/hypr/scripts/hud_menu.py --show chat`).
- `SPEC.md`: Update Sections 4, 5, and 6 to document the `chat` HUD view, `Super+A`, and the 5×2 SwayNC control grid.

---

## 5. Verification

1. **Static & syntax checks:**
   - `./scripts/verify.sh`
   - `python3 arch/hypr/scripts/hud_menu.py --help`
2. **Automated unit & mock-server integration tests:**
   - Test `ollama_base_url()` normalization (`""`, `"127.0.0.1:11434"`, `":11434"`, `"http://localhost:11434/"`).
   - Spin up a local `http.server.ThreadingHTTPServer` mocking `/api/tags` and streaming NDJSON `/api/chat` (normal multi-chunk stream, mid-stream API error, connection refused, empty models list, and stream cancellation via `cancel_event`), verifying bounded history (`<= 12` context messages), cancellation safety (`chat_generation`), and clean error handling.
   - Verify `HUD_CSS` parses cleanly via `Gtk.CssProvider` in GTK4.
3. **Live desktop checks (if Hyprland + `ollama` are running):**
   - `./scripts/apply.sh --daemons`
   - Press `Super+A` -> verify HUD opens at `(8, 8)` (or `8px` below Waybar), `Gtk.Entry` is focused immediately, streaming works, `Esc` stops stream / closes HUD, and SwayNC's `5×2` grid opens `chat` cleanly.
