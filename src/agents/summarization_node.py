import re

from src.schemas.state import AgentState, IngestedItem, SummaryItem
from src.config.settings import settings
from src.prompts.templates import get_prompt_template
from src.agents.base_node import BaseNode


_SOURCE_REF = re.compile(r"\[\[(SRC-\d{3,})\]\]")


def _source_bank(items: list[IngestedItem]) -> dict[str, IngestedItem]:
    """Assign deterministic IDs to this run's deduplicated items."""
    return {f"SRC-{index:03d}": item for index, item in enumerate(items, start=1)}


def _format_items(items: list[tuple[str, IngestedItem]]) -> str:
    return "\n\n".join(
        f"- Source ID: [[{source_id}]]\n  Title: {item.title}\n  {item.excerpt}"
        for source_id, item in items
    )


def _resolve_source_refs(text: str, source_bank: dict[str, IngestedItem]) -> str:
    """Turn valid model citations into links; remove unknown IDs safely."""
    def replace(match: re.Match) -> str:
        source_id = match.group(1)
        item = source_bank.get(source_id)
        if item is None:
            return ""
        label = item.source_name or item.title
        return f"[{label}]({item.url})"

    return _SOURCE_REF.sub(replace, text)


class SummarizationNode(BaseNode):

    def get_capabilities(self) -> list[str]:
        return ["summarize_github_releases", "summarize_docs", "summarize_research_papers",
                "summarize_news", "summarize_blogs"]

    def _summarize(self, state: AgentState, source_type: str, prompt_key: str) -> dict:
        source_bank = _source_bank(state.deduped_items)
        source_types = {source_type} if isinstance(source_type, str) else set(source_type)
        items = [
            (source_id, item)
            for source_id, item in source_bank.items()
            if item.source_type in source_types
        ]
        if not items:
            return {"summaries": []}

        failures = "\n".join(f"- {error}" for error in state.errors) or "- None"
        prompt = get_prompt_template(prompt_key).format(
            items=_format_items(items), source_failures=failures,
        )
        if state.errors:
            prompt += (
                "\n\nSource retrieval failures for this run:\n"
                f"{failures}\n\n"
                "Briefly disclose these unavailable sources or categories in the summary. "
                "Do not infer or invent any missing results."
            )

        try:
            summary_text = self.ai_service.generate(
                prompt=prompt,
                model_name=settings.SUMMARIZATION_MODEL,
            )
        except Exception as e:
            return {"summaries": [], "errors": [f"[summarize_{source_type}] {e}"]}

        return {
            "summaries": [SummaryItem(
                source_type=source_type,
                summary_text=_resolve_source_refs(summary_text, source_bank),
                item_count=len(items),
            )],
        }

    def summarize_github_releases(self, state: AgentState) -> dict:
        # README changes were ingested but had no graph summarizer, so they
        # disappeared from the digest. Keep them with release notes here.
        return self._summarize(
            state, ("github_release", "github_readme"), "summarize_github_release"
        )

    def summarize_docs(self, state: AgentState) -> dict:
        return self._summarize(state, "docs", "summarize_docs")

    def summarize_research_papers(self, state: AgentState) -> dict:
        return self._summarize(state, "research_paper", "summarize_research_paper")

    def summarize_news(self, state: AgentState) -> dict:
        return self._summarize(state, "news", "summarize_news")

    def summarize_blogs(self, state: AgentState) -> dict:
        return self._summarize(state, "blog", "summarize_blog")
