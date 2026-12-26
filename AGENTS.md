# Repository Rules & AI Workflow

Read `SPEC.md` before changing desktop architecture, layer ordering, IPC/sockets, or cross-component behavior.

## Spec-First Workflow

1. **Propose before coding:** For any non-trivial feature or multi-component change, write a short delta spec in `specs/NNN-<slug>.md` using `specs/README.md` and get sign-off before editing configs or scripts.
2. **Implement cleanly:** Keep changes minimal, modular, and scoped to the request.
3. **Update `SPEC.md`:** Keep `SPEC.md` aligned with the current implemented behavior — do not leave stale sections.
4. **Verify & apply:**
   - `./scripts/verify.sh` must pass before finishing (also enforced by `.githooks/pre-commit` and `.githooks/pre-push` when `git config core.hooksPath .githooks` is enabled).
   - `./scripts/apply.sh` reloads live SwayNC config/CSS (pass `--daemons` to restart background Python daemons).

## Laptop Look & Feel

Follow the existing monochrome HUD aesthetic established in `arch/swaync/` and `arch/hypr/scripts/workspace_notify.py` when customizing UI, themes, or desktop behavior:

- **Palette:** Monochrome-first (`#0a0a0a` base, `#141414` cards, `#222222` hover, `#202020`/`#2e2e2e` 1px borders, `#ffffff` primary text/active fill with `#0a0a0a` inverted ink, `#8a8a8a`/`#484f58` muted text). Allow sparse, functional accents only when semantics require them (e.g., urgent/critical/error states).
- **Typography:** `JetBrainsMono Nerd Font`, monospace.
- **Speed over flash:**
  - Prefer opaque surfaces (`#0a0a0a` / `#141414`, or `rgba(10, 10, 10, 0.92)` for overlays) with zero blur, zero `box-shadow`, and zero `text-shadow`.
  - Keep transitions instant (`transition-time: 0`, `transition: none`, `no_anim = true` on instant OSDs) and animations minimal and purposeful.
  - Prefer persistent daemons/sockets/IPC over per-event process spawning.
- **No overengineering:** Keep configs, scripts, and layouts minimal and functional. Do not add flashy, decorative, or redundant widgets, visual effects, or abstraction layers.

## Non-Negotiable Invariants

- **Symlink & path hygiene:** Deploy configs via `./install.sh`; never hardcode `/home/<user>` in tracked files.
- **Generated/local state isolation:** Never commit machine-local generated files (`arch/hypr/monitors.lua`, `arch/hypr/monitors.conf`, `arch/swaync/profile-active.css`).
- **Layer & autohide coordination:** Keep Waybar (`exclusive: true`), `hud-menu`/`hud-backdrop` (`OVERLAY`, auto-dismissing SwayNC on open), Rofi (left edge), and `swaync-control-center` (`top`, `slide right`, right edge) cleanly coordinated.
- **Code & commit hygiene:** Conventional commits (`feat:`, `fix:`, `docs:`, `chore:`, `refactor:`, `test:`), no `Co-authored-by` trailers, and no verbose AI narration comments or decorative section banners. Add comments only for non-obvious constraints, invariants, or ordering requirements (e.g., why `RTLD_GLOBAL` must be loaded before GTK initializes).
