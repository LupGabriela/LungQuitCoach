"""LLM client for a local Ollama server (POST /api/generate, port 11434 by default).
Tests use a fake model (tests/fakes.py), so no model is needed to run them."""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Protocol

DEFAULT_MODEL = "qwen3:4b-instruct"  # plain "qwen3:4b" is the thinking-only build on Ollama

SYSTEM_PROMPT = """You write short, kind, plain-language explanations of lung cancer risk results
for adults without medical training. You receive the LANGUAGE, the FACTS, a list of
MARKERS with their meaning, and one EXAMPLE. They are the only source of facts.
A marker is replaced by a finished phrase after you write. The program does this, not you.
Rules:
1. Write every sentence in the given LANGUAGE.
2. Never write a number, digit or number word. Write the marker instead, exactly as listed.
3. Use each marker only for what its meaning says. Add no unit after it ("hours", "percent").
4. Say the person's risk today: {plco.display} and {plco.horizon} in the same sentence.
5. Describe quitting and continuing only in the direction given in FACTS.
6. Never say the person has or does not have a disease or damage. Never say they are safe.
7. If there are X-ray items, say that the computer model flagged them and that a doctor
   should look at the image. Never present them as facts about the person.
8. Write full sentences in one paragraph: no headings, no lists, no bold text.
9. Use short sentences and everyday words, at most 120 words. Speak to the person as "you".
   Follow the structure of the EXAMPLE, but use your own words.
"""


class LLM(Protocol):
    def generate(self, prompt: str) -> str: ...


class OllamaLLM:
    def __init__(self, model: str = DEFAULT_MODEL, host: str | None = None, timeout: int = 300,
                 temperature: float | None = None, seed: int = 2026):
        self.model = model
        self.temperature = temperature  # None = the model's default
        self.seed = seed
        self.host = host or os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        self.timeout = timeout

    def generate(self, prompt: str) -> str:
        options: dict = {"seed": self.seed}
        if self.temperature is not None:
            options["temperature"] = self.temperature
        # think=False: Qwen 3 thinks by default, which would make a CPU-only
        # laptop write a long hidden reasoning trace before every explanation
        body = json.dumps({"model": self.model, "system": SYSTEM_PROMPT, "prompt": prompt,
                           "stream": False, "think": False, "options": options}).encode()
        req = urllib.request.Request(f"{self.host}/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())["response"]
