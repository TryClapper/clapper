# Clapper Open Source

Make product videos on your own computer, with your own Claude:

- **Walkthroughs, tutorials and how-to videos** of any task in your web app: "how to invite a teammate",
  "how to set up billing", "how to export a report". Your app opens in a browser window on your computer, you
  log in yourself, and Claude finds the steps, records them and narrates them. You get a step-by-step video
  guide with a title, chapters, a pointer and click marks, zooms, captions and a voice in time with each click.
- **Articles** of the same steps, in Claude Code: a help article, how-to, changelog, release notes or training
  doc, written from the recording, with a screenshot for each step and the clicked element boxed and numbered.
- **Launch videos** from your product's website. Claude reads the site, writes a hook, problem, fix story,
  builds animated scenes in your site's own colours, fonts and logo, and renders an mp4 with music and sound
  effects.

Walkthroughs are for help-centre and docs pages, onboarding and training, feature demos, "what's new" how-tos
and answers to support questions. Launch videos are for your home page, a launch post or social.

Both start from one sentence, in Claude Code or in the Agent box of a local page:

```
make a walkthrough of inviting a teammate on app.mysite.com
make a launch video for mysite.com
```

**Open core.** The code here (the plugin, the local page, the video kit, the engines and the walkthrough app)
is open source. Walkthroughs and articles need nothing from us: everything they follow is in this repo,
including the article's writing rules and its five types (`skills/article/`). For launch videos, the
instructions Claude follows (the skill, the story writing, "Ask for a fix", the Pile, Tangle and Dilemma style
guides) are run by Clapper: the plugin and the page fetch them from tryclapper.co each time they need them, so
they're always the current ones. That's why **Clapper needs an internet connection to make a launch video**;
without one, the page and the plugin say so and stop. Only the name of the piece being fetched is sent (for
example "skill"): never your site, your key, your story or anything about you.

## Quick start

**In Claude Code (the plugin).** Add the plugin, then ask for a video or an article:

```
/plugin marketplace add TryClapper/clapper
/plugin install clapper@clapper
```

Then type `make a walkthrough of inviting a teammate on app.mysite.com`, `make a how-to video for exporting
a report`, or `make a launch video for mysite.com`. Claude checks your tools first and says what's missing.
For an article, type `write a help article on inviting a teammate on app.mysite.com`.

If you installed the earlier walkthrough plugin (`clapper-walkthrough@clapper-walkthrough`), remove it first
with `/plugin uninstall clapper-walkthrough@clapper-walkthrough`: both bring a `walkthrough-video` skill and a
`clapper-walkthrough` server, and two of each confuse Claude.

**On a local page (no Claude Code needed).** Clone the repo and start it:

```
git clone https://github.com/TryClapper/clapper.git
cd clapper
node app/start.mjs
```

The page opens at `http://127.0.0.1:4317`. Paste your Claude API key in Settings, then say what to make in the
Agent box. Videos lists everything you've made, walkthroughs and launch videos together, and Brand shows the colours,
fonts and logo read from each site.

