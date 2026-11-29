from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.agent import Agent, AgentVersion


class AgentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, agent: Agent) -> Agent:
        self.session.add(agent)
        self.session.flush()
        return agent

    def get(self, agent_id: str) -> Agent | None:
        return self.session.get(Agent, agent_id)

    def get_or_raise(self, agent_id: str) -> Agent:
        agent = self.get(agent_id)
        if agent is None:
            raise NotFoundError(f"Agent '{agent_id}' was not found.", details={"agent_id": agent_id})
        return agent

    def get_for_run(self, run_id: str) -> Agent | None:
        return self.session.scalar(select(Agent).where(Agent.run_id == run_id))

    def list_agents(self) -> list[Agent]:
        return list(self.session.scalars(select(Agent).order_by(Agent.created_at.desc(), Agent.id.desc())))

    def get_version(self, agent_id: str, version: int | None = None) -> AgentVersion:
        """A specific version, or the agent's current version when ``version`` is None."""
        agent = self.get_or_raise(agent_id)
        wanted = version if version is not None else agent.current_version
        found = next((v for v in agent.versions if v.version == wanted), None)
        if found is None:
            raise NotFoundError(f"Agent '{agent_id}' has no version {wanted}.", details={"versions": [v.version for v in agent.versions]})
        return found
