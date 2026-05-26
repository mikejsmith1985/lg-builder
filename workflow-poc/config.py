"""
Configuration management for the POC
Handles environment variables and API client setup
"""
import os
from typing import Optional
from dotenv import load_dotenv

# Load environment variables
load_dotenv()
GEMINI_OPENAI_COMPAT_BASE_URL = 'https://generativelanguage.googleapis.com/v1beta/openai/'


def get_anthropic_config() -> dict:
    """
    Get Anthropic API configuration from environment variables

    Returns:
        dict with 'api_key' and optional 'base_url'
    """
    config = {
        'api_key': os.getenv('ANTHROPIC_API_KEY')
    }

    # Add custom API URL if provided
    api_url = os.getenv('ANTHROPIC_API_URL')
    if api_url:
        config['base_url'] = api_url
        print(f"Using custom Anthropic API URL: {api_url}")

    return config


def get_openai_config() -> dict:
    """
    Get OpenAI API configuration from environment variables

    Returns:
        dict with 'api_key' and optional 'base_url'
    """
    config = {
        'api_key': os.getenv('OPENAI_API_KEY')
    }

    # Add custom API base URL if provided
    api_base = os.getenv('OPENAI_API_BASE')
    if api_base:
        config['base_url'] = api_base
        print(f"Using custom OpenAI API base: {api_base}")

    return config


def get_gemini_config() -> dict:
    """
    Get Gemini API configuration from environment variables.

    Gemini is configured through an OpenAI-compatible endpoint for CrewAI's LLM client.

    Returns:
        dict with 'api_key' and optional 'base_url'
    """
    config = {
        'api_key': os.getenv('GEMINI_API_KEY')
    }

    # Add custom Gemini API URL if provided
    gemini_api_url = os.getenv('GEMINI_API_URL')
    if gemini_api_url:
        config['base_url'] = gemini_api_url
        print(f"Using custom Gemini API URL: {gemini_api_url}")
    else:
        config['base_url'] = GEMINI_OPENAI_COMPAT_BASE_URL

    return config


def get_model_name() -> str:
    """
    Get the model name from environment or use default

    Returns:
        Model name string
    """
    default_model = 'claude-3-sonnet-20240229'

    # Check if using custom Anthropic URL (might need different model name)
    if os.getenv('ANTHROPIC_API_URL'):
        return os.getenv('MODEL_NAME', default_model)

    # Check which API key is present
    if os.getenv('ANTHROPIC_API_KEY'):
        return os.getenv('MODEL_NAME', default_model)
    elif os.getenv('OPENAI_API_KEY'):
        return os.getenv('MODEL_NAME', 'gpt-4-turbo-preview')
    elif os.getenv('GEMINI_API_KEY'):
        return os.getenv('MODEL_NAME', 'gemini-2.0-flash')

    return default_model


def validate_config() -> tuple[bool, Optional[str]]:
    """
    Validate that required configuration is present

    Returns:
        tuple of (is_valid, error_message)
    """
    anthropic_key = os.getenv('ANTHROPIC_API_KEY')
    openai_key = os.getenv('OPENAI_API_KEY')
    gemini_key = os.getenv('GEMINI_API_KEY')

    if not anthropic_key and not openai_key and not gemini_key:
        return False, "ERROR: Please set ANTHROPIC_API_KEY, OPENAI_API_KEY, or GEMINI_API_KEY in .env file"

    return True, None


def print_config_info():
    """Print configuration information for debugging"""
    print("\n" + "="*60)
    print("Configuration:")
    print("="*60)

    if os.getenv('ANTHROPIC_API_KEY'):
        print("✓ Anthropic API Key: Set")
        if os.getenv('ANTHROPIC_API_URL'):
            print(f"  Custom URL: {os.getenv('ANTHROPIC_API_URL')}")
        else:
            print("  URL: Default (https://api.anthropic.com)")
    else:
        print("✗ Anthropic API Key: Not set")

    if os.getenv('OPENAI_API_KEY'):
        print("✓ OpenAI API Key: Set")
        if os.getenv('OPENAI_API_BASE'):
            print(f"  Custom Base: {os.getenv('OPENAI_API_BASE')}")
        else:
            print("  Base: Default (https://api.openai.com/v1)")
    else:
        print("✗ OpenAI API Key: Not set")

    if os.getenv('GEMINI_API_KEY'):
        print("✓ Gemini API Key: Set")
        if os.getenv('GEMINI_API_URL'):
            print(f"  Gemini URL: {os.getenv('GEMINI_API_URL')}")
        else:
            print(f"  Gemini URL: Default ({GEMINI_OPENAI_COMPAT_BASE_URL})")
    else:
        print("✗ Gemini API Key: Not set")

    print(f"Model: {get_model_name()}")
    print("="*60 + "\n")
