# Glide 0.1.0 beta 1

[GitHub release](https://github.com/mculp/glide/releases/tag/v0.1.0-beta.1) · [MIT license](LICENSE)

Glide is a desktop agent for Apple silicon Macs. Describe the outcome in a floating panel, follow the mint pointer, and ask a question whenever you need to understand what happened.

## In this beta

- Choose controls from the live Mac Accessibility tree and use individual window images when needed.
- Move between apps, answer a clarification, or steer the task after a pause without repeating the request.
- Ask about recent actions in read-only chat. Show a target with a bracket, ring, or speech bubble.
- Use experimental background mode with supported controls in other open windows.
- Set a spending limit and inspect an activity report that omits the prompt and screen contents.

## Install

Choose the source archive to build locally with Apple’s Command Line Tools or the macOS arm64 ZIP for prebuilt native components. Both include the user guide and require a native Python 3.10+ interpreter. The native components target macOS 14.2+. The tested host ran macOS 26.6.2. The prebuilt binaries are ad hoc signed and unnotarized.

With both archives and `SHA256SUMS` in the same folder, run `shasum -a 256 -c SHA256SUMS` from that folder. To verify just one download, run `shasum -a 256` followed by its filename and compare the digest against the matching line.

Unpack one archive and follow [Get started](README.md#get-started). If an older panel is running, quit it from the sliders menu before launching the new copy. Closing the panel process discards its conversation and any unsent draft.

## Before using real data

Glide can change your Mac. It sends task context to your chosen model providers and uses your API balance. The default task limit is $0.25 and can be exceeded by the last request or incomplete usage reporting. Review what is visible, try a disposable task, and check any important outcome yourself.

Foreground keyboard focus is shared. Background actions and direct clicks depend on app and macOS behavior. Some controls cannot be reached. A model may misread a state or stop before the job is complete. Press **Escape** to stop. Changes already made remain in place.

For a bug report, include the version, macOS version, profile, and the smallest reproducible example using invented data. Inspect any attached statistics or images for private information first.
