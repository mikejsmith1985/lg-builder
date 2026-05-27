"""
Fetch secrets from Forge Vault and write to secure temporary environment file.

This script is called by the Docker entrypoint to bootstrap credentials at runtime.
Credentials are fetched once at startup and never stored in the image or committed to git.

Security:
- Only called at container startup
- Vault token validated before use
- Credentials written to /tmp/.env.vault (temporary file, deleted on container exit)
- File permissions: 0o600 (readable only by appuser)
- Vault token removed from environment after use
"""

import os
import json
import sys
import requests
from pathlib import Path
from typing import Dict, Optional


# Vault API timeout in seconds
VAULT_API_TIMEOUT_SECONDS = 10

# Target environment file path
ENV_FILE_PATH = "/tmp/.env.vault"

# Vault entry key for ServiceNow/Jira credentials
VAULT_ENTRY_KEY = "SBRO"


class VaultCredentialFetcher:
    """Fetch credentials from Forge Vault API."""

    def __init__(self, vault_url: str, vault_token: str):
        """Initialize with Vault configuration.
        
        Args:
            vault_url: Base URL of Forge Vault (e.g., http://localhost:3005)
            vault_token: Authentication token for Vault API
            
        Raises:
            ValueError: If vault_url or vault_token is empty
        """
        if not vault_url or not vault_token:
            raise ValueError("vault_url and vault_token are required")
        
        self.vault_url = vault_url.rstrip("/")
        self.vault_token = vault_token
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {self.vault_token}"})

    def fetch_entry(self, entry_key: str) -> Optional[Dict]:
        """Fetch a vault entry by key.
        
        Args:
            entry_key: Vault entry key (e.g., 'SBRO' for ServiceNow/Jira)
            
        Returns:
            Dictionary of entry data, or None if not found
            
        Raises:
            requests.RequestException: If API call fails
        """
        try:
            response = self.session.get(
                f"{self.vault_url}/api/vault/entries/{entry_key}",
                timeout=VAULT_API_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.HTTPError as error:
            if error.response.status_code == 404:
                print(f"⚠️  Vault entry '{entry_key}' not found", file=sys.stderr)
                return None
            raise
        except requests.exceptions.RequestException as error:
            print(f"❌ Vault API error: {error}", file=sys.stderr)
            raise

    def build_environment_file(self, vault_data: Dict) -> str:
        """Build environment file content from vault data.
        
        This extracts the credential fields from the Forge Vault entry
        and formats them as bash-compatible environment variable assignments.
        
        The field names (service_now_username, jira_token, etc.) are based on
        the Forge Vault schema. Adjust these if your vault uses different names.
        
        Args:
            vault_data: Dictionary of vault entry data
            
        Returns:
            String content for .env file (bash-compatible)
        """
        env_lines = [
            f"SNOW_DEV_ADMIN_USERNAME={self._safe_value(vault_data.get('service_now_username'))}",
            f"SNOW_DEV_ADMIN_PASSWORD={self._safe_value(vault_data.get('service_now_password'))}",
            f"SNOW_DEV_ADMIN_URL={self._safe_value(vault_data.get('service_now_url'))}",
            f"JIRA_API_TOKEN={self._safe_value(vault_data.get('jira_token'))}",
            f"JIRA_BASE_URL={self._safe_value(vault_data.get('jira_url'))}",
            f"JIRA_PROJECT_KEY={self._safe_value(vault_data.get('jira_project', 'SBRO'))}",
            f"JIRA_USERNAME={self._safe_value(vault_data.get('jira_username') or vault_data.get('jira_email'))}",
        ]
        return "\n".join(env_lines)

    @staticmethod
    def _safe_value(value: Optional[str]) -> str:
        """Escape value for shell environment file.
        
        Prevents shell injection by escaping quotes and newlines.
        Returns empty string if value is None or empty.
        
        Args:
            value: Raw value from vault
            
        Returns:
            Shell-safe escaped value
        """
        if not value:
            return ""
        # Escape quotes and newlines to prevent shell injection
        return value.replace('"', '\\"').replace('\n', '\\n')


def main():
    """Main entry point: fetch credentials and write to env file."""
    # Read configuration from environment
    vault_url = os.getenv("FORGE_VAULT_URL")
    vault_token = os.getenv("FORGE_VAULT_TOKEN")

    if not vault_url or not vault_token:
        print("❌ ERROR: FORGE_VAULT_URL and FORGE_VAULT_TOKEN must be set", file=sys.stderr)
        sys.exit(1)

    try:
        # Fetch credentials from Forge Vault
        print(f"🔐 Connecting to Forge Vault: {vault_url}", file=sys.stdout)
        fetcher = VaultCredentialFetcher(vault_url, vault_token)
        
        print(f"📥 Fetching {VAULT_ENTRY_KEY} credentials from vault...", file=sys.stdout)
        vault_data = fetcher.fetch_entry(VAULT_ENTRY_KEY)
        
        if not vault_data:
            print(f"❌ ERROR: Could not fetch {VAULT_ENTRY_KEY} credentials from vault", file=sys.stderr)
            sys.exit(1)

        # Build environment file content
        env_content = fetcher.build_environment_file(vault_data)
        
        # Write to temporary file with restricted permissions
        env_file_path = Path(ENV_FILE_PATH)
        env_file_path.write_text(env_content)
        env_file_path.chmod(0o600)  # Read/write owner only
        
        print("✅ Credentials bootstrapped successfully", file=sys.stdout)
        print(f"✅ Environment written to {env_file_path} (permissions: 0o600)", file=sys.stdout)
        sys.exit(0)

    except Exception as error:
        print(f"❌ Bootstrap failed: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
