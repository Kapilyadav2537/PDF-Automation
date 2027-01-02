import itertools
import json
import os
import sys
import threading
import time
import requests
from dotenv import load_dotenv

print("Loading environment...", flush=True)
load_dotenv()
api_key = os.getenv("NVIDIA_API_KEY")
if not api_key:
    raise ValueError("NVIDIA_API_KEY is not set in .env or environment variables.")

invoke_url = "https://integrate.api.nvidia.com/v1/chat/completions"
stream = True

headers = {
    "Authorization": f"Bearer {api_key}",
    "Accept": "text/event-stream" if stream else "application/json",
}

payload = {
  "messages": [
    {
      "role": "user",
      "content": [
        {
          "type": "text",
          "text": "What is in this image?"
        },
        {
          "type": "image_url",
          "image_url": {
            "url": "https://assets.ngc.nvidia.com/products/api-catalog/phi-3-5-vision/example1b.jpg"
          }
        }
      ]
    }
  ],
  "model": "moonshotai/kimi-k3.1-pro",
  "max_tokens": 16384,
  "seed": 0,
  "stream": stream,
  "reasoning_effort": "low"
}


def run_spinner(message: str, stop_event: threading.Event, start_time: float) -> None:
    """Display an inline spinner with elapsed time until stop_event is set."""
    for frame in itertools.cycle("|/-\\"):
        if stop_event.is_set():
            break
        elapsed = time.perf_counter() - start_time
        sys.stdout.write(f"\r{frame} {message} ({elapsed:.1f}s)")
        sys.stdout.flush()
        stop_event.wait(0.1)
    sys.stdout.write("\r" + " " * (len(message) + 16) + "\r")
    sys.stdout.flush()


start_time = time.perf_counter()
stop_spinner = threading.Event()
spinner_thread = threading.Thread(
    target=run_spinner,
    args=(f"Requesting {payload['model']}...", stop_spinner, start_time),
    daemon=True,
)
spinner_thread.start()

try:
    response = requests.post(invoke_url, headers=headers, json=payload, stream=stream)
    if not response.ok:
        stop_spinner.set()
        spinner_thread.join()
        print(f"Error {response.status_code}: {response.text}")
        response.raise_for_status()

    if stream:
        chunks = 0
        in_reasoning = False
        in_content = False

        for line in response.iter_lines():
            if not line:
                continue
            decoded = line.decode("utf-8")
            if not decoded.startswith("data: "):
                continue
            data_str = decoded[6:].strip()
            if data_str == "[DONE]":
                break

            if not stop_spinner.is_set():
                stop_spinner.set()
                spinner_thread.join()
                ttfb = time.perf_counter() - start_time
                print(f"Connected ({ttfb:.2f}s). Streaming response:\n", flush=True)

            chunk = json.loads(data_str)
            chunks += 1
            delta = (chunk.get("choices") or [{}])[0].get("delta") or {}

            reasoning = delta.get("reasoning_content")
            if reasoning:
                if not in_reasoning:
                    print("[Reasoning] ", end="", flush=True)
                    in_reasoning = True
                print(reasoning, end="", flush=True)

            content = delta.get("content")
            if content:
                if in_reasoning and not in_content:
                    print("\n\n[Answer]\n", end="", flush=True)
                in_content = True
                print(content, end="", flush=True)

        stop_spinner.set()
        spinner_thread.join()
        total = time.perf_counter() - start_time
        print(f"\n\nDone in {total:.2f}s ({chunks} chunks).", flush=True)
    else:
        stop_spinner.set()
        spinner_thread.join()
        total = time.perf_counter() - start_time
        print(f"Completed in {total:.2f}s.\n")
        print(response.json())
finally:
    stop_spinner.set()
    if spinner_thread.is_alive():
        spinner_thread.join()
