"""
Unit tests for fetch_from_vault.py credential bootstrap script.

Tests verify:
- Vault API communication
- Environment file generation
- Error handling for missing/invalid credentials
- Shell-safe value escaping
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from pathlib import Path
import requests

# Import the module under test
import fetch_from_vault


class TestVaultCredentialFetcher:
    """Tests for VaultCredentialFetcher class."""

    def test_init_validates_vault_url(self):
        """Initialization fails if vault_url is empty."""
        with pytest.raises(ValueError, match="vault_url and vault_token are required"):
            fetch_from_vault.VaultCredentialFetcher("", "test-token")

    def test_init_validates_vault_token(self):
        """Initialization fails if vault_token is empty."""
        with pytest.raises(ValueError, match="vault_url and vault_token are required"):
            fetch_from_vault.VaultCredentialFetcher("http://localhost:3005", "")

    def test_init_sets_authorization_header(self):
        """Authorization header is set correctly on initialization."""
        fetcher = fetch_from_vault.VaultCredentialFetcher(
            "http://localhost:3005",
            "test-token-abc123"
        )
        
        assert fetcher.session.headers["Authorization"] == "Bearer test-token-abc123"

    def test_init_strips_trailing_slash_from_url(self):
        """Vault URL trailing slash is stripped to avoid double slashes in API calls."""
        fetcher = fetch_from_vault.VaultCredentialFetcher(
            "http://localhost:3005/",
            "test-token"
        )
        
        assert fetcher.vault_url == "http://localhost:3005"

    @patch('fetch_from_vault.requests.Session.get')
    def test_fetch_entry_returns_data_on_success(self, mock_get):
        """Fetch entry returns vault data when API call succeeds."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "service_now_username": "admin",
            "service_now_password": "secret123",
            "jira_token": "jira-token-xyz"
        }
        mock_get.return_value = mock_response
        
        fetcher = fetch_from_vault.VaultCredentialFetcher(
            "http://localhost:3005",
            "test-token"
        )
        
        result = fetcher.fetch_entry("SBRO")
        
        assert result is not None
        assert result["service_now_username"] == "admin"
        mock_get.assert_called_once_with(
            "http://localhost:3005/api/vault/entries/SBRO",
            timeout=fetch_from_vault.VAULT_API_TIMEOUT_SECONDS
        )

    @patch('fetch_from_vault.requests.Session.get')
    def test_fetch_entry_returns_none_on_404(self, mock_get, capsys):
        """Fetch entry returns None when vault entry not found (404)."""
        mock_response = Mock()
        mock_response.status_code = 404
        mock_response.raise_for_status.side_effect = requests.exceptions.HTTPError(response=mock_response)
        mock_get.return_value = mock_response
        
        fetcher = fetch_from_vault.VaultCredentialFetcher(
            "http://localhost:3005",
            "test-token"
        )
        
        result = fetcher.fetch_entry("NONEXISTENT")
        
        assert result is None
        captured = capsys.readouterr()
        assert "Vault entry 'NONEXISTENT' not found" in captured.err

    @patch('fetch_from_vault.requests.Session.get')
    def test_fetch_entry_raises_on_api_error(self, mock_get):
        """Fetch entry raises exception on API errors (non-404)."""
        mock_response = Mock()
        mock_response.status_code = 500
        mock_response.raise_for_status.side_effect = requests.exceptions.HTTPError(response=mock_response)
        mock_get.return_value = mock_response
        
        fetcher = fetch_from_vault.VaultCredentialFetcher(
            "http://localhost:3005",
            "test-token"
        )
        
        with pytest.raises(requests.exceptions.HTTPError):
            fetcher.fetch_entry("SBRO")

    def test_build_environment_file_formats_correctly(self):
        """Environment file is built with correct variable names and values."""
        fetcher = fetch_from_vault.VaultCredentialFetcher(
            "http://localhost:3005",
            "test-token"
        )
        
        vault_data = {
            "service_now_username": "testuser",
            "service_now_password": "testpass",
            "service_now_url": "https://dev.service-now.com",
            "jira_token": "jira-abc-123",
            "jira_url": "https://company.atlassian.net",
            "jira_project": "PROJ",
            "jira_username": "jira-user@company.com",
        }
        
        result = fetcher.build_environment_file(vault_data)
        
        expected_lines = [
            "SNOW_DEV_ADMIN_USERNAME=testuser",
            "SNOW_DEV_ADMIN_PASSWORD=testpass",
            "SNOW_DEV_ADMIN_URL=https://dev.service-now.com",
            "JIRA_API_TOKEN=jira-abc-123",
            "JIRA_BASE_URL=https://company.atlassian.net",
            "JIRA_PROJECT_KEY=PROJ",
            "JIRA_USERNAME=jira-user@company.com",
        ]
        
        assert result == "\n".join(expected_lines)

    def test_build_environment_file_handles_missing_fields(self):
        """Environment file handles missing fields gracefully (empty strings)."""
        fetcher = fetch_from_vault.VaultCredentialFetcher(
            "http://localhost:3005",
            "test-token"
        )
        
        vault_data = {
            "service_now_username": "testuser"
            # All other fields missing
        }
        
        result = fetcher.build_environment_file(vault_data)
        
        assert "SNOW_DEV_ADMIN_USERNAME=testuser" in result
        assert "SNOW_DEV_ADMIN_PASSWORD=" in result  # Empty value
        assert "JIRA_API_TOKEN=" in result  # Empty value

    def test_safe_value_escapes_quotes(self):
        """Shell-safe escaping prevents quote injection."""
        result = fetch_from_vault.VaultCredentialFetcher._safe_value('password"with"quotes')
        
        assert result == 'password\\"with\\"quotes'

    def test_safe_value_escapes_newlines(self):
        """Shell-safe escaping prevents newline injection."""
        result = fetch_from_vault.VaultCredentialFetcher._safe_value('value\nwith\nnewlines')
        
        assert result == 'value\\nwith\\nnewlines'

    def test_safe_value_returns_empty_for_none(self):
        """Safe value returns empty string for None input."""
        assert fetch_from_vault.VaultCredentialFetcher._safe_value(None) == ""

    def test_safe_value_returns_empty_for_empty_string(self):
        """Safe value returns empty string for empty input."""
        assert fetch_from_vault.VaultCredentialFetcher._safe_value("") == ""


