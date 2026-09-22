"""Yerel bir modelle tek bölüm ajanı ve kaynak kapsamı pilotu çalıştırır.

Bu araç kalıcı taslak veya proje verisi yazmaz. Seçilen kasadan yalnızca RAG
bağlamı okur, bir bölüm ajanı çalıştırır ve rol sözleşmesinin özetini JSON
olarak yazar.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.agents.contracts import writer_contract
from backend.agents.section_agents import SectionAgent
from backend.projects.project_store import project_store
from backend.rag.retriever import retriever


async def run(args) -> dict:
    meta = project_store.get_project(args.project_id)
    topic = args.topic or meta.get("topic") or "Quenching and Partitioning çelikleri"
    objective = args.objective or meta.get("objective") or "Kaynaklardaki mekanizmaları ihtiyatlı özetlemek"
    chunks = retriever.retrieve_index_first(
        f"{topic} {objective}", project_id=args.project_id,
    )
    context = {
        "project_id": args.project_id,
        "research_topic": topic,
        "research_objective": objective,
        "language": meta.get("language", "tr"),
        "citation_style": meta.get("citation_style", "ieee"),
        "style_profile": meta.get("style_profile", "technical_engineering"),
        "context_chunks": chunks,
        "temperature": 0,
        "max_tokens": args.max_tokens,
    }
    agent = SectionAgent(args.section, args.model, "ollama", "pilot_agent")
    timed_out = False
    try:
        output = await asyncio.wait_for(agent.execute(context), timeout=args.timeout_seconds)
    except asyncio.TimeoutError:
        timed_out = True
        agent.status = "timed_out"
        agent.error = f"Pilot {args.timeout_seconds} saniye içinde tamamlanmadı."
        output = ""
    contract = writer_contract(args.section, context, output)
    return {
        "project_id": args.project_id,
        "section": args.section,
        "model": args.model,
        "agent_status": agent.get_status(),
        "context_chunks": len(chunks),
        "output_words": len((output or "").split()),
        "timed_out": timed_out,
        "contract": contract,
        "output_preview": (output or "")[:500],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id", default="default")
    parser.add_argument("--section", default="abstract", choices=SectionAgent.SECTION_TYPES)
    parser.add_argument("--model", default="vibethinker-3b-q8_0:latest")
    parser.add_argument("--topic")
    parser.add_argument("--objective")
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--timeout-seconds", type=float, default=45)
    args = parser.parse_args()
    result = asyncio.run(run(args))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    status = result["agent_status"]["status"]
    contract = result["contract"]
    return 0 if status == "completed" and contract["status"] == "satisfied" else 1


if __name__ == "__main__":
    raise SystemExit(main())
