"""
CLI entry point for the Jira DoR/DoD evaluation agent.
Reads configuration from environment variables (or .env file),
fetches a Jira issue, evaluates it, and optionally posts the result as a comment.

Usage:
  python run_evaluation.py PROJ-123 --mode dor
  python run_evaluation.py PROJ-123 --mode dod
  python run_evaluation.py PROJ-123 --mode both
  python run_evaluation.py PROJ-123 --mode both --dry-run
"""

import argparse
import os
import sys
from pathlib import Path

# Load .env file if present (requires python-dotenv)
try:
    from dotenv import load_dotenv
    _env_file_path = Path(__file__).parent / ".env"
    if _env_file_path.exists():
        load_dotenv(_env_file_path)
except ImportError:
    pass  # dotenv is optional — env vars can be set directly

from agent.jira_client import JiraClient, JiraAuthenticationError, JiraIssueNotFoundError
from agent.dor_evaluator import evaluate_issue_for_readiness
from agent.dod_evaluator import evaluate_issue_for_completion
from agent.reporter import (
    format_dor_comment,
    format_dod_comment,
    post_dor_evaluation,
    post_dod_evaluation,
)

# ── Evaluation Mode Constants ──
EVALUATION_MODE_DOR = "dor"
EVALUATION_MODE_DOD = "dod"
EVALUATION_MODE_BOTH = "both"

EXIT_CODE_SUCCESS = 0
EXIT_CODE_NOT_READY_OR_DONE = 1
EXIT_CODE_ERROR = 2


def parse_command_line_arguments() -> argparse.Namespace:
    """Parse and return CLI arguments for issue key, evaluation mode, and dry-run flag."""
    argument_parser = argparse.ArgumentParser(
        description="Evaluate a Jira issue against Definition of Ready and/or Definition of Done criteria."
    )
    argument_parser.add_argument(
        "issue_key",
        help="The Jira issue key to evaluate (e.g., PROJ-123).",
    )
    argument_parser.add_argument(
        "--mode",
        choices=[EVALUATION_MODE_DOR, EVALUATION_MODE_DOD, EVALUATION_MODE_BOTH],
        default=EVALUATION_MODE_BOTH,
        help="Which evaluation to run: 'dor' (readiness), 'dod' (done), or 'both'. Default: both.",
    )
    argument_parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Print the evaluation comment to stdout instead of posting it to Jira.",
    )
    return argument_parser.parse_args()


def run_dor_evaluation(
    issue_key: str,
    jira_client: JiraClient,
    is_dry_run: bool,
) -> bool:
    """
    Fetch the issue, run DoR evaluation, and print/post the result.
    Returns True if the issue passed all required DoR criteria.
    """
    print(f"\n📋 Running Definition of Ready evaluation for {issue_key}...")
    issue_data = jira_client.fetch_issue(issue_key)
    dor_result = evaluate_issue_for_readiness(issue_data)
    formatted_comment = format_dor_comment(dor_result)

    if is_dry_run:
        print("\n── DRY RUN — Comment would be posted to Jira ──")
        print(formatted_comment)
        print("── END DRY RUN ──\n")
    else:
        post_dor_evaluation(dor_result, jira_client, should_post_comment=True)
        print(f"✅ DoR evaluation comment posted to {issue_key}.")

    readiness_label = "READY" if dor_result.is_ready else "NOT READY"
    print(f"Result: {readiness_label} ({dor_result.count_passing()}/{len(dor_result.criterion_results)} criteria passing)")
    return dor_result.is_ready


def run_dod_evaluation(
    issue_key: str,
    jira_client: JiraClient,
    is_dry_run: bool,
) -> bool:
    """
    Fetch the issue, run DoD evaluation, and print/post the result.
    Returns True if the issue passed all required DoD criteria.
    """
    print(f"\n✔️  Running Definition of Done evaluation for {issue_key}...")
    issue_data = jira_client.fetch_issue(issue_key)
    remote_links = jira_client.fetch_remote_links(issue_key)
    subtasks = jira_client.fetch_issue_subtasks(issue_key)
    dod_result = evaluate_issue_for_completion(issue_data, remote_links, subtasks)
    formatted_comment = format_dod_comment(dod_result)

    if is_dry_run:
        print("\n── DRY RUN — Comment would be posted to Jira ──")
        print(formatted_comment)
        print("── END DRY RUN ──\n")
    else:
        post_dod_evaluation(dod_result, jira_client, should_post_comment=True)
        print(f"✅ DoD evaluation comment posted to {issue_key}.")

    done_label = "DONE" if dod_result.is_done else "NOT DONE"
    print(f"Result: {done_label} ({dod_result.count_passing()}/{len(dod_result.criterion_results)} criteria passing)")
    return dod_result.is_done


def main() -> int:
    """
    Main entry point — parse args, connect to Jira, run requested evaluation(s).
    Returns a shell exit code: 0 = passed, 1 = failed criteria, 2 = error.
    """
    parsed_args = parse_command_line_arguments()
    issue_key = parsed_args.issue_key.upper()
    evaluation_mode = parsed_args.mode
    is_dry_run = parsed_args.dry_run

    try:
        jira_client = JiraClient()
    except JiraAuthenticationError as auth_error:
        print(f"❌ Authentication error: {auth_error}", file=sys.stderr)
        print("Set JIRA_URL + JIRA_USERNAME + JIRA_API_TOKEN (Cloud) or JIRA_PERSONAL_TOKEN (Data Center).", file=sys.stderr)
        return EXIT_CODE_ERROR

    try:
        overall_passed = True

        if evaluation_mode in (EVALUATION_MODE_DOR, EVALUATION_MODE_BOTH):
            is_ready = run_dor_evaluation(issue_key, jira_client, is_dry_run)
            overall_passed = overall_passed and is_ready

        if evaluation_mode in (EVALUATION_MODE_DOD, EVALUATION_MODE_BOTH):
            is_done = run_dod_evaluation(issue_key, jira_client, is_dry_run)
            overall_passed = overall_passed and is_done

    except JiraIssueNotFoundError:
        print(f"❌ Issue not found: {issue_key}", file=sys.stderr)
        return EXIT_CODE_ERROR
    except Exception as unexpected_error:
        print(f"❌ Unexpected error: {unexpected_error}", file=sys.stderr)
        return EXIT_CODE_ERROR

    return EXIT_CODE_SUCCESS if overall_passed else EXIT_CODE_NOT_READY_OR_DONE


if __name__ == "__main__":
    sys.exit(main())
