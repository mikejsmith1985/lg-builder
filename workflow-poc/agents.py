"""
Agent definitions for the AI development workflow POC
"""
import os
from crewai import Agent
from crewai import LLM
from tools import code_analysis_tool, documentation_tool
from config import get_anthropic_config, get_openai_config, get_gemini_config


# Configure LLM based on environment
def get_llm():
    """Get configured LLM instance based on environment variables"""
    if os.getenv('ANTHROPIC_API_KEY'):
        anthropic_config = get_anthropic_config()
        llm_config = {
            'model': os.getenv('MODEL_NAME', 'claude-3-sonnet-20240229'),
            'api_key': anthropic_config['api_key']
        }
        # Add custom base_url if provided
        if 'base_url' in anthropic_config:
            llm_config['base_url'] = anthropic_config['base_url']
        return LLM(**llm_config)
    elif os.getenv('OPENAI_API_KEY'):
        openai_config = get_openai_config()
        llm_config = {
            'model': os.getenv('MODEL_NAME', 'gpt-4-turbo-preview'),
            'api_key': openai_config['api_key']
        }
        # Add custom base_url if provided
        if 'base_url' in openai_config:
            llm_config['base_url'] = openai_config['base_url']
        return LLM(**llm_config)
    elif os.getenv('GEMINI_API_KEY'):
        gemini_config = get_gemini_config()
        llm_config = {
            'model': os.getenv('MODEL_NAME', 'gemini-2.0-flash'),
            'api_key': gemini_config['api_key']
        }
        # Add custom base_url if provided
        if 'base_url' in gemini_config:
            llm_config['base_url'] = gemini_config['base_url']
        return LLM(**llm_config)
    return None


# Get the configured LLM
llm = get_llm()


# Architect Agent - Designs the solution
architect_agent = Agent(
    role='Software Architect',
    goal='Design robust, scalable solutions for new features',
    backstory="""You are an experienced software architect with 15 years of experience.
    You excel at understanding requirements, identifying edge cases, and designing
    clean, maintainable architectures. You consider scalability, security, and
    maintainability in all your designs.""",
    verbose=True,
    allow_delegation=False,
    tools=[documentation_tool],
    llm=llm
)

# Developer Agent - Implements the solution
developer_agent = Agent(
    role='Senior Developer',
    goal='Implement high-quality, tested code based on architectural designs',
    backstory="""You are a senior software developer who writes clean, efficient code.
    You follow best practices, write comprehensive tests, and consider edge cases.
    You're proficient in multiple languages and frameworks, and you always consider
    performance and maintainability.""",
    verbose=True,
    allow_delegation=False,
    tools=[code_analysis_tool],
    llm=llm
)

# Reviewer Agent - Reviews and validates
reviewer_agent = Agent(
    role='Code Reviewer',
    goal='Ensure code quality, security, and adherence to best practices',
    backstory="""You are a meticulous code reviewer with expertise in security,
    performance, and code quality. You catch edge cases, security vulnerabilities,
    and design flaws. You provide constructive feedback and ensure code meets
    all quality standards before production deployment.""",
    verbose=True,
    allow_delegation=False,
    tools=[code_analysis_tool],
    llm=llm
)
