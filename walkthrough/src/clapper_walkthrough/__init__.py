"""clapper-walkthrough: walkthrough videos of a web app, made by an agent in your own browser.

:mod:`clapper_walkthrough_core` is the walkthrough engine, its own package shared with Clapper (the agent's
browser tools and their rules, readiness, the take, the script and its timing, the event channel). Around it, this edition's own parts: a local Chromium
(:mod:`.local_browser`), saved logins (:mod:`.vault`), the run (:mod:`.run`), the tool server Claude Code
drives (:mod:`.tools`), the Kokoro voice (:mod:`.voice`), the lite film (:mod:`.film`), the local web page
(:mod:`.web`) and the command line (:mod:`.cli`).
"""

__version__ = "0.1.0"
