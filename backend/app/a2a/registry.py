"""Agent Registry - Dynamic agent registration and discovery.

Provides a registry where agents self-register with metadata descriptors.
The Orchestrator uses this to dispatch agents dynamically instead of hardcoded if/else.
The Planner uses build_planner_prompt_section() to auto-generate the available agents
section for its LLM prompt.

Adding a new agent is:
    registry.register(MyAgent(llm), AgentDescriptor(name="my_agent", ...))
Without touching Orchestrator, Planner, or any other agent.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from .base_agent import BaseA2AAgent

logger = logging.getLogger(__name__)


@dataclass
class AgentDescriptor:
    """Metadata describing an agent's capabilities and pipeline contract."""

    name: str                          # "executor", "visualizer"
    description: str                   # Description for the Planner LLM prompt
    capabilities: list[str]            # ["query", "statistics", "group_by"]
    input_keys: list[str]              # What it needs from pipeline_data
    output_keys: list[str]             # What it produces into pipeline_data
    retry_on_error: bool = True        # Whether Orchestrator should replan on failure


@dataclass
class AgentContext:
    """Encapsulates everything an agent's run() method can need."""

    user_message: str
    plan_parameters: dict[str, Any]
    memory: Any                        # SharedMemory
    pipeline_data: dict[str, Any]      # Accumulated outputs from previous agents
    arcgis_token: str = ""
    session_context: dict[str, Any] | None = None


@dataclass
class AgentResult:
    """Standardized output from an agent's run() method."""

    success: bool
    data: dict[str, Any]               # Output (geo_data, actions, narration, etc.)
    error: str | None = None
    narration: str | None = None


class AgentRegistry:
    """Registry for dynamic agent discovery and dispatch.

    Agents register themselves with a descriptor that includes name, capabilities,
    and pipeline contract (input/output keys). The Orchestrator iterates over
    agents_to_run from the Planner and dispatches via this registry.
    """

    def __init__(self):
        self._agents: dict[str, tuple["BaseA2AAgent", AgentDescriptor]] = {}
        self._aliases: dict[str, str] = {}

    def register(self, agent: "BaseA2AAgent", descriptor: AgentDescriptor) -> None:
        """Register an agent with its descriptor."""
        self._agents[descriptor.name] = (agent, descriptor)
        logger.info(f"Registered agent: {descriptor.name}")

    def add_alias(self, alias: str, canonical_name: str) -> None:
        """Add an alias that resolves to a canonical agent name."""
        self._aliases[alias] = canonical_name

    def resolve_alias(self, name: str) -> str:
        """Resolve an alias to its canonical name, or return as-is."""
        return self._aliases.get(name, name)

    def get(self, name: str) -> tuple["BaseA2AAgent", AgentDescriptor] | None:
        """Get agent and descriptor by name, resolving aliases."""
        canonical = self.resolve_alias(name)
        return self._agents.get(canonical)

    def get_all_descriptors(self) -> list[AgentDescriptor]:
        """Get all registered agent descriptors."""
        return [desc for _, desc in self._agents.values()]

    def build_planner_prompt_section(self) -> str:
        """Auto-generate the 'Available Agents' section for the Planner prompt.

        This ensures the Planner always knows about all registered agents
        without hardcoding their names in the prompt file.
        """
        lines = []
        for _, descriptor in self._agents.values():
            caps = ", ".join(descriptor.capabilities)
            lines.append(f"- **{descriptor.name}**: {descriptor.description} (capabilities: {caps})")
        return "\n".join(lines)
