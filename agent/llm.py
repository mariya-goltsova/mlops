import os
import json
from pathlib import Path
from functools import lru_cache
from dotenv import load_dotenv
from langchain_gigachat import GigaChat

load_dotenv()
CFG = json.loads(Path(__file__).with_name("config.json").read_text(encoding="utf-8-sig"))

@lru_cache
def get_llm():
    return GigaChat(
        base_url="https://api.giga.chat/v1",
        credentials=os.environ["GIGACHAT_CREDENTIALS"],
        scope=os.environ["GIGACHAT_SCOPE"],
        model=os.environ["GIGACHAT_MODEL"],
        ca_bundle_file=os.getenv("GIGACHAT_CA_BUNDLE_FILE") or "certs/ca_bundle.pem",
        temperature=CFG["temperature"],
        max_tokens=CFG["max_tokens"],
        timeout=CFG["llm_timeout"]
    )


if __name__ == "__main__":
    response = get_llm().invoke("Что такое RAG? Ответь одним предложением.")
    print(response.content)
