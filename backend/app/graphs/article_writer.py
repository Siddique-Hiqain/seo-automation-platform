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
from app.models.keyword import ROLE_PRIMARY, TopicKeyword
from app.models.article import Article
from app.services import article_visuals
from app.services.semantic_search import semantic_search


class ArticleWriterState(TypedDict):
    topic_id: int
    topic: dict
    keywords: list[dict]
    context: list[str]
    link_targets: list[dict]
    word_count: int | None
    article: dict
    # Set when rewriting: the saved article to overwrite instead of adding a new one.
    article_id: int | None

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

    # Keywords the SEO team assigned to this topic take priority. They carry a
    # role (primary / secondary) that the prompt below explains to the writer.
    assigned = runtime.context.db.scalars(
        select(TopicKeyword)
        .where(TopicKeyword.topic_id == state["topic_id"])
        .order_by(TopicKeyword.id)
    ).all()

    if assigned:
        return {
            "keywords": [
                {
                    "keyword": link.keyword.keyword,
                    "role": link.role,
                    "search_volume": link.keyword.search_volume,
                    "cpc": link.keyword.cpc,
                    "competition": link.keyword.competition,
                }
                for link in sorted(
                    assigned,
                    key=lambda l: 0 if l.role == ROLE_PRIMARY else 1,
                )
            ]
        }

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

    word_count = state.get("word_count")

    if word_count:
        length_rule = (
            f"- The article body (the \"content\" field, excluding FAQs) must be "
            f"about {word_count} words long: no fewer than "
            f"{round(word_count * 0.9)} and no more than "
            f"{round(word_count * 1.1)} words. Plan the number of sections "
            f"so the length lands in that range."
        )
    else:
        length_rule = "- Write a complete long-form article."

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

{length_rule}
- Match the website's services and audience.
- Use the provided keywords naturally.
- If a keyword has a "role": the "primary" keyword is the article's main focus.
  Put it in the title, the meta title, the meta description, the first
  paragraph and at least one H2 heading. Each "secondary" keyword is a
  supporting term: work every one into the body at least once, ideally in a
  heading or FAQ. Never repeat any keyword so often that it reads as stuffing.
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
  them — many good articles need none. Each is ONE of these types. Never add
  photos or stock images to the article:
    - "table": an HTML comparison/spec/pricing table you write yourself in the
      "html" field (use <table><thead><tbody> ... </table>).
    - "chart": numeric data worth charting. Provide "chart" with "type"
      (bar|line|pie|doughnut), "title", "labels" (array), and "datasets"
      (array of {{"label","data"}}). Only use real, article-relevant numbers.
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

    existing_id = state.get("article_id")
    if existing_id:
        # Rewrite: replace the text in place. The id, WordPress post, status,
        # schedule, slug and featured image stay, so a republish updates the
        # same live post.
        article = db.get(Article, existing_id)
        if article is None:
            raise ValueError("The article to rewrite no longer exists.")
        article.title = article_data["title"]
        article.meta_title = article_data["meta_title"]
        article.meta_description = article_data["meta_description"]
        article.content = article_data["content"]
        article.faq = article_data.get("faq")
        db.commit()
        db.refresh(article)
        return {"article": {**article_data, "id": article.id}}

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