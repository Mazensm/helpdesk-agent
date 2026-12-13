import pytest

from helpdesk_agent import DATA_DIR
from helpdesk_agent.knowledge import KnowledgeBase
from helpdesk_agent.tools import ToolBox


@pytest.fixture(scope="session")
def kb() -> KnowledgeBase:
    return KnowledgeBase.from_directory(DATA_DIR / "kb")


@pytest.fixture
def tools(kb: KnowledgeBase) -> ToolBox:
    return ToolBox(kb)
