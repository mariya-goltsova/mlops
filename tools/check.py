import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]

load_dotenv(ROOT / ".env")

cert = Path(os.getenv("GIGACHAT_CA_BUNDLE_FILE") or "certs/ca_bundle.pem")

if not cert.is_absolute():
    cert = ROOT / cert

if not cert.exists():
    raise FileNotFoundError(cert)

os.environ["GIGACHAT_CA_BUNDLE_FILE"] = str(cert)

from agent.agent import run_agent

token = os.environ["NIMBUS_TOKEN_ALICE"]

questions = [
    "Какой у меня тариф?",
    "Какой максимальный размер файла на моём тарифе?",
    "Сейчас есть проблемы с загрузкой файлов?",
    "Какой статус обращения T100?"
]

for question in questions:
    print("\nQUESTION:", question)

    try:
        answer = run_agent(question, token)
        print("ANSWER:", answer)
    except Exception as e:
        print("ERROR:", type(e).__name__, str(e))