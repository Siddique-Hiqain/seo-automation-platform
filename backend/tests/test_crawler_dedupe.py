import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.api.websites import crawl_entire_website
from app.db.base import Base
from app.models.article import Article  # noqa: F401 (registers tables for create_all)
from app.models.content_chunk import ContentChunk  # noqa: F401
from app.models.keyword_metric import KeywordMetric  # noqa: F401
from app.models.topic import Topic  # noqa: F401
from app.models.website import Website
from app.models.website_page import WebsitePage
from app.models.website_profile import WebsiteProfile  # noqa: F401
from app.models.wordpress_integration import WordPressIntegration  # noqa: F401
from app.services.crawler import CrawledPage, crawl_website


@compiles(LONGTEXT, "sqlite")
def compile_longtext_for_sqlite(_type, _compiler, **_kwargs):
    return "TEXT"


def page(url, links=()):
    return CrawledPage(url=url, title="T", status_code=200, content="Body", links=list(links))


# What ezestimater.com does: the bare domain and the www homepage both end up at
# https://www.ezestimater.com/, and the homepage links to itself both ways.
REDIRECTS = {
    "https://ezestimater.com/": page(
        "https://www.ezestimater.com/",
        ["https://www.ezestimater.com/", "https://www.ezestimater.com/about", "https://www.ezestimater.com/home"],
    ),
    "https://www.ezestimater.com/": page("https://www.ezestimater.com/"),
    "https://www.ezestimater.com/home": page("https://www.ezestimater.com/"),
    "https://www.ezestimater.com/about": page("https://www.ezestimater.com/about"),
}


def fake_crawl_page(url, _client):
    return REDIRECTS[url]


class CrawlerDedupeTests(unittest.TestCase):
    def test_pages_that_redirect_to_the_same_url_are_kept_once(self):
        with patch("app.services.crawler.crawl_page", side_effect=fake_crawl_page):
            pages, failed = crawl_website("https://ezestimater.com/", max_pages=10)

        self.assertEqual([p.url for p in pages], ["https://www.ezestimater.com/", "https://www.ezestimater.com/about"])
        self.assertEqual(failed, [])

    def test_crawl_endpoint_saves_duplicate_urls_once(self):
        engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(engine)
        db = Session(engine, autoflush=False)  # same as the app's SessionLocal
        website = Website(url="https://ezestimater.com/", status="pending")
        db.add(website)
        db.commit()

        duplicates = [page("https://www.ezestimater.com/"), page("https://WWW.ezestimater.com/"), page("https://www.ezestimater.com/about")]
        with patch("app.api.websites.crawl_website", return_value=(duplicates, [])):
            result = crawl_entire_website(website.id, 10, db)

        self.assertEqual(result.pages_crawled, 2)
        saved = db.scalars(select(WebsitePage.url).where(WebsitePage.website_id == website.id)).all()
        self.assertEqual(sorted(saved), ["https://www.ezestimater.com/", "https://www.ezestimater.com/about"])

        # Retry setup: crawling again updates the saved rows instead of inserting.
        again = [page("https://www.ezestimater.com/"), page("https://www.ezestimater.com/about")]
        again[0].content = "Updated body"
        with patch("app.api.websites.crawl_website", return_value=(again, [])):
            crawl_entire_website(website.id, 10, db)

        rows = db.scalars(select(WebsitePage).where(WebsitePage.website_id == website.id)).all()
        self.assertEqual(len(rows), 2)
        self.assertIn("Updated body", [r.content for r in rows])
        self.assertEqual(db.get(Website, website.id).status, "crawled")
        db.close()
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
