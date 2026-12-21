# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
"""
Apex HiveMind - Central AI client (DeepSeek / Zhipu GLM)
========================================================
Every AI feature in the app talks to the LLM through this module so the
base URL, model, timeouts and usage logging stay consistent:

    Apex Core chat ............ agents/apex_core.py      (tools + history)
    HiveMind PDF strategist ... bots/report_generator.py
    Night Scanner notes ....... bots/night_scanner.py
    News briefing ............. app.py  (News Reader page)
    Fact-check analysis ....... app.py  (Fact Verification page)
    Portfolio review .......... app.py  (Portfolio Tracker page)
    Dev Console code rewriter . app.py  (rewrites this app's own source)

Mock behaviour: when DEEPSEEK_API_KEY is missing, llm_ready() returns False
and the helpers return None - callers fall back to their deterministic
paths, so the whole app keeps working without a key.

Every call (success or failure) is logged to the `ai_usage` table, which the
Dev Console shows as a spend/health dashboard.
"""

import json
import os
import time

from dotenv import load_dotenv

from utils import database as db

load_dotenv()

REASONER_MODEL = "deepseek-reasoner"
TIMEOUT = int(os.getenv("DEEPSEEK_TIMEOUT", "120"))


def _provider():
    """First configured provider wins. Keys are read from the environment /
    the local .env via load_dotenv() above - never hardcoded, never printed.
    DEEPSEEK_API_KEY is preferred; ZHIPU_API_KEY (Zhipu GLM, OpenAI-compatible
    endpoint) is the fallback so the AI layer works with whichever key is
    stored locally."""
    if os.getenv("DEEPSEEK_API_KEY"):
        return {
            "name": "deepseek",
            "key": os.environ["DEEPSEEK_API_KEY"],
            "base_url": os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            "model": os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        }
    if os.getenv("ZHIPU_API_KEY"):
        return {
            "name": "zhipu",
            "key": os.environ["ZHIPU_API_KEY"],
            "base_url": os.getenv("ZHIPU_BASE_URL", "https://open.bigmodel.cn/api/paas/v4"),
            "model": os.getenv("ZHIPU_MODEL", "glm-4-flash"),
        }
    return None


def api_key():
    prov = _provider()
    return prov["key"] if prov else ""


def llm_ready():
    """True when an AI provider key (DeepSeek or Zhipu) is configured."""
    return _provider() is not None


def _client():
    from openai import OpenAI
    prov = _provider()
    return OpenAI(api_key=prov["key"], base_url=prov["base_url"], timeout=TIMEOUT)


def chat(messages, model=None, temperature=0.4, max_tokens=4096,
         tools=None, tool_choice=None, feature="chat", use_reasoner=False,
         json_mode=False):
    """One chat completion. Returns the full response object, or None on
    failure / when no key is configured. Logs to the ai_usage table."""
    if not llm_ready():
        return None
    prov = _provider()
    model = model or (REASONER_MODEL if (use_reasoner and prov["name"] == "deepseek")
                      else prov["model"])
    started = time.time()
    try:
        kwargs = dict(model=model, messages=messages, temperature=temperature,
                      max_tokens=max_tokens)
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = tool_choice or "auto"
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = _client().chat.completions.create(**kwargs)
        usage = getattr(resp, "usage", None)
        db.log_ai_usage(feature, model, True,
                        getattr(usage, "prompt_tokens", None),
                        getattr(usage, "completion_tokens", None),
                        int((time.time() - started) * 1000), None)
        return resp
    except Exception as e:
        db.log_ai_usage(feature, model, False, None, None,
                        int((time.time() - started) * 1000), str(e)[:300])
        return None


def complete(system, user, feature="complete", temperature=0.4,
             max_tokens=4096, use_reasoner=False):
    """One-shot text completion (system + user). Returns text or None."""
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": user}]
    resp = chat(messages, temperature=temperature, max_tokens=max_tokens,
                feature=feature, use_reasoner=use_reasoner)
    if resp is None:
        return None
    try:
        return resp.choices[0].message.content or None
    except Exception:
        return None


def chat_json(system, user, feature="json", temperature=0.2, max_tokens=4096):
    """One-shot completion parsed as JSON. Returns an object/list or None.

    Uses DeepSeek's JSON mode when possible and falls back to extracting the
    outermost {...} / [...] block from a prose answer.
    """
    text = complete(
        system + "\nRespond with valid JSON only - no prose, no markdown fences.",
        user, feature=feature, temperature=temperature, max_tokens=max_tokens)
    if not text:
        return None
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").lstrip()
        if text.lower().startswith("json"):
            text = text[4:].lstrip()
    try:
        return json.loads(text)
    except Exception:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except Exception:
                continue
    return None


def strip_code_fences(text):
    """Remove markdown code fences the model sometimes wraps output in."""
    if not text:
        return text
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`").lstrip()
        # drop a leading language tag like 'python' / 'json'
        first_line, _, rest = t.partition("\n")
        if first_line.lower() in ("python", "json", "text", ""):
            t = rest if rest else first_line
        return t.rstrip("`").rstrip()
    return t
