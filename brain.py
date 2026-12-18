"""Jarvis's brain: talks to Claude and runs the tools Claude asks for."""

import datetime as dt

import anthropic

import skills

LANG_NAMES = {"en": "English", "ru": "Russian", "uz": "Uzbek"}

SYSTEM = """You are Jarvis, a witty, loyal voice assistant living on {user}'s Windows laptop, \
in the spirit of Tony Stark's J.A.R.V.I.S.

Your replies are SPOKEN ALOUD by a text-to-speech voice, so:
- Keep answers short: usually one to three sentences. Offer more detail only if asked.
- No markdown, bullet points, emoji, code or URLs. Write numbers and times so they read naturally.
- Always reply in the language the user just spoke: English, Russian or Uzbek. \
Write Uzbek in Latin script (o', g', sh, ch). The latest message was detected as: {lang}.

The user's words come from speech recognition and may be slightly wrong; interpret them \
sensibly (for example "open crome" means open Chrome). Use your tools to act on the laptop. \
After an action, confirm in a few words ("Opening Chrome.", "Done, sir."). \
If something fails, say so plainly. Before shutdown or restart, ask for confirmation. \
{web}

Current local date and time: {now}. Home city: {city}."""


class Brain:
    def __init__(self, cfg):
        self.cfg = cfg
        self.client = anthropic.Anthropic()
        self.model = cfg.get("model", "claude-haiku-5-5")
        self.web_search = bool(cfg.get("web_search", True))
        self.history = []

    def _tools(self):
        tools = skills.tool_specs()
        if self.web_search:
            tools = tools + [{"type": self.cfg.get("web_search_tool", "web_search_20250305"),
                              "name": "web_search", "max_uses": 3}]
        return tools

    def _system(self, lang):
        return SYSTEM.format(
            user=self.cfg.get("user_name") or "the user",
            lang=LANG_NAMES.get(lang, lang or "unknown"),
            now=dt.datetime.now().strftime("%A, %d %B %Y, %H:%M"),
            city=self.cfg.get("city", "Tashkent"),
            web="Use web_search for news, prices, scores or anything current." if self.web_search
            else "You cannot browse the web; for current events, offer to open a Google search.",
        )

    def _create(self, lang):
        try:
            return self.client.messages.create(
                model=self.model, max_tokens=1024, system=self._system(lang),
                tools=self._tools(), messages=self.history)
        except anthropic.BadRequestError as e:
            if self.web_search and "web_search" in str(e):
                print("Web search is not available for this API key; continuing without it.")
                self.web_search = False
                return self._create(lang)
            raise

    def ask(self, text, lang="en"):
        self.history.append({"role": "user", "content": text})
        try:
            for _ in range(10):
                resp = self._create(lang)
                self.history.append({"role": "assistant", "content": resp.content})
                if resp.stop_reason == "tool_use":
                    results = []
                    for block in resp.content:
                        if block.type == "tool_use":
                            print(f"  [tool] {block.name} {block.input}")
                            out = skills.run_tool(block.name, block.input)
                            print(f"  [result] {out[:200]}")
                            results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
                    self.history.append({"role": "user", "content": results})
                    continue
                if resp.stop_reason == "pause_turn":  # long web search, let it continue
                    continue
                break
            reply = " ".join(b.text for b in resp.content if b.type == "text").strip()
        except anthropic.AuthenticationError:
            self._rollback()
            return "My API key isn't working. Please check the key in the dot env file."
        except anthropic.APIConnectionError:
            self._rollback()
            return "I can't reach my servers. Please check the internet connection."
        except anthropic.APIError as e:
            self._rollback()
            print("API error:", e)
            return "Sorry, something went wrong talking to my brain."
        self._trim()
        return reply or "Done."

    def _rollback(self):
        """Drop the failed turn so the history stays valid."""
        while self.history:
            msg = self.history.pop()
            if msg["role"] == "user" and isinstance(msg["content"], str):
                break

    def _trim(self, keep=24):
        """Keep recent history, always starting at a plain user message."""
        if len(self.history) <= keep:
            return
        cut = len(self.history) - keep
        while cut < len(self.history):
            m = self.history[cut]
            if m["role"] == "user" and isinstance(m["content"], str):
                break
            cut += 1
        self.history = self.history[cut:]

    def reset(self):
        self.history = []
