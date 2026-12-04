# Duet repository instructions

Before making changes, read [CLAUDE.md](CLAUDE.md) for the architecture and hard constraints.
It takes precedence if repository instructions conflict.

After each change, use the [duet-maintenance skill](.agents/skills/duet-maintenance/SKILL.md)
to update the affected documentation and run the applicable checks. After editing a skill
or its supporting files, run `make skill-security-check` before continuing.