Both need [Node 20 or newer](https://nodejs.org) and [ffmpeg](https://ffmpeg.org). The local page also needs
Python; the easy way is [uv](https://docs.astral.sh/uv/) (`brew install uv` on a Mac), which brings its own
Python, so the one on your computer doesn't matter. Without uv it needs Python 3.13 or newer. If anything is
missing, the start command (or Claude, in the plugin) says what and how to install it. The first start also
fetches the browser walkthroughs use (Playwright's Chromium). It runs on macOS and Linux; on Windows, use WSL.

## Walkthroughs, tutorials and how-to videos

1. **Open the app.** Give the app's address and the task. A Chromium window opens on your computer.
2. **Log in, yourself.** You type your password, one-time code or single sign-on in that window: nothing you
   type is read. If the app emails you a sign-in link, paste it in the chat.
3. **Find the steps.** Claude explores the app to do the task. Before anything that could send, delete or buy
   something, it asks: press it, or only point at it in the video.
4. **Record.** The steps are replayed in a fresh browser from your saved login, so the login is never in the
   video.
5. **Voice and film.** Claude writes the narration to each step's timing, then the video is made: title,
   chapters, a pointer and click marks, zooms, captions and the voice in time with each click. The voice is
   your computer's own; Kokoro (more natural, about 1 GB) or ElevenLabs on your own key are options.

In Claude Code, Claude asks once whether you have a spec, notes or a doc for the task: paste it or give the
file. It can help Claude find its way through the app (where a feature is, what to enter), and the narration
uses its words and reasons; the steps are still only what Claude did in the app.

### What one looks like

Inviting a teammate in [RubricHQ](https://rubrichq.io) (0:31), made with the hosted app: title card, the four
steps with zooms, click marks and captions, and the voice in time with each click. One made here looks the same;
its voice is your computer's own unless you pick another (step 5). Click to watch it with sound.

[![Watch the RubricHQ walkthrough: Settings, Teams, type the teammate's email, Send invite](media/walkthrough.gif)](https://tryclapper.co/examples/rubrichq-invite.mp4)

On the local page the chat shows each step as a card: the login hand-off, the questions (press it or only
point at it; show me or tell me) and the finished video. A walkthrough's model calls are billed to your Claude
key, and each walkthrough shows what it cost.

Your saved login (the browser's cookies for that app) stays in `~/.clapper-walkthrough/profiles`, encrypted
with a key only on this computer, and is deleted 2 hours after its last use. A walkthrough's folder holds your
app's pages as recorded: share the mp4, not the folder, and use a test account for public videos.

## Articles

In Claude Code, ask for an article of a task in your app, or of a walkthrough you've already made:

```
write a help article on inviting a teammate on app.mysite.com
write release notes from my last walkthrough
```

For a new task, the first steps are a walkthrough's (open the app, log in yourself, find the steps, record
them), with no voice. Claude then looks at a screenshot of each step and writes the article. You get a folder
with `article.md` and its screenshots, each clicked element boxed and numbered to match its step. The article
says only what the recording shows; where it needs something the recording doesn't (a plan, a role), it leaves
a line starting "Add:" for you to fill in. For a new task, Claude then asks once whether you want the video
of the same steps too. If you have a spec, notes or a doc for the task, paste it or give Claude the file (it
asks once): the article takes the why, the product's own terms and what to know first from it, while the steps
stay the recorded ones.

There are five types: help, how-to (the default), changelog, release notes and training. Say which one you
want. The writing rules and the types are in the plugin (`skills/article/instructions.md` and
`skills/article/types/`): nothing is fetched to write an article.

`article.md` is plain Markdown. Read it before you put it into a site that runs template or MDX expressions
(`{…}`): Clapper doesn't change those.

The hosted app adds the editor, other languages, share pages, PDF and diagrams.

## Launch videos

For a launch video, enter your site's address and pick the length. You see the storyboard before anything is
built and can change it, then watch it build. Ask for a fix afterwards and go back to any earlier version:
each render is kept as a numbered version. Cancel always works, and you can close the tab: the video keeps
building as long as Clapper is running in your terminal. In the plugin, the video renders into a new folder next
to where you're working; if it stops part way, ask Claude to continue it and it carries on from the last
finished step.

Launch videos are made with Claude Opus 5.5, the same model the hosted app uses. A launch video costs about
$4–5 for 30 seconds and about $8–10 for 60 seconds; Anthropic bills this to your Claude key.

### What they look like

The three styles in this edition, shown with made-up products. Your video uses your own site's colours, fonts,
logo and story.

**Pile:** the problems stack up, then the product clears them.

![Pile: cards of problems stack up, then the product's screens catch and fix them](media/pile.gif)

**Tangle:** everything the old way needs, tangled together.

![Tangle: a web of systems and people testing a voice agent by hand](media/tangle.gif)

**Dilemma:** a hard question, and everything a quick answer misses.

![Dilemma: a hard question with everything that bears on it](media/dilemma.gif)

These are short style samples we rendered, not full videos. A video you make is 30 to 60 seconds, with music and
sound effects.

### A full video from the hosted app

Acme, a made-up payments product (1:09). It has a voice-over and a style this edition doesn't. Click to watch.

[![Watch the Acme launch video](https://tryclapper.co/examples/acme-meet.jpg)](https://tryclapper.co/examples/acme-meet.mp4)

## Open source or hosted

The hosted app at [tryclapper.co](https://tryclapper.co) makes the same videos without any setup, and adds
more. This is what each one has:

| | Open source (free) | Hosted (pay as you go) |
|---|---|---|
| Styles | A limited set | More styles, plus the product walkthrough and Spotlight; you pick |
| Animated scenes in your site's own look, music and sound effects | Yes | Yes |
| Where it renders | On your computer, as an mp4 you can open in Remotion Studio | On our machines |
| Story editor, "Edit with AI" and versions | Yes, on your computer (on your own Claude) | Yes |
| Builder (change cuts, sound, text, colours, fonts and more by hand in the editor) | No | Yes |
| Feature videos (a video about one feature) | No (product videos only) | Yes |
| Voiceover on launch videos | No | Yes |
| Newspaper and article cards, clippings | No | Yes |
| Hook, problem, fix with the product walkthrough | No | Yes |
| Walkthrough videos of your web app (you log in, it records the steps and narrates them) | Yes, in a browser on your computer, with your computer's own voice (Kokoro or ElevenLabs on your own key if you like) | Yes, in our browser: nothing to install |
| Written articles from the steps (help, how-to, changelog, release notes, training) | Yes: a folder with the Markdown and its screenshots; give your spec, notes or a doc and it uses them | Yes, with the editor, other languages, share pages, PDF and diagrams |
| Teams, notify (Slack, webhooks), API and MCP | No | Yes |
| What you need | Node, ffmpeg and Python on your computer, and for a launch video an internet connection (Clapper sends its instructions) | A web browser |
| Who pays for the AI | You, on your own Claude key or Claude Code login | Included in your credits: no Claude account needed |

## Your key stays on your computer

The local page keeps your Claude API key in `app/.env` on your computer (that file is never committed). It
sends the key only to Anthropic's API, never shows it again in full after you save it, and never writes it
into a video folder or a log. The page listens on `127.0.0.1` only. Each start makes a new random pass that
only the browser it opens holds, so no other program on your computer can use the page to spend your key (to
open the page by hand, start it with `CLAPPER_TOKEN=<a secret of yours>` and open
`http://127.0.0.1:4317/?token=<that secret>`). Nothing about you is sent to us: there's no telemetry and no
account, and fetching a launch video's instructions sends only the piece's name.

Claude works inside each video's own folder. It runs only the kit's own scripts, Remotion and ffmpeg, never
installs anything, and treats the text on your site as data, not instructions.

## What's in here

- `skills/walkthrough-video/`: the plugin's walkthrough skill (its tool server is `walkthrough/scripts/serve.sh`,
  which sets itself up on first use).
- `skills/article/`: the plugin's article skill, with its writing rules (`instructions.md`) and its five types
  (`types/`). It uses the walkthrough's tool server.
- `skills/launch-video/` and `scripts/clapper_get.py`: the plugin's skill, which fetches Clapper's
  instructions and follows them, and the small script that fetches them, puts the kit's guides (KIT.md,
  DESIGN.md, STYLES.md) into each video's folder and works out where a stopped video left off.
- `kit/`: the video kit, a [Remotion](https://www.remotion.dev) project with the scenes, the Pile, Tangle and Dilemma
  styles, and scripts to capture a site, embed fonts and make the music.
- `app/`: the local page (the Agent box, Videos and Brand) and its small server, which runs both kinds.
- `engine/`: the shared Python behind launch videos (story checks, progress, versions).
- `walkthrough/`: the walkthrough app (the agent, the run, saved logins, the voice, the film and the tool
  server), and in `walkthrough/packages/clapper-walkthrough-core/` its engine (the browser tools and their
  rules, the login hand-off, the recorded take, the script timing).

## Licenses

Clapper Open Source's code is licensed under the [GNU Affero General Public License v3.0](LICENSE): you can
use it, change it and share it. The walkthrough engine (`walkthrough/packages/clapper-walkthrough-core/`) is
under the [MIT License](walkthrough/packages/clapper-walkthrough-core/LICENSE), so other tools can build on it. If you run a changed copy as a service for other people, you must publish your
changes under the same license. The instructions service (tryclapper.co) is run by Clapper and isn't part
of this repo.

**Remotion has its own license, and it isn't open source.** Remotion is free for individuals, for-profit
companies with up to 3 employees, and non-profits. Larger companies need a paid Remotion company license to
make videos with it, including with this kit. See [remotion.dev/license](https://www.remotion.dev/license). The fonts are under
the SIL Open Font License, and the music is made by the kit's own code.
