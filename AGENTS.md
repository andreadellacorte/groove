groove is a Claude Code plugin. Its source is this repo: `skills/`, `hooks/`, `lib/`, `instructions/` and `migrations/` at the root, with `.claude-plugin/plugin.json` (the version) and `.claude-plugin/marketplace.json`. `grooveherdr/` is a second plugin, and `groovehub/` is groovehub's relay (Node 22, deployed to Netlify by hand: `groovehub/SETUP.md`).

Run `tests/run.sh` before opening a PR; CI runs it on Ubuntu and macOS. For a change in `groovehub/`, also run `npm test` and `npm run typecheck` there. See CONTRIBUTING.md for releases and migrations.

In a repo that uses groove, `.groove/` is the user zone: config, memory, tasks and learned insights are safe to edit. Its structure changes only through migrations.
