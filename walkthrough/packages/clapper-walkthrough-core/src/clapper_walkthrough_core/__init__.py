"""The walkthrough core: the engine every walkthrough run needs, whoever hosts it (Clapper Open Source, or
Clapper).

It finds the steps of a task in a logged-in web app with browser tools (:mod:`.explore`, rules enforced in
code), waits for every page to be ready (:mod:`.ready`), records the take as a reference video (:mod:`.take`;
a host may record it its own way too, :class:`.ports.TakeRecorder`), writes and times the narration to the
take (:mod:`.script`) and talks to the person through one event channel (:mod:`.events`). Everything outside
it comes in through the ports of :mod:`.ports` (one :class:`.ports.Runtime`): the browser, the agent runner
and model, the prompts, the voice, storage, the film renderer and the cost meter. Settings are plain values
(:mod:`.config`); the core reads no environment.

The core imports nothing from its hosts (each host has a test that checks it)."""

__version__ = "0.1.2"
