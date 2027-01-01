# Colours

The palette of the terminal UI. The values live only in `src/dashboard_colors.blood`; views name a tone and never write a colour code.

## Base

| Name | Value | Use |
|---|---|---|
| Text | `#d8dce2` | Everything without a tone, neutral headings (`.Text`) |
| Grey | `#c9d2df` | Secondary text: task names in chat headings, counts, explanations |
| Dark | `#6c7684` | Hints, the divider, name completion, offline and stopped agents |

The background is always the terminal's own, by the operator's decision: never set one. The colours were chosen on a dark background (`#111315`).

## Meaning

| Tone | Value | Use |
|---|---|---|
| Cyan | `#9de5e9` | Section titles, links, the Dispatcher, the ordinary input prompt |
| Green | `#a2e4ae` | The operator ("You"), active and finished agents, the chosen model, added lines of a diff |
| Yellow | `#f8d78d` | Needs the operator's answer, idle agents, warnings |
| Red | `#ff7f86` | Blocked or failed, removed lines of a diff |
| Magenta | `#dda9f4` | Reviews, and an update to a chosen task |
| Key | `#9bafff` | Ticket number, agent name in a chat heading |
| Code | `#f8d78d` | Code in a message or a review |
| Strong | Text in bold | Emphasis and smaller headings in a review |

## Tasks

`task_tone` gives each task one of six soft colours by its ID, so it looks the same everywhere. They carry no meaning.

| Sand | Sage | Lavender | Slate | Rose | Oat |
|---|---|---|---|---|---|
| `#e2cbb2` | `#b9d6c6` | `#d3c1e2` | `#bdcfe4` | `#e0c1cc` | `#dcdab0` |

## Rules

- Choose a tone by its meaning, not by its look. Add a new one only for a new meaning, here and in `src/dashboard_colors.blood`.
- Colour never carries a state alone: keep the word or the mark (`Blocked`, `●`, `×`) beside it.
- Focus and selection are the same colours in reverse.
- `NO_COLOR` or `TERM=dumb` turns off every colour.

The base, the meanings except Key, and Lavender, Slate, Rose and Oat were measured in the operator's reference screenshot. Key, Sand and Sage do not appear in it and kept their earlier values.
