from typing_extensions import TypedDict
from dataclasses import dataclass
from sqlalchemy.orm import Session
from app.providers.llm.base import LLMProvider
from app.models.topic import Topic
from app.models.keyword_metric import KeywordMetric
from sqlalchemy import select
from langgraph.graph import (
    StateGraph,
    START,
    END,
)



class TopicScoringState(TypedDict):
    website_id: int
    topics: list[dict]
    metrics: list[dict]
    scores: list[dict]

@dataclass
class TopicScoringContext:
    db: Session


def load_topics(
    state,
    runtime
):

    db = runtime.context.db


    topics = db.query(Topic).filter(
        Topic.website_id ==
        state["website_id"]
    ).all()


    return {
        "topics": [
            {
                "id":t.id,
                "business_value":t.business_value,
                "title":t.title
            }
            for t in topics
        ]
    }

def load_metrics(
    state,
    runtime,
):

    db = runtime.context.db

    metrics = db.scalars(
        select(KeywordMetric)
        .join(Topic)
        .where(
            Topic.website_id ==
            state["website_id"]
        )
    ).all()

    return {
        "metrics": [
            {
                "topic_id": metric.topic_id,

                "keyword": metric.keyword,

                "search_volume":
                    metric.search_volume or 0,

                "cpc":
                    metric.cpc or 0,

                "competition":
                    metric.competition,
            }

            for metric in metrics
        ]
    }

def calculate_scores(
    state,
    runtime,
):

    scores = []

    for topic in state["topics"]:
        topic_metrics = [
            metric
            for metric in state["metrics"]
            if metric["topic_id"] == topic["id"]
        ]

        if not topic_metrics:
            continue


        best_metric = max(
            topic_metrics,
            key=lambda x: x["search_volume"]
        )

        scores.append(
            {
                "topic_id": topic["id"],

                "score": score_from_metric(
                    best_metric,
                    topic["business_value"],
                )
            }
        )


    return {
        "scores": scores
    }

def score_from_metric(metric, business_value):
    """The priority score for one keyword's metrics plus the topic's business value.

    Shared by the full scoring run and by rescoring a single topic from the
    primary keyword the SEO team chose, so both always use the same formula.
    """
    volume_score = calculate_volume_score(
        metric.get("search_volume") or 0
    )

    cpc_score = calculate_cpc_score(
        metric.get("cpc") or 0
    )

    competition_score = calculate_competition_score(
        metric.get("competition")
    )

    business_score = calculate_business_score(
        business_value
    )

    final_score = (
        volume_score * 0.4
        +
        cpc_score * 0.2
        +
        competition_score * 0.2
        +
        business_score * 0.2
    )

    return round(
        final_score,
        2
    )


def priority_level_for(score):
    if score >= 80:
        return "High"
    if score >= 50:
        return "Medium"
    return "Low"


#Calculation functions for individual scores based on given criteria
def calculate_volume_score(volume):
    if volume >= 10000:
        return 100
    if volume >= 1000:
        return 80
    if volume >= 100:
        return 50

    return 20

def calculate_cpc_score(cpc):
    if cpc >= 10:
        return 100
    if cpc >= 3:
        return 70
    return 30

def calculate_competition_score(competition):
    if competition == "LOW":
        return 100
    if competition == "MEDIUM":
        return 60

    return 30

def calculate_business_score(value):
    if value == "High":
        return 100
    if value == "Medium":
        return 60

    return 30
#=========================================

def save_scores(
    state,
    runtime,
):

    db = runtime.context.db

    for item in state["scores"]:

        topic = db.get(
            Topic,
            item["topic_id"]
        )

        # The SEO team picked a primary keyword for this topic and the score
        # already reflects it. Keep it, rather than going back to the AI ideas.
        if topic.score_keyword:
            continue

        topic.priority_score = item["score"]
        topic.priority_level = priority_level_for(item["score"])

    db.commit()


    return {}


builder = StateGraph(
    TopicScoringState,
    context_schema=TopicScoringContext,
)

builder.add_node(
    "load_topics",
    load_topics,
)

builder.add_node(
    "load_metrics",
    load_metrics,
)

builder.add_node(
    "calculate_scores",
    calculate_scores,
)

builder.add_node(
    "save_scores",
    save_scores,
)

builder.add_edge(
    START,
    "load_topics",
)

builder.add_edge(
    "load_topics",
    "load_metrics",
)

builder.add_edge(
    "load_metrics",
    "calculate_scores",
)

builder.add_edge(
    "calculate_scores",
    "save_scores",
)

builder.add_edge(
    "save_scores",
    END,
)

topic_scoring_graph = builder.compile()