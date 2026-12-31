# Glide 0.1.0 beta 2 for Mac

**[Download Glide for Apple silicon](https://github.com/mculp/glide/releases/download/v0.1.0-beta.2/Glide-0.1.0-beta.2-macOS-arm64.dmg)** · macOS 14.2 or later · [SHA-256 checksum](https://github.com/mculp/glide/releases/download/v0.1.0-beta.2/SHA256SUMS)

Glide is now a standalone menu bar app. The DMG includes the runtime. You can install Glide, set up your API keys and run a task without opening Terminal.

## Install

1. Open the DMG, drag **Glide** to **Applications**, then eject the disk. If beta 1 is running, finish your task and choose **Quit Glide** in its sliders menu first. Quitting clears its conversation and draft.
2. Open **Glide** from Applications. **This beta is ad hoc signed and has no Apple notarization.** If macOS can’t verify the developer, confirm you trust this official download, then go to **System Settings → Privacy & Security → Open Anyway** for Glide. [Apple’s instructions](https://support.apple.com/en-us/102445) explain the warning.
3. Add an [OpenRouter key](https://openrouter.ai/keys), an [OpenAI key](https://platform.openai.com/api-keys), or both for **Quick** mode. **Check** tests authentication without running inference. **Save & Continue** saves your keys in Keychain.
4. Grant Glide Accessibility and Input Monitoring. Allow Screen Recording for window images or turn off **Include target window images**. Reopen Glide if macOS requests it. Click **Open Glide** when ready.

## Use Glide

Click the paper plane in the menu bar or press **Control–Option–G**. Type a task and press **Return**. Press **Escape** to stop. The sliders menu includes **API Keys & Permissions** for reviewing permissions, replacing keys or removing them.

Glide can change your Mac and send visible app content to the providers you select. Supervise changes and try a disposable task first. Your API accounts are billed for requests. The default $0.25 task limit can be exceeded by the last request or incomplete cost reporting.

[Setup screenshots and troubleshooting](https://github.com/mculp/glide/blob/v0.1.0-beta.2/GUIDE.md#setup-and-diagnostics) · [Benchmarks from earlier builds](https://github.com/mculp/glide/tree/v0.1.0-beta.2#benchmarks) · [MIT license](https://github.com/mculp/glide/blob/v0.1.0-beta.2/LICENSE)
