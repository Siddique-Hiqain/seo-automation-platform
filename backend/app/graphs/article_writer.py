import json
from typing_extensions import TypedDict
from dataclasses import dataclass
from sqlalchemy.orm import Session
from langgraph.graph import (
    StateGraph,
    START,
    END,
)
from app.providers.llm.base import LLMProvider
from sqlalchemy import select
from app.models.topic import Topic
from app.models.keyword_metric import KeywordMetric
from app.models.article import Article
from app.services import article_visuals
from app.services.semantic_search import semantic_search


class ArticleWriterState(TypedDict):
    topic_id: int
    topic: dict
    keywords: list[dict]
    context: list[str]
    link_targets: list[dict]
    article: dict

@dataclass
class ArticleWriterContext:
    db: Session
    llm: LLMProvider


def load_topic(
    state,
    runtime,
):

    topic = runtime.context.db.scalar(
        select(Topic)
        .where(
            Topic.id == state["topic_id"]
        )
    )

    return {
        "topic": {
            "id": topic.id,
            "website_id": topic.website_id,
            "title": topic.title,
            "keyword_ideas": topic.keyword_ideas,
            "business_value": topic.business_value,
            "reasoning": topic.reasoning,
        }
    }

def load_keywords(
    state,
    runtime,
):

    metrics = runtime.context.db.scalars(
        select(KeywordMetric)
        .where(
            KeywordMetric.topic_id ==
            state["topic_id"]
        )
    ).all()

    return {
        "keywords": [
            {
                "keyword": metric.keyword,
                "search_volume": metric.search_volume,
                "cpc": metric.cpc,
                "competition": metric.competition,
            }
            for metric in metrics
        ]
    }

def retrieve_context(
    state,
    runtime,
):

    results = semantic_search(
        db=runtime.context.db,
        website_id=state["topic"]["website_id"],
        query=state["topic"]["title"],
        limit=5,
    )

    context = [
        item["content"]
        for item in results
    ]

    # Build a deduplicated list of real pages the writer
    # may link to. semantic_search already returns the page
    # url + title per hit; keep one entry per URL so the same
    # page isn't offered as a link target multiple times.
    link_targets = []
    seen_urls = set()

    for item in results:
        url = item.get("url")
        if not url or url in seen_urls:
            continue

        seen_urls.add(url)

        link_targets.append(
            {
                "url": url,
                "title": item.get("title") or url,
            }
        )

    return {
        "context": context,
        "link_targets": link_targets,
    }

def generate_article(
    state,
    runtime,
):

    prompt = f"""
Create an SEO optimized article.

Topic:
{state["topic"]}


Target keywords:
{state["keywords"]}


Website context:
{state["context"]}


Internal link targets (real existing pages on this site):
{state["link_targets"]}


Requirements:

- Write a complete long-form article.
- Match the website's services and audience.
- Use the provided keywords naturally.
- Do not mention AI.
- Add internal links ONLY to the URLs listed in "Internal link targets" above.
  Link from natural, descriptive anchor text using Markdown: [anchor](url).
  Only link where it genuinely helps the reader, never force a link, never
  invent a URL, and do not link the same URL more than once. If none of the
  targets fit this article, add no internal links.
- Include:
    - title
    - meta title
    - meta description
    - article content
    - FAQs


Visuals (optional, only when they genuinely help the reader):

- You may add up to 5 visual blocks where they aid understanding. Do NOT force
  them — many good articles need none. Each is ONE of these types:
    - "table": an HTML comparison/spec/pricing table you write yourself in the
      "html" field (use <table><thead><tbody> ... </table>).
    - "chart": numeric data worth charting. Provide "chart" with "type"
      (bar|line|pie|doughnut), "title", "labels" (array), and "datasets"
      (array of {{"label","data"}}). Only use real, article-relevant numbers.
    - "image": a relevant stock photo. Provide a short "prompt" (a plain search
      phrase describing the subject) and "alt" text.
- For every visual block, put a placeholder [[visual:ID]] on its own line in the
  content exactly where it belongs, where ID matches the block's "id".


Return ONLY JSON.

Format:

{{
"title":"",
"meta_title":"",
"meta_description":"",
"content":"",
"faq":[],
"visuals":[]
}}

"""

    answer = runtime.context.llm.generate(
        "You are an expert SEO content writer.",
        prompt,
    )

    article = json.loads(
        answer
    )

    return {
        "article": article
    }

def render_visuals(
    state,
    runtime,
):

    article = state["article"]

    article["content"] = article_visuals.render_visuals(
        article.get("content", ""),
        article.get("visuals"),
    )

    return {
        "article": article
    }

def save_article(
    state,
    runtime,
):

    article_data = state["article"]

    db = runtime.context.db

    article = Article(
        website_id=state["topic"]["website_id"],
        topic_id=state["topic"]["id"],
        title=article_data["title"],
        meta_title=article_data["meta_title"],
        meta_description=article_data["meta_description"],
        content=article_data["content"],
        faq=article_data.get(
            "faq"
        ),
        status="draft",
    )

    db.add(article)
    db.commit()
    db.refresh(article)


    return {
        "article": {
            **article_data,
            "id": article.id
        }
    }


builder = StateGraph(
    ArticleWriterState,
    context_schema=ArticleWriterContext,
)

builder.add_node(
    "load_topic",
    load_topic,
)

builder.add_node(
    "load_keywords",
    load_keywords,
)

builder.add_node(
    "retrieve_context",
    retrieve_context,
)

builder.add_node(
    "generate_article",
    generate_article,
)

builder.add_node(
    "render_visuals",
    render_visuals,
)

builder.add_node(
    "save_article",
    save_article,
)

builder.add_edge(
    START,
    "load_topic",
)

builder.add_edge(
    "load_topic",
    "load_keywords",
)

builder.add_edge(
    "load_keywords",
    "retrieve_context",
)

builder.add_edge(
    "retrieve_context",
    "generate_article",
)

builder.add_edge(
    "generate_article",
    "render_visuals",
)

builder.add_edge(
    "render_visuals",
    "save_article",
)

builder.add_edge(
    "save_article",
    END,
)

article_writer_graph = builder.compile()