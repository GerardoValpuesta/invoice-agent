"""The only place that talks to Ollama."""
import json
import os
import urllib.request

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.getenv("OLLAMA_MODEL", "gemma4:e4b")


def chat(messages: list[dict], trace, **options) -> dict:
    """Send one chat request, add its token counts to the trace, return the reply message."""
    body = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_ctx": 8192},
        **options,
    }
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        data = json.load(response)
    trace.input_tokens += data.get("prompt_eval_count", 0)
    trace.output_tokens += data.get("eval_count", 0)
    return data["message"]
