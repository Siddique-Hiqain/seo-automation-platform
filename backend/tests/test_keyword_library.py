import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.api import keywords as keywords_api
from app.db.base import Base
from app.graphs.article_writer import load_keywords
from app.graphs.topic_scoring import save_scores, score_from_metric
from app.models.keyword import (
    ROLE_PRIMARY,
    ROLE_SECONDARY,
    SOURCE_AI,
    SOURCE_UPLOADED,
    Keyword,
    TopicKeyword,
)
from app.models.keyword_metric import KeywordMetric
from app.models.topic import Topic
from app.models.website import Website
# Imported so every table is registered for create_all and the foreign keys resolve.
from app.models.article import Article  # noqa: F401
from app.models.content_chunk import ContentChunk  # noqa: F401
from app.models.website_page import WebsitePage  # noqa: F401
from app.models.website_profile import WebsiteProfile  # noqa: F401
from app.models.wordpress_integration import WordPressIntegration  # noqa: F401
from app.schemas.keyword import (
    KeywordFetchMetricsRequest,
    KeywordIdsRequest,
    KeywordUploadRequest,
    TopicKeywordsRequest,
)
from app.services import keyword_library


@compiles(LONGTEXT, "sqlite")
def compile_longtext_for_sqlite(_type, _compiler, **_kwargs):
    return "TEXT"


class ParseKeywordTextTests(unittest.TestCase):
    def test_one_per_line_and_blank_lines(self):
        kws, skipped = keyword_library.parse_keyword_text("seo tips\n\n  local seo  \n")
        self.assertEqual(kws, ["seo tips", "local seo"])
        self.assertEqual(skipped, 0)

    def test_csv_uses_first_column_and_drops_header(self):
        text = "Keyword,Volume\nseo tips,1000\n\"web design, cheap\",50\n"
        kws, _ = keyword_library.parse_keyword_text(text)
        self.assertEqual(kws, ["seo tips", "web design, cheap"])

    def test_single_comma_separated_line(self):
        kws, _ = keyword_library.parse_keyword_text("seo tips, local seo ,web design")
        self.assertEqual(kws, ["seo tips", "local seo", "web design"])

    def test_bom_and_empty_input(self):
        self.assertEqual(keyword_library.parse_keyword_text("﻿keywords\nseo\n")[0], ["seo"])
        self.assertEqual(keyword_library.parse_keyword_text("   \n"), ([], 0))

    def test_overlong_entries_are_skipped_and_counted(self):
        kws, skipped = keyword_library.parse_keyword_text("ok\n" + "x" * 300)
        self.assertEqual(kws, ["ok"])
        self.assertEqual(skipped, 1)


class KeywordLibraryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.site = Website(url="https://example.com/", status="crawled")
        self.other = Website(url="https://other.example/", status="crawled")
        self.db.add_all([self.site, self.other])
        self.db.flush()
        self.topic = Topic(
            website_id=self.site.id,
            title="Copywriting",
            keyword_ideas=["Web Copywriting Tips", "content creation"],
            search_intent="informational",
        )
        self.db.add(self.topic)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def upload(self, text, website_id=None):
        return keywords_api.upload_keywords(
            website_id or self.site.id, KeywordUploadRequest(text=text), self.db
        )

    def test_upload_dedupes_case_and_whitespace(self):
        result = self.upload("SEO tips\nseo  tips\nlocal seo")
        self.assertEqual((result.added, result.duplicates), (2, 1))
        rows = self.db.scalars(select(Keyword)).all()
        self.assertEqual({r.source for r in rows}, {SOURCE_UPLOADED})

    def test_reupload_adds_nothing_new(self):
        self.upload("seo tips")
        result = self.upload("SEO Tips")
        self.assertEqual((result.added, result.duplicates), (0, 1))

    def test_empty_upload_is_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            self.upload("  \n ")
        self.assertEqual(ctx.exception.status_code, 422)

    def test_same_keyword_allowed_on_different_websites(self):
        self.upload("seo tips")
        self.upload("seo tips", website_id=self.other.id)
        self.assertEqual(len(self.db.scalars(select(Keyword)).all()), 2)

    def test_listing_syncs_ai_keywords_with_existing_metrics(self):
        self.db.add(
            KeywordMetric(topic_id=self.topic.id, keyword="web copywriting tips", search_volume=900, cpc=2.5, competition="LOW")
        )
        self.db.commit()

        library = keywords_api.list_keywords(self.site.id, self.db)
        by_name = {k.keyword: k for k in library.keywords}

        self.assertEqual(set(by_name), {"Web Copywriting Tips", "content creation"})
        self.assertEqual(by_name["Web Copywriting Tips"].source, SOURCE_AI)
        self.assertEqual(by_name["Web Copywriting Tips"].search_volume, 900)
        self.assertTrue(by_name["Web Copywriting Tips"].has_metrics)
        self.assertFalse(by_name["content creation"].has_metrics)

        # Listing again must not duplicate anything.
        again = keywords_api.list_keywords(self.site.id, self.db)
        self.assertEqual(len(again.keywords), 2)

    def test_used_in_counts_ai_ideas_and_assignments_once_per_topic(self):
        self.upload("brand new keyword")
        library = keywords_api.list_keywords(self.site.id, self.db)
        used = {k.keyword: k.used_in for k in library.keywords}
        # An AI idea on the topic counts as used by that topic.
        self.assertEqual(used["Web Copywriting Tips"], 1)
        self.assertEqual(used["brand new keyword"], 0)

        ids = {k.normalized: k.id for k in self.db.scalars(select(Keyword)).all()}
        # Assigning an AI idea to the same topic must not count the topic twice.
        self.assign(ids["web copywriting tips"], [ids["brand new keyword"]])
        library = keywords_api.list_keywords(self.site.id, self.db)
        used = {k.keyword: k.used_in for k in library.keywords}
        self.assertEqual(used["Web Copywriting Tips"], 1)
        self.assertEqual(used["brand new keyword"], 1)
        self.assertEqual(used["content creation"], 1)

    def test_focus_keyword_prefers_primary_then_first_ai_idea(self):
        self.assertEqual(keyword_library.focus_keyword_for_topic(None), "")
        # Nothing assigned: the first AI idea, exactly as before.
        self.assertEqual(keyword_library.focus_keyword_for_topic(self.topic), "Web Copywriting Tips")

        self.upload("our chosen primary\nsome secondary")
        ids = {k.normalized: k.id for k in self.db.scalars(select(Keyword)).all()}
        self.assign(ids["some secondary"], [])
        self.db.refresh(self.topic)
        self.assertEqual(keyword_library.focus_keyword_for_topic(self.topic), "some secondary")

        self.assign(ids["our chosen primary"], [ids["some secondary"]])
        self.db.refresh(self.topic)
        self.assertEqual(keyword_library.focus_keyword_for_topic(self.topic), "our chosen primary")

        # Only secondary keywords assigned: no primary, so fall back to the AI idea.
        self.assign(None, [ids["some secondary"]])
        self.db.refresh(self.topic)
        self.assertEqual(keyword_library.focus_keyword_for_topic(self.topic), "Web Copywriting Tips")

    def test_wordpress_receives_the_primary_keyword_as_focus_keyword(self):
        from app.services.wordpress import build_wordpress_payload

        self.upload("our chosen primary")
        kid = self.db.scalar(select(Keyword).where(Keyword.normalized == "our chosen primary")).id
        integration = SimpleNamespace(id=1, shared_secret_encrypted="x", seo_plugin="yoast")

        def payload():
            self.db.refresh(self.topic)
            article = SimpleNamespace(
                id=5, title="T", content="Body", faq=None, slug=None,
                meta_title="MT", meta_description="MD", topic=self.topic,
            )
            return build_wordpress_payload(article, "draft", integration)

        self.assertEqual(payload()["yoast_meta"]["yoast_wpseo_focuskw"], "Web Copywriting Tips")
        self.assign(kid, [])
        self.assertEqual(payload()["yoast_meta"]["yoast_wpseo_focuskw"], "our chosen primary")

    def test_deleting_a_topic_removes_its_keyword_assignments(self):
        self.upload("a one")
        kid = self.db.scalar(select(Keyword)).id
        self.assign(kid, [])
        self.db.delete(self.topic)
        self.db.commit()
        self.assertEqual(self.db.scalars(select(TopicKeyword)).all(), [])
        self.assertIsNotNone(self.db.get(Keyword, kid))  # the library keeps the keyword

    # ---- priority score follows the primary keyword ----

    def _give_topic_ai_score(self):
        """Gives the topic the score the full scoring run would have: volume 20, CPC 0, LOW."""
        self.topic.business_value = "High"
        self.db.add(KeywordMetric(topic_id=self.topic.id, keyword="content creation",
                                  search_volume=20, cpc=0.0, competition="LOW"))
        ai_score = score_from_metric({"search_volume": 20, "cpc": 0.0, "competition": "LOW"}, "High")
        self.topic.priority_score = ai_score
        self.db.commit()
        return ai_score

    def _primary_with_metrics(self, text, volume, cpc, competition):
        self.upload(text)
        row = self.db.scalar(select(Keyword).where(Keyword.normalized == text.lower()))
        row.search_volume, row.cpc, row.competition = volume, cpc, competition
        row.metrics_fetched_at = row.created_at
        self.db.commit()
        return row.id

    def test_primary_with_metrics_rescores_the_topic(self):
        ai_score = self._give_topic_ai_score()
        kid = self._primary_with_metrics("big keyword", 12000, 11.0, "LOW")
        self.assign(kid, [])
        self.db.refresh(self.topic)

        expected = score_from_metric({"search_volume": 12000, "cpc": 11.0, "competition": "LOW"}, "High")
        self.assertGreater(expected, ai_score)
        self.assertEqual(self.topic.priority_score, expected)
        self.assertEqual(self.topic.priority_level, "High")
        self.assertEqual(self.topic.score_keyword, "big keyword")

    def test_primary_without_metrics_leaves_the_score_alone(self):
        ai_score = self._give_topic_ai_score()
        self.upload("fresh keyword")
        kid = self.db.scalar(select(Keyword).where(Keyword.normalized == "fresh keyword")).id
        self.assign(kid, [])
        self.db.refresh(self.topic)
        self.assertEqual(self.topic.priority_score, ai_score)
        self.assertIsNone(self.topic.score_keyword)

    def test_fetching_metrics_for_a_primary_rescores_its_topic(self):
        self._give_topic_ai_score()
        self.upload("fresh keyword")
        kid = self.db.scalar(select(Keyword).where(Keyword.normalized == "fresh keyword")).id
        self.assign(kid, [])

        results = [{"keyword": "fresh keyword", "search_volume": 5000, "cpc": 4.0, "competition": "LOW"}]
        with patch.object(keywords_api, "DataForSEOClient") as client:
            client.return_value.search_keywords.return_value = results
            keywords_api.fetch_keyword_metrics(self.site.id, KeywordFetchMetricsRequest(ids=[kid]), self.db)

        self.db.refresh(self.topic)
        self.assertEqual(self.topic.score_keyword, "fresh keyword")
        self.assertEqual(
            self.topic.priority_score,
            score_from_metric({"search_volume": 5000, "cpc": 4.0, "competition": "LOW"}, "High"),
        )

    def test_removing_the_primary_goes_back_to_the_ai_score(self):
        ai_score = self._give_topic_ai_score()
        kid = self._primary_with_metrics("big keyword", 12000, 11.0, "LOW")
        self.assign(kid, [])
        self.assertNotEqual(self.topic.priority_score, ai_score)

        self.assign(None, [])
        self.db.refresh(self.topic)
        self.assertEqual(self.topic.priority_score, ai_score)
        self.assertIsNone(self.topic.score_keyword)

    def test_deleting_the_primary_keyword_goes_back_to_the_ai_score(self):
        ai_score = self._give_topic_ai_score()
        kid = self._primary_with_metrics("big keyword", 12000, 11.0, "LOW")
        self.assign(kid, [])

        keywords_api.delete_keywords(self.site.id, KeywordIdsRequest(ids=[kid]), self.db)
        self.db.refresh(self.topic)
        self.assertEqual(self.topic.priority_score, ai_score)
        self.assertIsNone(self.topic.score_keyword)

    def test_a_written_topic_keeps_its_score(self):
        ai_score = self._give_topic_ai_score()
        self.db.add(Article(website_id=self.site.id, topic_id=self.topic.id, title="T",
                            meta_title="m", meta_description="d", content="c", status="draft"))
        self.db.commit()
        kid = self._primary_with_metrics("big keyword", 12000, 11.0, "LOW")
        self.assign(kid, [])
        self.db.refresh(self.topic)
        self.assertEqual(self.topic.priority_score, ai_score)
        self.assertIsNone(self.topic.score_keyword)

    def test_full_scoring_run_does_not_overwrite_a_primary_based_score(self):
        self._give_topic_ai_score()
        kid = self._primary_with_metrics("big keyword", 12000, 11.0, "LOW")
        self.assign(kid, [])
        self.db.refresh(self.topic)
        chosen = self.topic.priority_score

        runtime = SimpleNamespace(context=SimpleNamespace(db=self.db))
        save_scores({"scores": [{"topic_id": self.topic.id, "score": 1.0}]}, runtime)
        self.db.refresh(self.topic)
        self.assertEqual(self.topic.priority_score, chosen)

    def test_uploading_an_ai_keyword_claims_it_for_the_seo_team(self):
        keywords_api.list_keywords(self.site.id, self.db)  # sync AI keywords
        result = self.upload("Content Creation")
        self.assertEqual((result.added, result.claimed), (0, 1))
        row = self.db.scalar(select(Keyword).where(Keyword.normalized == "content creation"))
        self.assertEqual(row.source, SOURCE_UPLOADED)

    def test_fetch_metrics_only_requests_missing_and_stamps_all(self):
        self.upload("seo tips\nlocal seo\nno data kw")
        done = self.db.scalar(select(Keyword).where(Keyword.normalized == "seo tips"))
        done.metrics_fetched_at = done.created_at  # already fetched earlier
        self.db.commit()

        fake_results = [
            {"keyword": "local seo", "search_volume": 1200, "cpc": 4.0, "competition": "MEDIUM"},
        ]
        with patch.object(keywords_api, "DataForSEOClient") as client:
            client.return_value.search_keywords.return_value = fake_results
            response = keywords_api.fetch_keyword_metrics(
                self.site.id, KeywordFetchMetricsRequest(), self.db
            )

        requested = client.return_value.search_keywords.call_args[0][0]
        self.assertEqual(sorted(requested), ["local seo", "no data kw"])
        self.assertEqual((response.requested, response.with_data, response.remaining), (2, 1, 0))

        local = self.db.scalar(select(Keyword).where(Keyword.normalized == "local seo"))
        self.assertEqual((local.search_volume, local.cpc, local.competition), (1200, 4.0, "MEDIUM"))
        nodata = self.db.scalar(select(Keyword).where(Keyword.normalized == "no data kw"))
        self.assertIsNotNone(nodata.metrics_fetched_at)  # not billed again
        self.assertIsNone(nodata.search_volume)

        # Nothing left to fetch: DataForSEO must not be called a second time.
        with patch.object(keywords_api, "DataForSEOClient") as client:
            again = keywords_api.fetch_keyword_metrics(
                self.site.id, KeywordFetchMetricsRequest(), self.db
            )
            client.assert_not_called()
        self.assertEqual(again.requested, 0)

    def test_fetch_metrics_failure_surfaces_as_502_and_keeps_rows_unfetched(self):
        self.upload("seo tips")
        with patch.object(keywords_api, "DataForSEOClient") as client:
            client.return_value.search_keywords.side_effect = RuntimeError("boom")
            with self.assertRaises(HTTPException) as ctx:
                keywords_api.fetch_keyword_metrics(self.site.id, KeywordFetchMetricsRequest(), self.db)
        self.assertEqual(ctx.exception.status_code, 502)
        row = self.db.scalar(select(Keyword))
        self.assertIsNone(row.metrics_fetched_at)

    def assign(self, primary, secondary):
        return keywords_api.set_topic_keywords(
            self.topic.id,
            TopicKeywordsRequest(primary_id=primary, secondary_ids=secondary),
            self.db,
        )

    def test_assign_primary_and_secondary_then_replace(self):
        self.upload("a one\nb two\nc three")
        ids = {k.normalized: k.id for k in self.db.scalars(select(Keyword)).all()}

        result = self.assign(ids["a one"], [ids["b two"], ids["c three"]])
        self.assertEqual(result.primary.keyword, "a one")
        self.assertEqual([k.keyword for k in result.secondary], ["b two", "c three"])

        result = self.assign(ids["c three"], [])
        self.assertEqual(result.primary.keyword, "c three")
        self.assertEqual(result.secondary, [])
        self.assertEqual(len(self.db.scalars(select(TopicKeyword)).all()), 1)

    def test_assign_rejects_same_keyword_as_primary_and_secondary(self):
        self.upload("a one")
        kid = self.db.scalar(select(Keyword)).id
        with self.assertRaises(HTTPException) as ctx:
            self.assign(kid, [kid])
        self.assertEqual(ctx.exception.status_code, 422)

    def test_assign_rejects_keywords_from_another_website(self):
        self.upload("foreign", website_id=self.other.id)
        foreign = self.db.scalar(select(Keyword).where(Keyword.website_id == self.other.id))
        with self.assertRaises(HTTPException) as ctx:
            self.assign(foreign.id, [])
        self.assertEqual(ctx.exception.status_code, 422)

    def test_deleting_a_keyword_removes_its_assignments(self):
        self.upload("a one\nb two")
        ids = {k.normalized: k.id for k in self.db.scalars(select(Keyword)).all()}
        self.assign(ids["a one"], [ids["b two"]])

        keywords_api.delete_keywords(self.site.id, KeywordIdsRequest(ids=[ids["a one"]]), self.db)

        result = keywords_api.get_topic_keywords(self.topic.id, self.db)
        self.assertIsNone(result.primary)
        self.assertEqual([k.keyword for k in result.secondary], ["b two"])

    def test_delete_ignores_keywords_of_other_websites(self):
        self.upload("foreign", website_id=self.other.id)
        foreign = self.db.scalar(select(Keyword).where(Keyword.website_id == self.other.id))
        result = keywords_api.delete_keywords(self.site.id, KeywordIdsRequest(ids=[foreign.id]), self.db)
        self.assertEqual(result["deleted"], 0)
        self.assertIsNotNone(self.db.get(Keyword, foreign.id))

    def test_writer_uses_assigned_keywords_primary_first(self):
        self.upload("a one\nb two")
        ids = {k.normalized: k.id for k in self.db.scalars(select(Keyword)).all()}
        self.assign(ids["b two"], [ids["a one"]])

        runtime = SimpleNamespace(context=SimpleNamespace(db=self.db))
        out = load_keywords({"topic_id": self.topic.id}, runtime)

        self.assertEqual([(k["keyword"], k["role"]) for k in out["keywords"]],
                         [("b two", ROLE_PRIMARY), ("a one", ROLE_SECONDARY)])

    def test_writer_falls_back_to_topic_metrics_when_nothing_assigned(self):
        self.db.add(KeywordMetric(topic_id=self.topic.id, keyword="content creation", search_volume=10))
        self.db.commit()
        runtime = SimpleNamespace(context=SimpleNamespace(db=self.db))
        out = load_keywords({"topic_id": self.topic.id}, runtime)
        self.assertEqual([k["keyword"] for k in out["keywords"]], ["content creation"])
        self.assertNotIn("role", out["keywords"][0])


if __name__ == "__main__":
    unittest.main()
