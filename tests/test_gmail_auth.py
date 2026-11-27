"""Authorization failures are caller-actionable, without contacting Gmail."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from google.auth.exceptions import RefreshError

from jobmailgate import config
from jobmailgate.adapters import gmail
from jobmailgate.domain.errors import AuthorizationError


class GmailAuthorization(unittest.TestCase):
    def test_missing_credentials_are_authorization_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch.object(config, "AUTH", root / "auth"),
                patch.object(config, "STATE", root / "state"),
                patch("googleapiclient.discovery.build") as build,
            ):
                with self.assertRaises(AuthorizationError) as caught:
                    gmail._service()
                self.assertEqual(caught.exception.response()["code"], "authorization")
                build.assert_not_called()

    def test_revoked_credentials_are_not_retried_or_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            token = root / "token.json"
            token.write_text("original-token")
            credentials = Mock(expired=True, refresh_token="refresh")
            credentials.refresh.side_effect = RefreshError("revoked")
            with (
                patch.object(config, "AUTH", root),
                patch.object(config, "STATE", root / "state"),
                patch(
                    "google.oauth2.credentials.Credentials.from_authorized_user_file",
                    return_value=credentials,
                ),
                patch("googleapiclient.discovery.build") as build,
            ):
                with self.assertRaises(AuthorizationError):
                    gmail._service()
                credentials.refresh.assert_called_once()
                build.assert_not_called()
                self.assertEqual(token.read_text(), "original-token")