class TestMainFunction:
    """Tests for main() entry point."""

    @patch.dict('os.environ', {}, clear=True)
    def test_main_exits_if_vault_url_missing(self, capsys):
        """Main exits with error if FORGE_VAULT_URL not set."""
        with pytest.raises(SystemExit) as exc_info:
            fetch_from_vault.main()
        
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "FORGE_VAULT_URL and FORGE_VAULT_TOKEN must be set" in captured.err

    @patch.dict('os.environ', {'FORGE_VAULT_URL': 'http://localhost:3005'}, clear=True)
    def test_main_exits_if_vault_token_missing(self, capsys):
        """Main exits with error if FORGE_VAULT_TOKEN not set."""
        with pytest.raises(SystemExit) as exc_info:
            fetch_from_vault.main()
        
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "FORGE_VAULT_URL and FORGE_VAULT_TOKEN must be set" in captured.err

    @patch.dict('os.environ', {
        'FORGE_VAULT_URL': 'http://localhost:3005',
        'FORGE_VAULT_TOKEN': 'test-token'
    }, clear=True)
    @patch('fetch_from_vault.VaultCredentialFetcher')
    @patch('pathlib.Path.write_text')
    @patch('pathlib.Path.chmod')
    def test_main_writes_env_file_with_secure_permissions(
        self,
        mock_chmod,
        mock_write_text,
        mock_fetcher_class,
        capsys
    ):
        """Main writes environment file with 0o600 permissions on success."""
        # Mock the fetcher instance
        mock_fetcher = Mock()
        mock_fetcher.fetch_entry.return_value = {
            "service_now_username": "admin",
            "service_now_password": "secret"
        }
        mock_fetcher.build_environment_file.return_value = "SNOW_DEV_ADMIN_USERNAME=admin\nSNOW_DEV_ADMIN_PASSWORD=secret"
        mock_fetcher_class.return_value = mock_fetcher
        
        with pytest.raises(SystemExit) as exc_info:
            fetch_from_vault.main()
        
        # Should exit with 0 on success
        assert exc_info.value.code == 0
        
        # Verify file written
        mock_write_text.assert_called_once()
        
        # Verify permissions set to 0o600
        mock_chmod.assert_called_once_with(0o600)
        
        captured = capsys.readouterr()
        assert "Credentials bootstrapped successfully" in captured.out

    @patch.dict('os.environ', {
        'FORGE_VAULT_URL': 'http://localhost:3005',
        'FORGE_VAULT_TOKEN': 'test-token'
    }, clear=True)
    @patch('fetch_from_vault.VaultCredentialFetcher')
    def test_main_exits_if_vault_entry_not_found(self, mock_fetcher_class, capsys):
        """Main exits with error if vault entry not found."""
        mock_fetcher = Mock()
        mock_fetcher.fetch_entry.return_value = None  # Entry not found
        mock_fetcher_class.return_value = mock_fetcher
        
        with pytest.raises(SystemExit) as exc_info:
            fetch_from_vault.main()
        
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Could not fetch SBRO credentials from vault" in captured.err

    @patch.dict('os.environ', {
        'FORGE_VAULT_URL': 'http://localhost:3005',
        'FORGE_VAULT_TOKEN': 'test-token'
    }, clear=True)
    @patch('fetch_from_vault.VaultCredentialFetcher')
    def test_main_exits_on_exception(self, mock_fetcher_class, capsys):
        """Main exits with error on unexpected exception."""
        mock_fetcher_class.side_effect = Exception("Network error")
        
        with pytest.raises(SystemExit) as exc_info:
            fetch_from_vault.main()
        
        assert exc_info.value.code == 1
        captured = capsys.readouterr()
        assert "Bootstrap failed: Network error" in captured.err
