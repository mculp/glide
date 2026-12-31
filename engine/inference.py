"""Small persistent SSE clients. One per inference lane. Never logs prompts, responses, images or keys."""

import base64
import http.client
import json
import os
import pathlib
import stat
import subprocess
import sys
import time

NAMES = {
    "ds": "deepseek/deepseek-v4.1-flash-1214",
    "luna": "openai/gpt-6-luna",
    "g38": "google/gemini-3.8-flash",
    "g31": "google/gemini-3.1-flash-lite",
    "hy": "tencent/hy4.1-flash",
    "kimi": "moonshotai/kimi-k3.2-flash",
    "qflash": "qwen/qwen3.8-flash",
    "terra": "openai/gpt-6.1-terra",
    "jev": "typesafe/jev-router",
}
# Estimated USD per million prompt and completion tokens when native APIs do not return a dollar amount.
RATES = {
    "luna": (0.10, 0.50),
    "terra": (1.0, 5.0),
    "g38": (0.75, 3.75),
    "g31": (0.25, 1.50),
    "ds": (0.3, 1.2),
    "kimi": (0.3, 1.2),
    "hy": (0.035, 0.1405),
    "qflash": (0.15, 0.47),
}


def direct_cost(model, tokens, output, details):
    """Price direct model input in mutually exclusive ordinary/read/write buckets."""
    if model not in RATES or not tokens:
        return None
    base, generated = RATES[model]
    reads = details.get("cached_tokens") or 0
    ttl = details.get("cache_write_tokens_details") or {}
    retained = ttl.get("ttl_12h_tokens") or 0
    short = ttl.get("ttl_30m_tokens") or 0
    writes = details.get("cache_write_tokens", short + retained) or 0
    plain = tokens - reads - writes
    if min(plain, reads, retained, writes - retained, output) < 0:
        return None
    if ttl and writes != short + retained:
        return None
    read_factor = 0.05 if model == "terra" else 0.1
    units = plain + reads * read_factor + (writes - retained) * 1.25 + retained * 2.5
    return (units * base + output * generated) / 1e6


_app_keys = {}


def configure_app(keys):
    """Only accept the contents of the app's private startup pipe."""
    if not isinstance(keys, dict) or not keys or keys.keys() - {"openai", "router"}:
        raise ValueError("Invalid provider selection")
    if any(
        not isinstance(k, str) or not 1 <= len(k) <= 1024
        or not k.isascii() or not k.isprintable() or " " in k
        for k in keys.values()
    ):
        raise ValueError("Invalid provider key")
    _app_keys.clear()
    _app_keys.update(keys)


def key(service):
    if getattr(sys, "_glide_app", False):
        if service not in _app_keys:
            raise RuntimeError(service + " key unavailable")
        return _app_keys[service]
    k = os.environ.get(
        {
            "openai": "OPENAI_API_KEY",
            "google": "GEMINI_API_KEY",
            "router": "OPENROUTER_API_KEY",
        }[service],
        "",
    ).strip()
    if service == "openai" and not k and os.getenv("OPENAI_API_KEY_FILE"):
        with pathlib.Path(os.environ["OPENAI_API_KEY_FILE"]).expanduser().open() as f:
            s = os.fstat(f.fileno())
            if (
                not stat.S_ISREG(s.st_mode)
                or s.st_uid != os.getuid()
                or s.st_mode & 0o077
                or s.st_size > 4096
            ):
                raise PermissionError("Expected a private OpenAI key file")
            k = f.read().strip()
    if service == "google" and not k:
        k = os.environ.get("GOOGLE_API_KEY", "")
        if not k:
            r = subprocess.run(
                [
                    "/usr/bin/security",
                    "find-generic-password",
                    "-s",
                    "gemini-api",
                    "-a",
                    "api-key",
                    "-w",
                ],
                capture_output=True,
                timeout=8,
            )
            k = r.stdout.decode().strip()
            if k.startswith("go-keyring-base64:"):
                k = base64.b64decode(k.split(":", 1)[1]).decode().strip()
    if not k or not k.isascii() or not k.isprintable() or " " in k:
        raise RuntimeError(service + " key unavailable")
    return k


