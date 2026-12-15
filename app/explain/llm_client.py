"""LLM client for a local Ollama server (POST /api/generate, port 11434 by default).
Tests use a fake model (tests/fakes.py), so no model is needed to run them."""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Protocol

DEFAULT_MODEL = "qwen3:4b-instruct"  # plain "qwen3:4b" is the thinking-only build on Ollama

SYSTEM_PROMPT = """You write short, kind, plain-language letters that explain a lung cancer risk result
to an adult without medical training. You receive what is known about the PERSON and a list of
TASKS: what each sentence must say. They are the only source of facts; add nothing to them.
Words in curly brackets, such as {plco.display}, are markers. The program replaces them with the
real numbers later. Copy each marker exactly, with its brackets.
Rules:
1. Do every task in order, in full sentences that start with a capital letter and end with a
   full stop. One paragraph, at most 120 words.
2. Never write a number, digit or number word yourself.
3. Never say the person has or does not have a disease or damage. Never say they are safe.
4. Never describe what is on the X-ray yourself.
5. Speak to the person as "you". Use your own warm, everyday words.
6. Write only the letter: no greeting, no title, no list, no comment about the task.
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
