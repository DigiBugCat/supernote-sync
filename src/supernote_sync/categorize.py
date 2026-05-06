"""Send rendered page images to Claude; get back transcribed markdown + sort metadata."""
import base64
import json
from dataclasses import dataclass
from pathlib import Path

from anthropic import Anthropic

CATEGORIES = ["Projects", "Journal", "Meetings", "Reference"]

SYSTEM_PROMPT = f"""You are sorting handwritten notes from a Supernote scratchpad into an Obsidian vault.

For the supplied page images, you must:
1. Transcribe the handwritten content faithfully into clean markdown. Preserve lists, headings, and rough structure. Don't editorialize.
2. Pick exactly one top-level category from: {", ".join(CATEGORIES)}.
3. Suggest a sub-folder *within* that category (e.g. "cassandra-stack" under Projects, or "2026-05" under Journal). Use null if none fits.
4. Suggest a short kebab-case filename (no extension) based on the content.
5. Extract any obvious tags as a list of plain strings (no leading #).

Respond ONLY with valid JSON matching this exact schema, no prose, no code fences:
{{
  "category": "Projects|Journal|Meetings|Reference",
  "subfolder": "string or null",
  "filename": "kebab-case-string",
  "title": "Human Readable Title",
  "tags": ["tag1", "tag2"],
  "markdown": "full transcribed content as markdown"
}}
"""


@dataclass
class Categorized:
    category: str
    subfolder: str | None
    filename: str
    title: str
    tags: list[str]
    markdown: str


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:]
        text = text.rsplit("```", 1)[0]
    return text.strip()


def categorize(api_key: str, page_images: list[Path]) -> Categorized:
    client = Anthropic(api_key=api_key)
    content: list[dict] = []
    for img in page_images:
        b64 = base64.standard_b64encode(img.read_bytes()).decode("ascii")
        content.append(
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/png", "data": b64},
            }
        )
    content.append(
        {
            "type": "text",
            "text": "Transcribe and categorize these note pages. Respond with JSON only.",
        }
    )

    msg = client.messages.create(
        model="claude-opus-4-7",
        max_tokens=4096,
        system=[
            {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
        ],
        messages=[{"role": "user", "content": content}],
    )

    raw = msg.content[0].text
    data = json.loads(_strip_fences(raw))
    return Categorized(
        category=data["category"],
        subfolder=data.get("subfolder"),
        filename=data["filename"],
        title=data["title"],
        tags=data.get("tags", []),
        markdown=data["markdown"],
    )