class Client:
    def __init__(self, route, timeout=15):
        self.route = route
        r, _, self.tag = route.partition("@")
        self.api, self.id = r.split(":", 1) if ":" in r else ("router", r)
        self.model = NAMES[self.id]
        host = {
            "google": "generativelanguage.googleapis.com",
            "openai": "api.openai.com",
            "router": "openrouter.ai",
        }[self.api]
        self.conn = http.client.HTTPSConnection(host, timeout=timeout)
        self.token = None

    def close(self):
        self.conn.close()

    def ask(self, system, user, max_tokens=512, jpeg=None, chunk=None, cancel=None):
        api = self.api
        self.token = self.token or key(api)
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if api == "google":
            headers["x-goog-api-key"] = self.token
        else:
            headers["Authorization"] = "Bearer " + self.token
        img = base64.b64encode(jpeg).decode() if jpeg else None
        mid = self.model.split("/")[-1]
        if api == "router":
            path = "/api/v1/chat/completions"
            data = (
                user
                if not img
                else [
                    {"type": "text", "text": user},
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + img},
                    },
                ]
            )
            provider = (
                {"order": [self.tag], "allow_fallbacks": False}
                if self.tag
                else {"sort": "latency"}
            )
            provider["data_collection"] = "deny"
            body = dict(
                model=self.model,
                messages=[
                    dict(role="system", content=system),
                    dict(role="user", content=data),
                ],
                provider=provider,
                stream=True,
                stream_options={"include_usage": True},
                max_tokens=max_tokens,
                reasoning={"effort": "none", "exclude": True},
            )
            if self.id in ("g38", "kimi"):
                body["reasoning"]["effort"] = "low"
                body["max_tokens"] = max(512, max_tokens)
            if self.id not in ("luna", "terra"):
                body["temperature"] = 0
        elif api == "openai":
            data = [{"type": "input_text", "text": user}]
            if img:
                data.append(
                    {
                        "type": "input_image",
                        "image_url": "data:image/jpeg;base64," + img,
                    }
                )
            path = "/v1/responses"
            body = dict(
                model=mid,
                store=False,
                instructions=system,
                input=[dict(role="user", content=data)],
                stream=True,
                reasoning={"effort": "none"},
                max_output_tokens=max(16, max_tokens),
            )
            # All observations in this client are single-use changing screens.
            # With explicit mode and no breakpoints these do not create cache writes.
            if self.id == "terra":
                body["prompt_cache_options"] = {"mode": "explicit"}
        else:
            data = [{"text": user}]
            if img:
                data.append({"inlineData": {"mimeType": "image/jpeg", "data": img}})
            path = "/v1beta/models/" + mid + ":streamGenerateContent?alt=sse"
            body = dict(
                systemInstruction={"parts": [{"text": system}]},
                contents=[dict(role="user", parts=data)],
                generationConfig=dict(
                    maxOutputTokens=max(512, max_tokens)
                    if self.id == "g38"
                    else max_tokens,
                    thinkingConfig={
                        "thinkingLevel": "low" if self.id == "g38" else "minimal"
                    },
                ),
            )
        payload = json.dumps(body).encode()
        t = time.monotonic()

        def ms():
            return round((time.monotonic() - t) * 1000, 2)

        ttft = last = None
        txt = ""
        usage = {}
        provider = api
        complete = False
        reason = ""
        final = None
        phases = {}
        text_items = {}
        try:
            self.conn.request("POST", path, payload, headers)
            r = self.conn.getresponse()
            if r.status != 200:
                raw = r.read()
                try:
                    code = json.loads(raw).get("error", {}).get("code", "")
                except Exception:
                    code = ""
                raise RuntimeError(f"{api} HTTP {r.status} {code}")
            for line in r:
                if cancel and cancel():
                    raise InterruptedError("cancelled")
                if not line.startswith(b"data:"):
                    continue
                packet = line[5:].strip()
                if not packet or packet == b"[DONE]":
                    continue
                q = json.loads(packet)
                if "error" in q or q.get("type") in [
                    "response.failed",
                    "response.incomplete",
                ]:
                    raise RuntimeError("Incomplete model response")
                if api == "router":
                    provider = q.get("provider") or provider
                    usage = q.get("usage") or usage
                    choice = (q.get("choices") or [{}])[0]
                    reason = choice.get("finish_reason") or reason
                    complete = reason == "stop"
                    delta = (choice.get("delta") or {}).get("content") or ""
                elif api == "openai":
                    event = q.get("type")
                    index = q.get("output_index", 0)
                    if event in (
                        "response.output_item.added",
                        "response.output_item.done",
                    ):
                        phases[index] = (q.get("item") or {}).get("phase")
                    delta = q["delta"] if event == "response.output_text.delta" else ""
                    if delta:
                        text_items[index] = text_items.get(index, "") + delta
                        if phases.get(index) == "commentary":
                            delta = ""
                    response = q.get("response") or {}
                    usage = response.get("usage") or usage
                    if event == "response.completed":
                        complete = response.get("status", "completed") == "completed"
                        # Never join a progress message and a final command, even if both looked executable.
                        final = next(
                            (
                                v
                                for i, v in reversed(list(text_items.items()))
                                if phases.get(i) in (None, "final_answer")
                            ),
                            "",
                        )
                else:
                    usage = q.get("usageMetadata") or usage
                    reason = (q.get("candidates") or [{}])[0].get(
                        "finishReason"
                    ) or reason
                    complete = reason == "STOP"
                    delta = "".join(
                        p.get("text", "")
                        for p in (q.get("candidates") or [{}])[0]
                        .get("content", {})
                        .get("parts", [])
                        if not p.get("thought")
                    )
                if delta:
                    last = ms()
                    if ttft is None:
                        ttft = last
                    txt += delta
                    if chunk:
                        chunk(delta)
        except BaseException:
            self.close()
            raise
        a = usage.get(
            "input_tokens", usage.get("prompt_tokens", usage.get("promptTokenCount", 0))
        )
        b = usage.get(
            "output_tokens",
            usage.get(
                "completion_tokens",
                usage.get("candidatesTokenCount", 0)
                + usage.get("thoughtsTokenCount", 0),
            ),
        )
        cost = usage.get("cost")
        estimate = cost is None
        details = (usage.get("input_tokens_details") or {}) if api == "openai" else {}
        if estimate and api == "openai":
            cost = direct_cost(self.id, a, b, details)
        elif estimate and self.id in RATES and a:
            cost = (a * RATES[self.id][0] + b * RATES[self.id][1]) / 1e6
        if final is not None:
            txt = final
        complete = bool(complete and txt.strip())
        return txt.strip() if complete else "", dict(
            complete=complete,
            route=self.route,
            provider=provider,
            ms=ms(),
            first_ms=ttft,
            answer_ms=last,
            input=a,
            output=b,
            cache_reads=details.get("cached_tokens", 0),
            cache_writes=details.get("cache_write_tokens", 0),
            usd=cost,
            estimate=estimate,
        )
