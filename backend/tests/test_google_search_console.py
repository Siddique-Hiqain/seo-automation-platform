import unittest
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.base import Base
# Imported so SQLAlchemy can resolve the Article<->Topic mapper relationships.
from app.models.article import Article  # noqa: F401
from app.models.article_search_metric import ArticleSearchMetric  # noqa: F401
from app.models.keyword_metric import KeywordMetric  # noqa: F401
from app.models.topic import Topic  # noqa: F401
from app.models.google_oauth_state import GoogleOAuthState
from app.models.google_search_console_integration import GoogleSearchConsoleIntegration
from app.models.website import Website
from app.services.credential_cipher import get_credential_cipher
from app.services import google_search_console as gsc


@contextmanager
def mocked_google(token_response, sites_response):
    """Route google_search_console's httpx calls to canned responses."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json=token_response)
        if request.url.path.endswith("/webmasters/v3/sites"):
            return httpx.Response(200, json=sites_response)
        return httpx.Response(404, json={})

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def test_client(**kwargs):
        kwargs.pop("transport", None)
        return real_client(transport=transport, **kwargs)

    with patch("app.services.google_search_console.httpx.Client", side_effect=test_client):
        yield


class GoogleSearchConsoleTests(unittest.TestCase):
    def setUp(self):
        self._prev = (
            settings.google_client_id,
            settings.google_client_secret,
            settings.wordpress_credentials_key,
        )
        settings.google_client_id = "client-id"
        settings.google_client_secret = "client-secret"
        settings.wordpress_credentials_key = Fernet.generate_key().decode("ascii")

        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine, tables=[
            Website.__table__,
            GoogleSearchConsoleIntegration.__table__,
            GoogleOAuthState.__table__,
        ])
        self.db = Session(self.engine)
        self.website = Website(url="https://example.com/", status="crawled")
        self.db.add(self.website)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        (
            settings.google_client_id,
            settings.google_client_secret,
            settings.wordpress_credentials_key,
        ) = self._prev

    def _state_from_url(self, url: str) -> str:
        return parse_qs(urlsplit(url).query)["state"][0]

    def test_authorization_url_uses_pkce_offline_and_readonly_scope(self):
        url = gsc.create_authorization_url(self.db, self.website.id, "https://app.example.com/cb")

        self.assertIn("code_challenge=", url)
        self.assertIn("code_challenge_method=S256", url)
        self.assertIn("access_type=offline", url)
        self.assertIn("webmasters.readonly", url)

        state_row = self.db.query(GoogleOAuthState).one()
        self.assertEqual(state_row.state, self._state_from_url(url))
        self.assertTrue(state_row.code_verifier)
        self.assertEqual(state_row.redirect_uri, "https://app.example.com/cb")

    def test_exchange_auto_connects_single_usable_property(self):
        url = gsc.create_authorization_url(self.db, self.website.id, "https://app.example.com/cb")
        state = self._state_from_url(url)

        with mocked_google(
            {"access_token": "at", "refresh_token": "rt", "expires_in": 3600, "scope": gsc.SCOPE},
            {"siteEntry": [{"siteUrl": "sc-domain:example.com", "permissionLevel": "siteOwner"}]},
        ):
            integration = gsc.exchange_code(self.db, state, "auth-code")

        self.assertEqual(integration.status, "connected")
        self.assertEqual(integration.property, "sc-domain:example.com")
        cipher = get_credential_cipher()
        self.assertEqual(cipher.decrypt(integration.refresh_token_encrypted), "rt")
        self.assertEqual(cipher.decrypt(integration.access_token_encrypted), "at")
        self.assertIsNotNone(integration.token_expiry)

    def test_exchange_filters_unverified_and_stays_pending_for_multiple(self):
        url = gsc.create_authorization_url(self.db, self.website.id, "https://app.example.com/cb")
        state = self._state_from_url(url)

        with mocked_google(
            {"access_token": "at", "refresh_token": "rt", "expires_in": 3600},
            {"siteEntry": [
                {"siteUrl": "sc-domain:example.com", "permissionLevel": "siteOwner"},
                {"siteUrl": "https://example.com/", "permissionLevel": "siteFullUser"},
                {"siteUrl": "sc-domain:other.com", "permissionLevel": "siteUnverifiedUser"},
            ]},
        ):
            integration = gsc.exchange_code(self.db, state, "auth-code")

        self.assertEqual(integration.status, "pending")
        self.assertIsNone(integration.property)
        props = {p["property"] for p in integration.available_properties}
        self.assertEqual(props, {"sc-domain:example.com", "https://example.com/"})

    def test_exchange_requires_refresh_token(self):
        url = gsc.create_authorization_url(self.db, self.website.id, "https://app.example.com/cb")
        state = self._state_from_url(url)

        with mocked_google(
            {"access_token": "at", "expires_in": 3600},  # no refresh_token
            {"siteEntry": [{"siteUrl": "sc-domain:example.com", "permissionLevel": "siteOwner"}]},
        ):
            with self.assertRaises(gsc.GoogleSearchConsoleError):
                gsc.exchange_code(self.db, state, "auth-code")

    def test_state_is_single_use(self):
        url = gsc.create_authorization_url(self.db, self.website.id, "https://app.example.com/cb")
        state = self._state_from_url(url)
        token = {"access_token": "at", "refresh_token": "rt", "expires_in": 3600}
        sites = {"siteEntry": [{"siteUrl": "sc-domain:example.com", "permissionLevel": "siteOwner"}]}

        with mocked_google(token, sites):
            gsc.exchange_code(self.db, state, "auth-code")
            with self.assertRaises(gsc.GoogleSearchConsoleError):
                gsc.exchange_code(self.db, state, "auth-code")

    def test_select_property_rejects_unknown(self):
        url = gsc.create_authorization_url(self.db, self.website.id, "https://app.example.com/cb")
        state = self._state_from_url(url)
        with mocked_google(
            {"access_token": "at", "refresh_token": "rt", "expires_in": 3600},
            {"siteEntry": [
                {"siteUrl": "sc-domain:example.com", "permissionLevel": "siteOwner"},
                {"siteUrl": "https://example.com/", "permissionLevel": "siteFullUser"},
            ]},
        ):
            gsc.exchange_code(self.db, state, "auth-code")

        with self.assertRaises(gsc.GoogleSearchConsoleError):
            gsc.select_property(self.db, self.website.id, "sc-domain:not-mine.com")

        integration = gsc.select_property(self.db, self.website.id, "https://example.com/")
        self.assertEqual(integration.status, "connected")
        self.assertEqual(integration.property, "https://example.com/")


if __name__ == "__main__":
    unittest.main()
