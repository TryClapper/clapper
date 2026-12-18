# clapper-walkthrough-core

The walkthrough engine, one component shared by the open [clapper-walkthrough](../../README.md) and by
[Clapper](https://tryclapper.co): it finds the steps of a task in a logged-in web app and records them, and it
times a narration to the recording. MIT licence. Python 3.12+, the standard library and Playwright (the
`agent-sdk` extra adds the optional Claude Agent SDK runner).

## What is in it

| Module | What it does |
|---|---|
| `explore` | the agent's browser tools and their rules (a risky press waits for the person, password and code fields can't be typed into, the app's own site only, page text is data) |
| `steps`, `page`, `ready`, `guard` | the found steps, the page's laptop view, "the whole page is ready", timeouts and a crashed browser |
| `login`, `way_in`, `psl` | the login hand-off (the person logs in themselves), finding the login screen, same-site checks |
| `take` | the recorded take: the steps replayed at a steady pace, stamped, trimmed |
| `script`, `fit`, `film_time` | the narration written to the take's timing, voice lines fitted to their steps, the film's plan |
| `grounding`, `guide` | the "never invented" checker for anything the AI writes, and the person's attached documents |
| `events` | one channel for everything the person is told and asked (the first answer counts) |
| `ports`, `config`, `prompts` | the plug points a host fills (browser, agent, model, voice, storage, film, cost), plain settings, the default prompts |
| `sdk_runner` | an optional agent runner on the Claude Agent SDK |

A host adds its own steps through the ports: its own recording of the take (`ports.TakeRecorder`), its own
look at each settled step (`ports.StepLook`), its own pauses in the film (`script.Pause`), its own prompts
(`prompts.Prompts(own=...)`).

## Open and paid

The core holds only the engine both editions run: the modules above, and nothing else. Everything Clapper
adds on top stays in Clapper, outside this package and this repository, and plugs in through the ports
above. The repository's leak check fails on any of Clapper's paid features (their code, their screens or
their names), so none can land here by accident.

## Changing the core

The core is changed here, in one pull request, and released with a new version (`version` in
`pyproject.toml` and `__version__`) and a tag `core-vX.Y.Z`. The open app takes it from this folder; Clapper
pins the tag. Never edit a copy of it elsewhere.
