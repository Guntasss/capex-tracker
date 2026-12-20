"""Tiny check that the API key in .env works: sends "Hello" to Claude and prints the reply."""

import os
import sys

import anthropic
from dotenv import load_dotenv

load_dotenv()  # reads ANTHROPIC_API_KEY from .env into the environment

if not os.environ.get("ANTHROPIC_API_KEY"):
    sys.exit("ANTHROPIC_API_KEY is empty. Paste your key into .env and save it.")

client = anthropic.Anthropic()  # picks up the key from the environment; never printed

try:
    response = client.messages.create(
        model="claude-opus-5-5",
        max_tokens=1024,
        messages=[{"role": "user", "content": "Hello"}],
    )
except anthropic.AuthenticationError:
    sys.exit("The API rejected the key. Check it was pasted correctly into .env.")
except anthropic.APIConnectionError as e:
    sys.exit(f"Couldn't reach the API: {e}")
except anthropic.APIStatusError as e:
    sys.exit(f"API error {e.status_code}: {e.message}")

if response.stop_reason == "refusal":
    sys.exit("Claude declined the request.")

for block in response.content:
    if block.type == "text":
        print(block.text)

print(f"\n(model: {response.model}, tokens in/out: {response.usage.input_tokens}/{response.usage.output_tokens})")
