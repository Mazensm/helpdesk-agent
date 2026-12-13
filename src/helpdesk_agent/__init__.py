"""helpdesk-agent: an LLM agent that triages and answers IT support tickets, safely."""

from pathlib import Path

from helpdesk_agent.agent import AgentResult, HelpdeskAgent
from helpdesk_agent.knowledge import KnowledgeBase
from helpdesk_agent.llm import ChatModel, model_from_env
from helpdesk_agent.tools import Resolution, ToolBox

__all__ = ["AgentResult", "HelpdeskAgent", "KnowledgeBase", "Resolution", "ToolBox", "build_agent", "model_from_env"]
__version__ = "1.0.0"

DATA_DIR = Path(__file__).resolve().parent / "data"


def build_agent(model: ChatModel | None = None, kb_dir: Path | None = None) -> HelpdeskAgent:
    kb = KnowledgeBase.from_directory(kb_dir or DATA_DIR / "kb")
    return HelpdeskAgent(model or model_from_env(), ToolBox(kb))
