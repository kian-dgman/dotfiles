# Repository Rules

## Laptop Look & Feel

Follow the existing monochrome HUD aesthetic established in `arch/swaync/` and `arch/hypr/scripts/workspace_notify.py` when customizing UI, themes, or desktop behavior:

- **Palette:** Monochrome-first (`#0a0a0a` base, `#141414` cards, `#222222` hover, `#202020`/`#2e2e2e` 1px borders, `#ffffff` primary text/active fill with `#0a0a0a` inverted ink, `#8a8a8a`/`#484f58` muted text). Allow sparse, functional accents only when semantics require them (e.g., urgent/critical/error states).
- **Typography:** `JetBrainsMono Nerd Font`, monospace.
- **Speed over flash:**
  - Prefer opaque surfaces (`#0a0a0a` / `#141414`, or `rgba(10, 10, 10, 0.92)` for overlays) with zero blur, zero `box-shadow`, and zero `text-shadow`.
  - Keep transitions instant (`transition-time: 0`, `transition: none`, `no_anim = true` on instant OSDs) and animations minimal and purposeful.
  - Prefer persistent daemons/sockets/IPC over per-event process spawning.
- **No overengineering:** Keep configs, scripts, and layouts minimal and functional. Do not add flashy, decorative, or redundant widgets, visual effects, or abstraction layers.

## Code & Comment Style

- **No verbose AI comments:** Keep code and comments pure, terse, and straight to the point.
- Do not narrate what code does, add filler docstrings, or write decorative section banners.
- Add comments only for non-obvious constraints, invariants, or ordering requirements (e.g., why `RTLD_GLOBAL` must be loaded before GTK initializes).
