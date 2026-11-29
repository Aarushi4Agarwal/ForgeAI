"""Run a generated agent from its definition file, outside the factory.

Usage (from backend/, with Ollama running):

    python -m app.scripts.run_agent path/to/agent_v2.json "How many annual leave days do I get?"
    python -m app.scripts.run_agent path/to/agent_v2.json            # interactive: one question per line

Download a definition with ``GET /api/agents/{id}/definition?download=true``.
Only the definition file, its knowledge base index and its uploaded documents
are used: no run, stage or evaluation data is read. This demonstrates that
the runtime is generic and independent of the factory pipeline.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.core.config import get_settings
from app.core.exceptions import ForgeError
from app.schemas.runtime import ChatTurn
from app.services.llm.ollama_client import OllamaClient
from app.services.retrieval.embeddings import get_sentence_transformer
from app.services.runtime.agent_loader import load_definition_file
from app.services.runtime.chat_service import run_turn
from app.services.tools.registry import ToolRegistry


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("definition", type=Path)
    parser.add_argument("question", nargs="?")
    args = parser.parse_args()

    settings = get_settings()
    llm = OllamaClient(settings.ollama_base_url, timeout_seconds=settings.llm_timeout_seconds,
                       health_timeout_seconds=settings.llm_health_timeout_seconds)
    embedder = get_sentence_transformer(settings.embedding_model, settings.embedding_device, settings.embedding_batch_size)
    try:
        definition = load_definition_file(args.definition)
    except ForgeError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 2
    print(f"{definition.name} v{definition.version} · tools: {', '.join(t.tool_id for t in definition.tools) or 'none'}")

    history: list[ChatTurn] = []
    questions = [args.question] if args.question else (line.strip() for line in sys.stdin)
    for question in questions:
        if not question:
            continue
        try:
            response, _ = run_turn(definition, question, history, settings=settings, llm=llm, embedder=embedder,
                                   registry=ToolRegistry())
        except ForgeError as exc:
            print(f"error: {exc.message} {exc.details or ''}", file=sys.stderr)
            return 1
        print(f"\nQ: {question}\n\n{response.answer}\n")
        print(f"[guard: {response.guard.rule} · tools: {[c.tool_id for c in response.tool_calls]} · "
              f"contract {'ok' if response.contract_satisfied else 'VIOLATED'} · {response.llm_calls} LLM calls · "
              f"{response.duration_ms / 1000:.1f}s]")
        history += [ChatTurn(role="user", content=question), ChatTurn(role="assistant", content=response.answer)]
    return 0


if __name__ == "__main__":
    sys.exit(main())
