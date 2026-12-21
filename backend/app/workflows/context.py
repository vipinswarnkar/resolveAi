from datetime import date

from app.agents.base import AgentContext
from app.integrations import factory


def build_agent_context(today: date | None = None) -> AgentContext:
    """Resolve providers. In real mode a missing credential raises ProviderConfigurationError."""
    return AgentContext(
        llm=factory.get_llm(),
        search=factory.get_search(),
        embeddings=factory.get_embeddings(),
        vector_store=factory.get_vector_store(),
        gov_provider=factory.get_gov_provider,
        today=today or date.today(),
    )
