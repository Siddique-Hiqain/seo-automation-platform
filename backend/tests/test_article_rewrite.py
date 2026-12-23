import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.api.articles import rewrite_article
from app.db.base import Base
from app.graphs.article_writer import save_article
from app.models.article import Article
from app.models.content_chunk import ContentChunk  # noqa: F401 (registers tables for create_all)
from app.models.keyword_metric import KeywordMetric  # noqa: F401
from app.models.topic import Topic
from app.models.website import Website
from app.models.website_page import WebsitePage  # noqa: F401
from app.models.website_profile import WebsiteProfile  # noqa: F401
from app.models.wordpress_integration import WordPressIntegration  # noqa: F401
from app.schemas.article import ArticleWriteRequest


@compiles(LONGTEXT, "sqlite")
def compile_longtext_for_sqlite(_type, _compiler, **_kwargs):
    return "TEXT"


NEW_TEXT = {
    "title": "New title",
    "meta_title": "New meta",
    "meta_description": "New description",
    "content": "<p>New body</p>",
    "faq": [{"question": "New?", "answer": "Yes."}],
}


class ArticleRewriteTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        website = Website(url="https://example.com/", status="crawled")
        self.db.add(website)
        self.db.flush()
        topic = Topic(website_id=website.id, title="A topic", keyword_ideas=[], search_intent="informational")
        self.db.add(topic)
        self.db.flush()
        self.topic = topic
        self.article = Article(
            website_id=website.id,
            topic_id=topic.id,
            title="Old title",
            meta_title="Old meta",
            meta_description="Old description",
            content="<p>Old body</p>",
            faq=[],
            status="published",
            slug="old-slug",
            wp_post_id=42,
            wp_link="https://example.com/old-slug/",
            featured_image_url="/api/media/featured/a.png",
        )
        self.db.add(self.article)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _runtime(self):
        return SimpleNamespace(context=SimpleNamespace(db=self.db))

    def _state(self, article_id=None):
        return {
            "topic": {"id": self.topic.id, "website_id": self.topic.website_id},
            "article": dict(NEW_TEXT),
            "article_id": article_id,
        }

    def test_rewrite_overwrites_text_and_keeps_publishing_fields(self):
        result = save_article(self._state(self.article.id), self._runtime())

        self.assertEqual(result["article"]["id"], self.article.id)
        self.assertEqual(len(self.db.scalars(select(Article)).all()), 1)

        self.db.refresh(self.article)
        self.assertEqual(self.article.title, "New title")
        self.assertEqual(self.article.content, "<p>New body</p>")
        self.assertEqual(self.article.faq, [{"question": "New?", "answer": "Yes."}])
        self.assertEqual(self.article.status, "published")
        self.assertEqual(self.article.slug, "old-slug")
        self.assertEqual(self.article.wp_post_id, 42)
        self.assertEqual(self.article.featured_image_url, "/api/media/featured/a.png")

    def test_first_write_still_adds_a_new_article(self):
        save_article(self._state(), self._runtime())
        self.assertEqual(len(self.db.scalars(select(Article)).all()), 2)

    def test_endpoint_passes_article_id_and_word_count(self):
        with patch("app.api.articles.article_writer_graph") as graph, patch("app.api.articles.SelfHostedLLMProvider"):
            rewrite_article(self.article.id, ArticleWriteRequest(word_count=1200), self.db)

        state = graph.invoke.call_args.args[0]
        self.assertEqual(state["article_id"], self.article.id)
        self.assertEqual(state["topic_id"], self.topic.id)
        self.assertEqual(state["word_count"], 1200)

    def test_endpoint_reports_writer_failure_and_keeps_old_text(self):
        with patch("app.api.articles.article_writer_graph") as graph, patch("app.api.articles.SelfHostedLLMProvider"):
            graph.invoke.side_effect = RuntimeError("model unreachable")
            with self.assertRaises(HTTPException) as ctx:
                rewrite_article(self.article.id, None, self.db)

        self.assertEqual(ctx.exception.status_code, 500)
        self.assertIn("model unreachable", ctx.exception.detail)
        self.db.refresh(self.article)
        self.assertEqual(self.article.title, "Old title")

    def test_endpoint_404_for_missing_article(self):
        with self.assertRaises(HTTPException) as ctx:
            rewrite_article(9999, None, self.db)
        self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
