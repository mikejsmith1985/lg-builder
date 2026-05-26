# AI Development Workflow - Proof of Concept

This POC demonstrates a multi-agent AI workflow for software development using CrewAI.

## Quick Start

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Set up environment:**
   ```bash
   cp .env.example .env
   # Edit .env and add your API key
   ```

3. **Run the POC:**
   ```bash
   python main.py
   ```

## What This Demonstrates

This POC shows a 3-agent workflow:

1. **Architect Agent** - Designs the solution architecture
2. **Developer Agent** - Creates implementation plan
3. **Reviewer Agent** - Reviews for quality and security

The agents work sequentially, with each agent building on the previous agent's output.

## Agents

### Architect Agent
- Role: Software Architect
- Responsibility: Design robust, scalable solutions
- Output: Architectural design document

### Developer Agent
- Role: Senior Developer
- Responsibility: Create implementation plans
- Output: Detailed implementation specification

### Reviewer Agent
- Role: Code Reviewer
- Responsibility: Validate quality and security
- Output: Review report with recommendations

## Customization

### Change the Feature Request
Edit `main.py` and modify the `feature_description` variable.

### Add More Agents
1. Define new agent in `agents.py`
2. Create task in `tasks.py`
3. Add to crew in `crew.py`

### Change LLM Provider
Set the appropriate API key in `.env`:
- `ANTHROPIC_API_KEY` for Claude
- `OPENAI_API_KEY` for GPT
- `GEMINI_API_KEY` for Gemini

### Use Custom API Endpoints
Override API URLs for proxies or custom endpoints:
- `ANTHROPIC_API_URL` - Custom Anthropic API endpoint
- `OPENAI_API_BASE` - Custom OpenAI API base URL
- `GEMINI_API_URL` - Custom Gemini OpenAI-compatible endpoint

Example use cases:
- Using a proxy server
- Local LLM servers compatible with Anthropic/OpenAI APIs
- Custom enterprise endpoints

### Tool Decorator Compatibility
This POC uses `from crewai.tools import tool` in `tools.py` for compatibility with current CrewAI package APIs.

## Next Steps

After validating this POC:
1. Add real integrations (GitHub, Jira)
2. Implement actual code generation
3. Add more specialized agents (tester, security)
4. Integrate with CI/CD pipeline
5. Add monitoring and metrics

## Leadership Walkthrough Demo (POC-9.10)

Run the deterministic leadership walkthrough that covers both ready and not-ready end-to-end paths:

```bash
python demo_leadership_walkthrough.py
```

This script generates `leadership_demo_results.json` and is documented in `LEADERSHIP_DEMO.md`.

## Cost Estimate

For this POC (per run):
- Claude Sonnet: ~$0.03-0.05
- GPT-4: ~$0.08-0.15

## Troubleshooting

See `../POC-SETUP.md` for detailed troubleshooting steps.
