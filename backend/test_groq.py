from dotenv import load_dotenv
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import json

load_dotenv(override=True)

key = os.getenv("GROQ_API_KEY")

if not key:
    print("ERROR: GROQ_API_KEY not found in .env")
    raise SystemExit(1)

payload = {
    "model": "openai/gpt-oss-20b",
    "messages": [
        {"role": "user", "content": "Reply with exactly: OK"}
    ],
    "max_tokens": 20
}

request = Request(
    "https://api.groq.com/openai/v1/chat/completions",
    data=json.dumps(payload).encode("utf-8"),
    headers={
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json"
    },
    method="POST"
)

try:
    with urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
        print("HTTP:", response.status)
        print("Response:", result["choices"][0]["message"]["content"])
except HTTPError as error:
    print("HTTP error:", error.code)
    print("Details:", error.read().decode("utf-8")[:1500])
except Exception as error:
    print(type(error).__name__ + ":", error)
