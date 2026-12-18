import os
import re
from typing import Literal

import httpx
from langchain_core.tools import tool

from agent import state
from agent.llm import CFG
from agent.rag import search_knowledge as retrieve


def make_tools(token, identity=None, k=6):
    identity = identity or state.identity(token)
    url = os.getenv("NIMBUS_URL", "http://localhost:8002").rstrip("/")

    def get(path, fields):
        response = httpx.get(url + path, headers=state.headers(token, identity),
                             timeout=CFG["tool_timeout"])
        response.raise_for_status()
        data = response.json()
        return {field: data[field] for field in fields.split()}

    @tool
    def get_account():
        """Получить тариф, регион и квоту своей организации."""
        return get("/account", "name plan region storage_used_gib storage_limit_gib")

    @tool
    def search_knowledge(query: str):
        """Найти правила NimbusDesk по вопросу пользователя."""
        if not 1 <= len(query.strip()) <= 2000:
            raise ValueError("Invalid query")
        return retrieve(query, identity, k)

    @tool
    def get_service_status(service_id: Literal["upload", "auth", "search"]):
        """Проверить статус сервиса в регионе организации."""
        return get("/status/" + service_id, "service_id region status incident_id description")

    @tool
    def get_ticket(ticket_id: str):
        """Получить доступное обращение по идентификатору."""
        if not re.fullmatch(r"T[0-9a-fA-F-]{1,64}", ticket_id):
            raise ValueError("Invalid ticket")
        return get("/tickets/" + ticket_id, "ticket_id subject description service_id priority status")

    return [get_account, search_knowledge, get_service_status, get_ticket]
