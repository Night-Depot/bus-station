# Changelog

What changes for users in each version. While the version starts with `0.`, a new middle number can change commands or the agent protocol, and a new last number only fixes things.

## 0.9.4

The first public version.

- Dispatcher mode: one chat that passes your tasks to managed Claude Code and Codex agents, with questions, spec reviews and permission requests as cards in the terminal.
- Manual mode: a shared message bus, private channels and file reservations for the agent sessions that you run yourself.
- An Orchestrator whose task turns out to be large can ask to become its Manager. You decide on a card.
- Separate limits for active and archived agents in Settings, and a model for each role.
- Ready programs for macOS 15 or newer on Apple silicon and for Linux on x86_64 with glibc 2.36 or newer, such as Ubuntu 24.04 and Debian 12.
