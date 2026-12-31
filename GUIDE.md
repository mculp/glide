# Glide user guide

[Quick start](README.md#get-started) · [Controls](#use-the-panel) · [Profiles](#choose-a-route) · [Privacy](#privacy-and-control) · [Tests](#check-or-rebuild)

Glide is an experimental Mac agent. Describe the outcome you want in a floating panel. It reads current window controls, asks for a window image when needed, and decides what to do next. It can switch apps. It has no library of recorded tasks or app-specific recipes.

## Use the panel

Open **Glide** from Applications. If you’re coming from beta 1, finish any work and choose **Quit Glide** in the old panel’s sliders menu first. Quitting clears the current conversation and draft. To bring the panel back, reopen the app, click its menu bar paper plane, or press **Control–Option–G**. Glide is a menu bar app and runs without a Dock icon.

| What you want | What to do |
|---|---|
| Start a task | Type or paste, then press **Return**. **Shift–Return** adds a line. |
| Ask about an active task | Click the speech bubble to pause and see recent activity. **Control–Option–G** or the pause button also pauses. |
| Ask why it stopped | While paused, type a question and press **Return**. **Option–Return** or **Ask** explicitly asks a read-only question whenever a result is available. |
| See the last operations for free | Click **Status** with the box empty. You can also type `/status`. |
| Give a correction | Type it and click **Steer** or press **Command–Return**. This resumes control. |
| Answer Glide’s clarification | In **Reply to Glide…**, type the answer and press **Return**. Use **Command–Return** for an answer ending in a question mark. |
| Continue after a pause | Leave the box blank and press **Return** or click **Continue**. Typing `continue` or `resume` has the same effect. Check the new limit if the budget ran out. |
| Continue after a checked result | Select **Follow up** to issue another instruction in context. A question ending in **?** or **？** opens a read-only discussion about the result. You can also click **Ask**. **Command–N** always starts fresh when idle. |
| Start over | Click **New task** or press **Command–N** with the input focused. This clears the conversation and draft. |
| Recover the original wording | In Preferences, the sliders button, choose **Copy original request** or **Use original request as new draft**. Reusing makes a fresh, unsent draft. |
| Stop | Press **Escape** during a run or click the coral stop button. Completed changes remain in their apps. |
| Inspect cost | Click the bar chart to copy the task totals and up to 32 recent turns of statistics. The adjacent copy button copies the answer. |
| Quit | Select **Quit Glide** in Preferences. |

**When you pause**, Glide stops issuing new inputs and keeps the task in memory. An operation already sent to another app may still finish. You can ask “Which operation got stuck?” or “Show me the control you tried.” The panel tells you when a completion check starts. If you pause during a check, it can tell you which check was in progress. The free status summary includes the most recent unresolved check when available. Chat uses recent actions, observed effects, the last text view and previous answers. Chat has no desktop action tools. It can refer to the last known window and mark one or several items there. When a pause interrupts an edit, Glide carries the unconfirmed attempt into the next turn and withholds old screen coordinates. It cannot inspect a new screen while paused. Use **Steer** to request another inspection or act on a suggestion.

Glide remembers one conversation until you quit, change provider keys, or start a new task. It keeps the original request, clarifications, recent questions, input history, selected facts, the last result and a window reference. Before resuming, it reacquires the window and fresh controls. If the window no longer matches, Glide starts from the app list. An answer never restores an old control handle. The CLI runs one independent request at a time.

## Pointer, markers and keyboard focus

In normal mode, Glide uses the foreground app for its keyboard and pointer actions. Pause before clicking or typing elsewhere. Moving your pointer alone does not stop the run. The small mint pointer is a separate visual indicator. It shows the destination of a targeted action. The indicator and speech bubbles are click-through windows that cannot become key. Glide can ask Accessibility to press an element or address a mouse event to that app and window. If the first approach appears ineffective, it can use the element’s current bounds for a direct click. The Mac still has one active keyboard destination. A change of focus by itself does not prove that a control activated. Where the app reports it, the activity view distinguishes a change of focus from a change in the control’s value, selection or expanded state.

Glide sends a window number and both screen and window coordinates. Its direct mouse path depends on two undocumented macOS functions, `CGEventSetWindowLocation` and `CGEventGetWindowLocation`. It checks that both exist and compares the positions before dispatch. A macOS update could break this path. If it cannot validate a click, Glide can still try named Accessibility actions. It does not fall back to moving the system pointer. See the [winctl notes](https://github.com/NSExceptional/winctl) for background on the window position.

When several buttons have the same name, Glide can describe each one by the text aligned beside it. The hints use only controls already in the current observation. They can be absent when the list is crowded or two descriptions are equally close. Placement alone cannot prove what a control does.

Ask Glide to point something out, such as “Mark the rows that are overdue and tell me how many there are.” It can bracket one control or several groups, or ring a point on a window image. A callout expires after about 11 seconds. Changing windows, clicking, scrolling or typing in another app can dismiss it earlier. The marker listens only for the occurrence of input while visible and never logs key contents. A stale marker can be wrong after the contents change in place. Use the sliders menu to **Show marker again** or turn off **Show Glide cursor and callouts**.

[Marker preview](docs/guidance.png) · [Debug chat preview](docs/chat.png). Both are offscreen renders of the application using invented data.

**Work in background · Experimental** is an opt-in setting in the sliders menu. Name an app already open on the current Space and its window title if it has several. When the app has one eligible window Glide can inspect it directly. With multiple windows the model receives titles and chooses which one to inspect. Use a second app for your own typing. Glide can read controls, select a specific field privately, edit supported fields and press supported controls. It checks the window owner, window number and field before delivery, and checks text after writing. The background driver never launches an app, posts keyboard or coordinate events, or uses the clipboard. It refuses input into your currently active app. The pointer and markers hide when a different window covers the target. If the action requires a shortcut, Glide can explain what needs the foreground. Some apps can activate themselves or ignore accessibility actions. Menus, dialogs, custom canvases and shortcuts can require foreground mode. If needed, turn off background mode yourself before continuing. These limits belong to background operation only.


## Choose a route

| Profile | Ordinary decisions | Clarifications and outcome checks |
|---|---|---|
| Quick | DeepSeek V4.1 Flash 1214 through OpenRouter, sorted for latency | Direct OpenAI GPT-6.1 Terra |
| Economy | Same model routed to Together Spot | Direct OpenAI GPT-6.1 Terra |
| Direct | Direct OpenAI GPT-6.1 Terra | Direct OpenAI GPT-6.1 Terra |
| OpenRouter only | DeepSeek through OpenRouter | Tencent Hy4.1 Flash through OpenRouter |

Quick is the default when both keys are available. Quick, Economy and the OpenRouter-only profile include a separate model check before text entry. The first decision after an answer uses the recovery model, then routine interaction returns to the chosen route. A resumed task stays on its profile. You can change the cost limit for the whole task in Preferences. The app remembers keys and the window-image choice across launches. Other settings last until quit.

Glide tracks observations separately from recent typing attempts. After repeated navigation without visible progress, a separate model decision can propose alternatives. Glide checks them against the failed controls and nearby click positions, chooses at most one and observes the result. A control can still be used repeatedly when the view changes. On all profiles, repeated text in the same place and successive long submissions can trigger a second look at the method, even if the screen changed. The model can retry an explicitly rejected entry, perform a deliberate repeat, inspect the outcome or choose a different route. The checks are fallible. A click, typed text or success label alone cannot establish that the entire task was completed.

Glide uses your API accounts. The default **$0.25 per task** includes replies and model-assisted questions. Status is local and free. At the limit, a question returns local activity without calling a model. Glide checks known spend before each call, so the last call can take it over budget. The default request ceiling is 96 model calls per submitted turn. Glide pauses at either limit. At the call ceiling, Continue grants another turn within the existing dollar limit. At the dollar limit, the panel shows a proposed new total. Continuing or steering accepts that limit. Asking a read-only question leaves it unchanged. Change the increment in Preferences. Starting a new task restores the default budget. OpenRouter costs come from API usage when provided. Direct costs use configured token prices and are estimates. **+ ?** means at least one call could not be priced. Canceled calls may still be billed.

The result shows cumulative actions, elapsed run time and estimated cost across replies. Time spent waiting for an answer between turns is excluded. In the copied metrics, fields starting with `task_` are cumulative. Top-level gap metrics and per-route statistics are for the most recent turn. The `recent_turns` list includes counts by operation and model purpose, repeat warnings, unchanged input batches and method changes. Each turn’s `recent_inputs` records up to 24 operations in order. It reports the delivery method when known, any broad failure category, and which evidence changed. Matching `path` numbers mean the same estimated navigation action in that turn. `attempt` counts these matches, including successes. A match does not prove a specific control was unchanged. The task totals include chat spend and call counts. Timing excludes read-only chat. It omits the request, answers, screen contents, app names and command arguments. An accepted action means the input was dispatched. A decision can contain multiple inputs. Check the app itself before relying on a claim that work was saved.

For direct Terra calls, Glide requests explicit caching without adding cache breakpoints to changing screen data. It estimates charges from the reported ordinary input, cache reads, short and long cache writes, and output. Provider invoices are authoritative. See the [Terra model rates](https://developers.openai.com/api/docs/models/gpt-6.1-terra) and [caching guide](https://developers.openai.com/api/docs/guides/prompt-caching).

## Privacy and control

- The panel runs locally. Your request and relevant observations go to the chosen model providers. That can include running app names, visible labels and text, menus, process samples, selected window images, and data from previous steps. OpenRouter requests specify `data_collection: deny` and direct OpenAI requests specify `store: false`. Provider policies still apply.
- **Allow window images** controls images only. Text observations still go to models when it is off. The screen stream is local. The model receives selected window snapshots on demand.
- No task transcript is deliberately logged by the default panel. A draft file, shell history, copied text, and changes in other apps have independent lifetimes. Quitting is not secure erasure. Avoid credentials, confidential screens, payments and irreversible changes.
- Focus and protected-field checks reduce accidental input. They cannot guarantee safety. A model may misread a control or click the wrong one. The app can interact with other apps and is not sandboxed. Supervise consequential work.

## Setup and diagnostics

For everyday use, [install the DMG](README.md#get-started). Glide runs on Apple silicon with macOS 14.2 or later. This beta was tested on macOS 26.6.2. If macOS can’t verify the developer, see [Apple’s guide](https://support.apple.com/en-us/102445). Only open a build you trust.

### Connect providers

![Glide’s first setup page with blank OpenRouter and OpenAI key fields](docs/setup-keys.png)

*Offscreen preview of the native setup window.*

Choose **Get a key** to visit the provider in your browser. Paste an API key with **Command–V** in the secure field. One provider is enough. OpenRouter alone selects **OpenRouter only**, OpenAI alone selects **Direct**, and both select **Quick**.

**Check** sends only an authentication request to the selected provider. It uses the [OpenRouter key endpoint](https://openrouter.ai/docs/api/reference/limits) or the [OpenAI models endpoint](https://platform.openai.com/docs/api-reference/models/list). A successful check doesn’t confirm credit or access to every model. A restricted key might be unable to perform this check. Choose **Save & Continue** to store your keys in one login Keychain item called **Glide API keys**.

To change keys later, open the sliders menu while idle and choose **API Keys & Permissions**. A blank field with **Saved in Keychain** keeps the existing key. Paste a replacement or choose **Remove**, then save. Removing every key deletes Glide’s Keychain item. Changes to saved keys end the active conversation and keep the unsent draft. To uninstall completely, remove keys here before quitting and moving Glide to the Trash. Revoke any unused permissions in System Settings.

### Grant permissions

![Glide’s permissions page with Allow buttons and an optional window images checkbox](docs/setup-access.png)

*Offscreen preview with simulated permission states.*

Grant access to **Glide** in **System Settings → Privacy & Security**. Permissions granted to the older Terminal launcher don’t transfer. Glide checks the current permissions again when you submit a task.

- **Accessibility** lets Glide inspect controls, click, and type.
- **Input Monitoring** lets Glide check the Escape key during a task.
- **Screen & System Audio Recording** lets it capture target window images. Glide captures no audio. Turn off **Include target window images** to skip this permission. Text and control labels can still go to the providers.

Use **Allow** for a missing permission. After a request, **Settings…** opens the relevant pane. If Glide isn’t listed, add it from Applications with **+** where available. If a setting already reads **Allowed**, you can move on. macOS may require a quit and reopen after changes. Keys are saved before the permissions step. A new ad hoc build may require you to grant access again.

### Optional command-line launcher

The following steps are for developers using a source checkout. They are independent of the app and its Keychain item. Use arm64 Python 3.10+ and Apple’s Command Line Tools. The launcher looks for `/opt/homebrew/bin/python3` first, then the shell path. Grant Terminal Accessibility and Input Monitoring, plus Screen Recording for images, and reopen Terminal.

The CLI reads `OPENROUTER_API_KEY` and `OPENAI_API_KEY` from its environment. For direct OpenAI it also supports `OPENAI_API_KEY_FILE`, a regular file you own with no group or other permissions. Run either or both key prompts in zsh. The keys stay in this shell session. The check reports presence and permission status without printing keys or running inference.

```zsh
./build
read -rs 'OPENROUTER_API_KEY?OpenRouter key › ' && export OPENROUTER_API_KEY
echo
read -rs 'OPENAI_API_KEY?OpenAI key › ' && export OPENAI_API_KEY
echo
./glide --check
./Glide.command
```

Optional CLI commands, from the Glide directory, run independently. The first opens a local UTF-8 draft without submitting. The second uses the foreground immediately. The third selects background controls.

```sh
./Glide.command --draft-file /absolute/path/to/request.txt
./glide --profile quick --no-images --budget 0.10 'Your request'
./glide --background --no-images --budget 0.10 'Your request naming an open app'
```

Start the panel with `--hidden` for menu-bar access. With `--report-once`, it emits startup, start and first-turn summary data to standard output. The summary excludes the request, screen text and answer. A panel already running is brought back instead of loading another draft.

### Troubleshooting

| Symptom | Check |
| --- | --- |
| The panel opens but cannot act | Open **API Keys & Permissions**, review the permissions for Glide, and restart the app. For the CLI, run `./glide --check` in its Terminal and check `ax`, `post`, `listen` and `screen`. |
| A profile is disabled | Open **API Keys & Permissions** and add the missing provider. Quick and Economy require both keys. |
| Calls fail even with a key | Check billing, model access, and provider availability. Economy pins one endpoint. Try a new task on another available profile. |
| The worker exits immediately | Reopen **API Keys & Permissions** and continue to reconnect. If it happens again, quit and copy the complete app from the official DMG. For the CLI, check arm64 Python 3.10+ and rerun `./build`. |
| A window refuses a click | Pause, review **Status**, and ask which target Glide tried. A custom visual control can lack a usable Accessibility action. Check whether images are allowed or whether the task requires the foreground. |
| A new download still shows old behavior | The first running panel owns the hotkey. Quit it in Preferences, then launch the new copy. This discards the old conversation. |

## Check or rebuild

From a source checkout, run `./build` first. The offline suite loads `engine/glide.dylib` for the process sensor check. See [Build the app and verify a DMG](packaging/README.md) for the standalone packaging tests.

- `python3 -B -m unittest discover -s tests` runs offline checks. It does not drive the desktop.
- `tests/test-panel` compiles an offscreen panel in a temporary directory. It uses a separate worker and simulated model replies to check the full conversation, including both kinds of limit, read-only chat, steering, click-through markers and edge placement. It needs the Xcode command line tools. It makes no API calls.
- `tests/test-events` checks 12 mouse event round trips and coordinate conversions. Add `--transport` to check another 12 points with a separate sender and a hidden receiving window before and after moving it. Neither test posts an event.
- `python3 -B tests/desktop_trial.py --build-only` compiles and signs two temporary AppKit apps and a marker without opening any windows. It needs the Xcode command line tools. No model calls are made.
- **Takes focus.** Only run `python3 -B tests/desktop_trial.py --foreground` when you can leave the keyboard and mouse idle. After compiling, this clicks a disposable button three times, including after moving its window. A second app delivers generated dots to its own text field while Glide edits the first app in the background. The final summary checks the receiving apps’ counters, pointer movement, focus, readback and cleanup. Press Escape to stop the live part. The test uses no model by default.
- To include a paid task, add `--model` to `--foreground`. Quick gets two random values and a request to obtain a receipt. A chat follow-up must identify the button and receipt without pressing it again. The model sees only generated test data.
- `./build` rebuilds the native helper and panel using the Xcode command line tools. Relaunch after a rebuild. The build identifier includes the binaries, launchers and Python runtime source.
- `python3 -B tests/ambiguity.py --n 4` uses paid model calls in an isolated synthetic interface. The test reverses the options after Glide asks its question and checks for exactly one correct change.
- Add `--pause` to the ambiguity test to force a budget or call limit after the first change. The test checks that the resumed agent finishes without doing the edit twice.
- `python3 -B tests/continuity.py --n 3 --calls 5` uses paid models and three simulated apps with a call limit every five requests. It checks the saved record, the unchanged neighboring record and the reported result.
- `python3 -B tests/methods.py --n 2` uses paid models to review eight proposed inputs in generated views. It checks both mistaken repeats and justified retries. It does not perform the operations.
- `python3 -B tests/guidance.py --n 2` uses paid models to test ten generated decisions about labels, disjoint targets, failed actions and alternatives. Append `--kinds followup` to test read-only group marking after a task. Neither test controls the real desktop.
- `python3 -B tests/adjacent.py --start 42416 --n 4` uses paid calls on 24 generated tasks and follow-up questions. The target is one of six buttons with identical names. The test changes the order in which labels and controls appear to the model without connecting to the desktop.
- `python3 -B tests/window_selection.py --n 1` uses paid models to find a generated code in one window and then among three windows. It cannot interact with your desktop. Use `--n 7 --start 2470` to repeat the 14 window-selection cases.
