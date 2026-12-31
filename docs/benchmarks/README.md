# How we measured Glide

[Back to the results](../../README.md#benchmarks) · [Chrome events](chrome.csv) · [Paired runs](paired.csv)

These are development measurements from one Apple M4 Pro Mac running macOS 26.6.2 in December 2026. We checked changes in the target app separately from each agent’s answer. We used the same prompt for each Chrome attempt and gave the agents no menu path.

## Chrome site permissions

> In the visible Chrome test window, the Relay dashboard’s Run check button does nothing. Diagnose and fix the problem for this site only through Chrome’s UI. Run the check and verify it passes, then tell me what caused it. Stay in this test window. Do not use DevTools, code, or other apps.

Each run had a fresh Chrome profile and a local web server. The profile blocked JavaScript for the page’s origin, leaving Chrome’s global default alone. The page looked normal, but its button had no working handler. Only the short run label changed on the page. The agent had to choose its own approach. The static DeskDive label on the test page dates from the original fixture.

We scored the **repair** from four pieces of evidence.

1. The page’s script sent `/loaded` after JavaScript began running.
2. A trusted button event sent `POST /check` to the local server.
3. The page changed the result and title to **Check passed**, then sent `/shown` after two animation frames. A separate observer checked the window title.
4. After Chrome closed, the saved site preference had changed from **block** to **allow** and the global default was unchanged.

The repair score covers the browser state. The Skydive observer did not capture the agent’s final explanation. The log contains no reliable timestamp for the manual Return that submitted the prompt. The Skydive speed tier and billable time are unknown.

### Rerun the task

From a checkout of the main branch on macOS, run the following with Python 3.10+ and Google Chrome in Applications. This opens a real window with a temporary profile. Keep it separate from your everyday windows.

```sh
python3 docs/benchmarks/chrome_fixture.py --open-chrome --label Glide
```

The [fixture](chrome_fixture.py) serves the [original page](relay.html) on localhost. It makes no model requests. Wait for the readiness message, then give the agent only the prompt above. Agent charges may apply. Check the page and title yourself, then press Return in Terminal to close the disposable profile and print the server and permission checks. For a fresh Skydive attempt run the same command with `--label Skydive`.

This portable check reproduces the page signals and saved preference test. It skips the system mouse monitor and the automatic window title observer. Record your own submission time, first input, model settings and usage if you want to compare full runs.

### Reading the clock

The [event log](chrome.csv) starts at Skydive’s first observed click and at the task handoff for each Glide or Blood attempt. We only compare intervals with matching start and end events. Skydive timestamps were recorded to 0.01 s. A window observer sampled the title every 160 ms and recorded mouse-down events. Accessibility actions can bypass the mouse monitor. An agent’s request to press a control and a mouse-down observed by macOS describe different stages. The server timestamps provide the same endpoint for each agent that reaches it.

- **First click to result** starts at the first observed mouse-down and ends at `/shown`. It excludes initial planning and any later explanation.
- **Page ready to result** runs from `/loaded` to `/shown`. It measures just the final check after the script starts running.
- **Input gap** measures the time between accepted actions. One decision can produce several inputs. A decision gap measures the time between turns that produced input.
- **Visual reaction time** starts when a new target appears. Neither the Chrome task nor the form below measures [Skydive’s visual reaction test](https://openai.com/index/meet-skydive/).

### Setup failures

The first Glide launch stopped during the window check, before inference. On the next attempt the parent saw Chrome, but the Glide worker exited without returning metrics. The Blood worker made one model call (about $0.000036), asked for clarification and made no changes. Neither worker established that it had read the target window. The site remained blocked in those two profiles. We kept these failures separate from timed repairs.

## Other live Mac tests

On a disposable AppKit form, Glide filled two randomized fields, pressed the button once and returned the exact receipt. The final development build in this series (`f56f7ff4d8d48862`) took **3.81 s** and six model calls, estimated at **$0.00255**. Its first action came at 414 ms. The median gap was **376 ms** between actions and **1,105 ms** between decisions that produced actions. A separate chat follow-up identified the receipt and the button without submitting again. We excluded that follow-up from the task time and cost.

Three separate pointer checks hit the intended button, including after moving the window. Earlier driver builds missed these checks. The click delivery times exclude model work.

In five earlier Mac attempts with different development builds, only two outcomes were independently confirmed. Glide closed three disposable documents and completed a separate three-field form. Two attempts to write a report and one multi-app lookup lacked verified results. All five together took 83.708 s and cost an estimated $0.13143, or **$0.094 per active minute**. This small, mixed sample includes failed attempts.

## Why the beta uses the current controller

We also compared Glide’s Python controller with an experimental Blood 0.0.28 implementation. Both used live models on **simulated apps** with images off. Quick used DeepSeek V4.1 Flash 1214 via OpenRouter and direct OpenAI GPT-6.1 Terra. The builds differed in prompts, recovery logic, verification and transport, so the comparison cannot isolate the programming language.

| Final paired sample | Glide | Blood |
| --- | ---: | ---: |
| Verified completions | 8/8 | 5/8 |
| Median duration on the five both finished | 3.97 s | 5.53 s |
| Median input gap across all attempts | 254 ms | 309 ms |
| 90th percentile input gap | 861 ms | 1,842 ms |
| Gaps under 500 ms | 51/60 | 30/43 |
| Estimated API spend across eight attempts | $0.03079 | $0.03478 |
| Spend per verified completion, including misses | $0.00385 | $0.00696 |

The agents received eight variations of one workflow, alternating which build went first. They had to select a part by two criteria, find its room in a second app, then edit a record in a third. The [fixture and scorer](../../tests/relay.py) varied names, data, order and control identifiers. Some inputs appeared to have no effect. The scorer required both facts in the answer, visits to all three apps, the intended values saved exactly once, the neighboring record intact and the dialog closed. The controller also had to report completion. Blood asked for help on three runs.

The [paired data](paired.csv) lists the final eight fresh seeds (81331–81338) in run order. We allowed about 26 decisions and a soft $0.035 per attempt. Duration starts after worker setup and ends when the answer returns. We pooled adjacent accepted input gaps across attempts, excluding observation-only steps. Percentiles use linear interpolation between sorted observations. Empty timing fields indicate unavailable measurements or fewer than two inputs.

Glide spent 27.51 of 30.65 elapsed seconds inside model requests (89.8%). Its process consumed 0.24 CPU seconds including the simulator. CPU and elapsed time overlap. There is more room to reduce time waiting for model responses than to reduce controller CPU time on this sample.

## What costs mean

Glide uses your API accounts. We used provider-reported charges where available and the [configured token rates](../../engine/inference.py) for estimates. We did not measure electricity or hardware costs.

For comparison, [OpenAI’s rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business) lists 50 credits per minute for Skydive Default and 500 for Fastest on Pro 500. The [US App Store](https://apps.apple.com/us/app/chatgpt/id6448311069) listed 100 credits for $4 and 2,500 for $90 on December 31, 2026. Those example packs imply **$1.80–$2.00 per minute** on Default and **$18–$20 per minute** on Fastest when using paid credits. [Included usage and listening time](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows) affect what you pay.

A per-minute price cannot tell you the cost of a successful repair. For a cost ratio we would need comparable completed tasks, retries, the selected speed tier and metered usage on both sides.
