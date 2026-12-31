# Glide for Mac

Give Glide a task in a floating panel. It reads the current window, chooses a control, and checks what changed. It can move between apps, ask for a missing detail, and pick up where it stopped. You can ask it to point at something or explain the last action without giving it control again.

**[Download Glide for Mac](https://github.com/mculp/glide/releases/download/v0.1.0-beta.2/Glide-0.1.0-beta.2-macOS-arm64.dmg)** · 0.1.0 beta 2 · Apple silicon · macOS 14.2 or later

[Release notes and checksum](https://github.com/mculp/glide/releases/tag/v0.1.0-beta.2) · [Glide vs. Skydive](#benchmarks) · [User guide](GUIDE.md) · [MIT license](LICENSE)

![Glide brackets three waiting exports and explains their status](docs/guidance.png)

*Offscreen preview with sample data.*

## Get started

The DMG includes Glide and its runtime. You need an API key with access to the [models in your profile](GUIDE.md#choose-a-route). You can install and run Glide entirely in Finder.

1. **Install.** Open the [DMG](https://github.com/mculp/glide/releases/download/v0.1.0-beta.2/Glide-0.1.0-beta.2-macOS-arm64.dmg), drag **Glide** to **Applications**, and eject the disk. If you’re upgrading from beta 1, finish your current task and choose **Quit Glide** in the old panel’s sliders menu.
2. **Open Glide** from Applications. This beta is ad hoc signed and has no Apple notarization. If macOS says it can’t verify the developer, first confirm you downloaded the official release and trust it. Then open **System Settings → Privacy & Security → Open Anyway** for Glide. See [Apple’s first-open instructions](https://support.apple.com/en-us/102445).
3. **Connect your models.** Paste an [OpenRouter key](https://openrouter.ai/keys), an [OpenAI key](https://platform.openai.com/api-keys), or both for **Quick** mode. **Check** is optional. Choose **Save & Continue** to store the keys in your Mac’s Keychain.
4. **Grant access to Glide.** Use **Allow** for Accessibility and Input Monitoring. Enable Screen Recording for window images, or turn off **Include target window images** to use text only. If macOS asks you to quit and reopen, do so. Choose **Open Glide** when ready.

Click the paper plane in the menu bar or press **Control–Option–G** to bring back the panel. Change keys or review permissions under **sliders → API Keys & Permissions**.

Glide operates real apps. Your request, app and window information, visible text, and optional window images can go to the model providers. Keep private content out of view, supervise changes, and press **Escape** to stop.

[First-launch screens and troubleshooting](GUIDE.md#setup-and-diagnostics) · [Build from source](packaging/README.md)

## Try it

Open a throwaway document, type a few sample lines, and ask Glide to highlight the line containing a word you chose. Confirm the result in the app. Use **Control–Option–G** to show the panel or pause a run. Moving your mouse alone leaves Glide running. Pause before you take over the keyboard.

![Glide answers a question about the previous two actions during a pause](docs/chat.png)

*The panel and sample exchange above were rendered offscreen.*

| While paused | What happens |
| --- | --- |
| **Status** or `/status` | Shows recent operations locally at no API cost. |
| **Ask** or **Option–Return** | Answers from the last observation and task history. No fresh screen read or desktop action. |
| **Steer** or **Command–Return** | Applies a correction and resumes work. |
| **Continue** | Keeps the same task. Check the displayed spending limit before extending it. |
| **New task** or **Command–N** | Clears the conversation and draft. |

The default limit is **$0.25 per task**. Glide checks known costs before a request. The final request can put you over the limit, and some charges are estimated or unknown. Your provider’s bill is authoritative.

## What to expect

- Glide uses a Swift panel, a Python controller, and a native macOS driver. The controller chooses actions from live observations. The fixtures under `tests/` are separate from the running agent.
- The mint pointer and callouts are visual overlays. macOS keyboard focus is shared. Experimental background mode can work with supported controls in other open windows. Some tasks still require the foreground.
- Models can misread an app, repeat an action, or report success too early. Stopping does not undo completed actions. Keep sensitive data, payments, and irreversible work out of beta trials.

See the [user guide](GUIDE.md) for control details, provider routes, privacy, troubleshooting, CLI usage, and [test commands](GUIDE.md#check-or-rebuild).

## Benchmarks

These measurements cover earlier development and beta 1 builds. Beta 2 packages the same agent in a standalone app. We haven’t rerun these benchmarks for the DMG.

### Glide vs. Skydive

**How soon after a square appears does the agent click it?** Skydive’s figures come from [OpenAI’s demo](https://openai.com/index/meet-skydive/) and its [final counters](https://orfloat.com/notes/openai-skydive/). We ran Glide with live models in headless Chromium on an M4 Pro. The runs used different test pages and input systems, so treat the Skydive numbers as reference points.

| One-minute target test | Hits per minute | Mean reaction | Cost per minute |
| --- | ---: | ---: | ---: |
| Skydive Fastest · demo | 322 | 178 ms | $18–20 in paid credits |
| Skydive Default · demo | 210 | 276 ms | $1.80–2.00 in paid credits |
| Glide Quick · Accessibility available | 170.7 | 349 ms | $0.0115 in API usage |
| Glide Quick · screenshots only | 75.7 | 786 ms | $0.0533 in API usage |

Across three trials per mode, Glide made **512 hits with zero misses** when Accessibility exposed the square as a named button. **94%** of those hits took under 500 ms. With screenshots alone, the model had to predict each location. It made **227 hits and three misses**, with **55%** of hits under 500 ms.

We raised the test runner’s call ceiling from 96 to 400 to allow a full minute. The beta panel still uses 96. Glide costs reflect model usage. Skydive costs use [example US credit packs](docs/benchmarks/README.md#what-costs-mean) and exclude plan allowances.

[Run the test](docs/benchmarks/README.md#reproduce-the-measurements) · [All six runs](docs/benchmarks/reaction-runs.csv) · [Individual click times](docs/benchmarks/reaction.csv)

### Chrome repair on the same Mac

We used the same debugging prompt on one M4 Pro Mac. A button on a local Chrome page did nothing. Each agent had to find the cause, fix just that site and run the check. We checked the browser result and Chrome’s saved permissions independently.

| Chrome test | Verified repair | First observed click to result | Script loaded to result | Estimated spend |
| --- | --- | ---: | ---: | ---: |
| Skydive | Yes | 4.60 s | 0.64 s | Unknown |
| Glide beta 1 · Quick | No · worker exited | — | — | Unknown |
| Experimental Blood build · Quick | No · asked for help | — | — | $0.000036 |

Skydive fixed the site in five observed clicks. We missed the manual Return, so 4.60 s excludes initial planning. The Glide and Blood workers failed to confirm access to the test window. Neither changed the site. These setup failures leave us without a valid speed comparison.

On a separate **real Mac form**, a pre-release Glide build filled two randomized fields, submitted once and reported the correct receipt in **3.81 s** for an estimated **$0.00255**. Its median gap was **376 ms between actions** and **1,105 ms between decisions**. One decision can produce several actions. Skydive did not run this form.

Across five earlier Mac attempts, Glide cost about **$0.094 per active minute**. Only two produced verified results. Task duration, retries and included usage affect what you pay. We have no measured cost ratio per successful task.

### Why the beta uses the Python controller

With live models and three **simulated apps**, Glide completed **8 of 8** fresh variations of a lookup-and-edit task. The experimental Blood build completed **5 of 8**. On the five both finished, median time was 3.97 s for Glide and 5.53 s for Blood. Estimated spend across all eight attempts was $0.03079 and $0.03478 respectively.

Glide spent about 90% of its elapsed time in model requests. The two implementations also differ in prompts, verification and networking, so we can’t attribute the gap to language choice.

[Rerun the Chrome task](docs/benchmarks/README.md#rerun-the-task) · [Method and costs](docs/benchmarks/README.md) · [Chrome events](docs/benchmarks/chrome.csv) · [Paired results](docs/benchmarks/paired.csv)

## License

Glide is distributed under the [MIT License](LICENSE). See [acknowledgments](THIRD_PARTY_NOTICES.md) for related projects.
