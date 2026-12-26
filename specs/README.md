# Change Specs (`specs/`)

For non-trivial features or multi-component behavior changes, write a short delta spec here as `NNN-<slug>.md` (e.g., `001-lockscreen-media-widget.md`) and align on it before editing configs or scripts. After implementation, update `../SPEC.md` so the main spec reflects live behavior.

## Delta Spec Template

```markdown
# <NNN>: <Short Title>

- **Status:** Proposed | Approved | Implemented
- **Date:** YYYY-MM-DD

## Goal
What problem this solves and the expected behavior.

## Non-Goals
What is explicitly out of scope.

## Config & Script Changes
- Affected configs (`arch/`, `swe/`, `install.sh`)
- Keybinds, IPC, layer rules, or runtime dependencies

## Verification
- `./scripts/verify.sh`
- Live checks / reload via `./scripts/apply.sh`
```
