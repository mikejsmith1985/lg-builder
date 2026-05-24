# Proof of Concept Setup Guide

## Quick Start with CrewAI

### Prerequisites
- Python 3.10+
- API key for OpenAI, Anthropic, or other LLM provider

### Installation

```bash
# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install CrewAI
pip install crewai crewai-tools

# For Anthropic Claude (recommended)
pip install anthropic

# Or for OpenAI
pip install openai
```

### Environment Setup

Create a `.env` file:
```bash
# For Claude (Anthropic)
ANTHROPIC_API_KEY=your_api_key_here

# Optional: Override Anthropic API URL (for proxies, custom endpoints)
# ANTHROPIC_API_URL=https://your-proxy.example.com

# Or for OpenAI
OPENAI_API_KEY=your_api_key_here

# Optional: Override OpenAI API base URL
# OPENAI_API_BASE=https://your-proxy.example.com/v1
```

### Using Custom API Endpoints

You can override the default API URLs for various use cases:

**Use Case 1: Corporate Proxy**
```bash
ANTHROPIC_API_KEY=your_key
ANTHROPIC_API_URL=https://proxy.yourcompany.com/anthropic
```

**Use Case 2: Local LLM Server**
```bash
ANTHROPIC_API_KEY=local-key
ANTHROPIC_API_URL=http://localhost:8000
```

**Use Case 3: Custom Enterprise Endpoint**
```bash
ANTHROPIC_API_KEY=your_key
ANTHROPIC_API_URL=https://api.enterprise.internal/v1
```

The POC will automatically use your custom endpoint while maintaining full compatibility with the Anthropic API format.

## POC Structure

```
workflow-poc/
├── agents.py           # Define your AI agents
├── tasks.py            # Define tasks for agents
├── crew.py             # Orchestrate the workflow
├── tools.py            # Custom tools for agents
└── main.py             # Entry point
```

## Example: Feature Development Workflow

This POC demonstrates a 3-agent workflow for new feature development:
1. **Architect Agent** - Designs the solution
2. **Developer Agent** - Implements the code
3. **Reviewer Agent** - Reviews and validates

See `workflow-poc/` directory for complete implementation.

## Testing the POC

```bash
cd workflow-poc
python main.py
```

## Expected Output

The agents will:
1. Architect designs a solution approach
2. Developer creates implementation plan
3. Reviewer validates the approach

## Next Steps After POC

1. **Validate with pilot team** - Gather feedback
2. **Add real integrations** - Connect to GitHub, Jira
3. **Expand agents** - Add tester, security reviewer
4. **Production hardening** - Error handling, monitoring
5. **Scale considerations** - Add LangChain for integrations

## Cost Considerations

**API Costs (estimated for POC):**
- Claude Sonnet: ~$0.05 per workflow run
- GPT-4: ~$0.10 per workflow run
- Llama 3 (local): Free but slower

**Recommendation:** Start with Claude Sonnet for best balance of cost/performance.

## Troubleshooting

**Issue: Rate limits**
- Solution: Add retry logic or use rate-limited providers

**Issue: Context too large**
- Solution: Implement chunking or use Claude's larger context window

**Issue: Inconsistent outputs**
- Solution: Add output validation and retry logic
