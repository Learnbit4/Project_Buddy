from openai import OpenAI

from buddy.core.config import load_settings

c = load_settings()
client = OpenAI(base_url=c.llm_base_url, api_key=c.llm_api_key, max_retries=0)
candidates = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "models/gemini-2.5-flash",
]
for m in candidates:
    try:
        r = client.chat.completions.create(
            model=m,
            messages=[{"role": "user", "content": "Say OK"}],
            max_tokens=200,
        )
        print(m, "-> OK", repr(r.choices[0].message.content))
    except Exception as e:
        print(m, "->", type(e).__name__, getattr(e, "status_code", ""))
