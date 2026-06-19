# test_jira_mcp.py
import sys
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch, PropertyMock

# Ensure your mcp module is importable (adjust as needed)
# Assumes the code lives in jira_mcp.py
from jira_mcp import (
    list_issues,
    get_issue_details,
    create_issue,
    assign_issue,
    update_issue,
    transition_issue,
    jql_query,
    put_comment,
    get_comments,
    generate_summary,
    truncate_text,
    get_jira_client,
)
from jira.exceptions import JIRAError


# ----------------------------------------------------------------------
# Helper to create a mock JIRA issue
# ----------------------------------------------------------------------
def mock_issue(key="TEST-1", summary="Test issue", description="Test desc",
               status="To Do", issuetype="Task", assignee=None, reporter=None,
               created="2024-01-01T12:00:00.000+0000", updated="2024-01-02T12:00:00.000+0000",
               comments=None, changelog=None):
    issue = MagicMock()
    issue.key = key
    issue.fields.summary = summary
    issue.fields.description = description
    issue.fields.status.name = status
    issue.fields.issuetype.name = issuetype

    # assignee / reporter
    if assignee:
        issue.fields.assignee.displayName = assignee
    else:
        # Make attribute return None or mock with None displayName
        type(issue.fields).assignee = PropertyMock(return_value=None)

    if reporter:
        issue.fields.reporter.displayName = reporter
    else:
        type(issue.fields).reporter = PropertyMock(return_value=None)

    issue.fields.created = created
    issue.fields.updated = updated

    # comments
    if comments:
        issue.fields.comment.comments = comments
    else:
        issue.fields.comment = MagicMock(comments=[])

    # changelog
    if changelog:
        issue.changelog.histories = changelog
    else:
        # No changelog by default
        type(issue).changelog = PropertyMock(return_value=None)

    return issue


# ----------------------------------------------------------------------
# Test truncate_text
# ----------------------------------------------------------------------
def test_truncate_text_short():
    assert truncate_text("Hello") == "Hello"

def test_truncate_text_long():
    long_str = "a" * 1000
    truncated = truncate_text(long_str, max_length=500)
    assert len(truncated) == 503  # 500 + "..."
    assert truncated.endswith("...")

def test_truncate_text_none():
    assert truncate_text(None) == ""


# ----------------------------------------------------------------------
# Fixture to mock the global jira client
# ----------------------------------------------------------------------
@pytest.fixture
def mock_jira():
    with patch("jira_mcp.jira", autospec=True) as mock_client:
        yield mock_client


# ----------------------------------------------------------------------
# list_issues
# ----------------------------------------------------------------------
def test_list_issues_success(mock_jira):
    issues = [
        mock_issue(key="TEST-1"),
        mock_issue(key="TEST-2"),
    ]
    mock_jira.search_issues.return_value = issues

    result = list_issues(project_key="TEST", limit=5)
    assert "error" not in result
    assert result["total_returned"] == 2
    assert result["issues"][0]["key"] == "TEST-1"
    assert result["issues"][1]["key"] == "TEST-2"
    mock_jira.search_issues.assert_called_once()

def test_list_issues_limit_clamped(mock_jira):
    # Limit > 50 should be clamped to 50
    result = list_issues(project_key="TEST", limit=100)
    # The call should use maxResults=50
    mock_jira.search_issues.assert_called_with(
        "project = TEST ORDER BY created DESC", maxResults=50
    )

def test_list_issues_error_handling(mock_jira):
    mock_jira.search_issues.side_effect = JIRAError(status_code=400, text="Bad request")
    result = list_issues(project_key="TEST")
    assert "error" in result
    assert "message" in result
    assert "Bad request" in result["message"]

def test_list_issues_unexpected_error(mock_jira):
    mock_jira.search_issues.side_effect = Exception("Network down")
    result = list_issues(project_key="TEST")
    assert "error" in result
    assert "Network down" in result["message"]


# ----------------------------------------------------------------------
# get_issue_details
# ----------------------------------------------------------------------
def test_get_issue_details_success(mock_jira):
    issue = mock_issue(
        key="TEST-1",
        summary="Test",
        description="Long desc",
        assignee="John",
        reporter="Jane"
    )
    mock_jira.issue.return_value = issue

    result = get_issue_details(issue_key="TEST-1")
    assert "error" not in result
    assert result["key"] == "TEST-1"
    assert result["assignee"] == "John"
    assert result["reporter"] == "Jane"
    # description truncated to 1000 chars
    assert len(result["description"]) <= 1000

def test_get_issue_details_error(mock_jira):
    mock_jira.issue.side_effect = JIRAError(status_code=404, text="Not found")
    result = get_issue_details(issue_key="MISSING")
    assert "error" in result
    assert "Not found" in result["message"]


# ----------------------------------------------------------------------
# create_issue
# ----------------------------------------------------------------------
def test_create_issue_success(mock_jira):
    new_issue = mock_issue(key="TEST-2")
    mock_jira.create_issue.return_value = new_issue

    result = create_issue(project_key="TEST", summary="New", description="Desc", issue_type="Task")
    assert result["message"] == "Issue created successfully"
    assert result["key"] == "TEST-2"
    mock_jira.create_issue.assert_called_once_with(
        project="TEST",
        summary="New",
        description="Desc",
        issuetype={"name": "Task"}
    )

def test_create_issue_error(mock_jira):
    mock_jira.create_issue.side_effect = JIRAError(status_code=400, text="Invalid type")
    result = create_issue(project_key="TEST", summary="New", description="Desc", issue_type="Invalid")
    assert "error" in result


# ----------------------------------------------------------------------
# assign_issue
# ----------------------------------------------------------------------
def test_assign_issue_success(mock_jira):
    issue = mock_issue(key="TEST-1")
    mock_jira.issue.return_value = issue

    result = assign_issue(issue_key="TEST-1", assignee="user123")
    assert result["message"] == "Issue TEST-1 assigned to user123"
    mock_jira.assign_issue.assert_called_with(issue, "user123")

def test_assign_issue_error(mock_jira):
    mock_jira.issue.side_effect = JIRAError(status_code=404, text="Issue not found")
    result = assign_issue(issue_key="MISSING", assignee="user")
    assert "error" in result


# ----------------------------------------------------------------------
# update_issue
# ----------------------------------------------------------------------
def test_update_issue_success(mock_jira):
    # Simulate that after update, the issue reflects changes
    def side_effect(issue_key):
        if issue_key == "TEST-1":
            return mock_issue(key="TEST-1", summary="New Summary", description="New Desc")
        # first call returns original issue
        issue = mock_issue()
        issue.update = MagicMock()
        return issue
    mock_jira.issue.side_effect = side_effect

    result = update_issue(issue_key="TEST-1", summary="New Summary", description="New Desc")
    assert result["message"] == "Issue updated successfully"
    assert result["summary"] == "New Summary"
    assert result["description"] == "New Desc"  # truncated but content present

def test_update_issue_no_fields(mock_jira):
    issue = mock_issue()
    mock_jira.issue.return_value = issue
    result = update_issue(issue_key="TEST-1")
    assert "error" not in result
    # update not called because no fields changed
    assert not issue.update.called


# ----------------------------------------------------------------------
# transition_issue
# ----------------------------------------------------------------------
def test_transition_issue_success(mock_jira):
    issue = mock_issue(key="TEST-1")
    mock_jira.issue.return_value = issue
    mock_jira.transitions.return_value = [
        {"id": "11", "name": "In Progress"},
        {"id": "21", "name": "Done"}
    ]

    result = transition_issue(issue_key="TEST-1", new_status="In Progress")
    assert result["message"] == "Issue TEST-1 transitioned to In Progress"
    mock_jira.transition_issue.assert_called_with(issue, "11")

def test_transition_issue_invalid_status(mock_jira):
    issue = mock_issue()
    mock_jira.issue.return_value = issue
    mock_jira.transitions.return_value = [{"id": "11", "name": "In Progress"}]

    result = transition_issue(issue_key="TEST-1", new_status="Closed")
    assert "error" in result
    assert "available_transitions" in result
    assert "In Progress" in result["available_transitions"]


# ----------------------------------------------------------------------
# jql_query
# ----------------------------------------------------------------------
def test_jql_query_success(mock_jira):
    issues = [mock_issue(key="TEST-1"), mock_issue(key="TEST-2")]
    mock_jira.search_issues.return_value = issues

    result = jql_query(jql="project = TEST", limit=10)
    assert result["total_returned"] == 2
    mock_jira.search_issues.assert_called_with("project = TEST", maxResults=10)

def test_jql_query_limit_clamped(mock_jira):
    mock_jira.search_issues.return_value = []
    jql_query(jql="project = TEST", limit=100)
    mock_jira.search_issues.assert_called_with("project = TEST", maxResults=50)


# ----------------------------------------------------------------------
# put_comment
# ----------------------------------------------------------------------
def test_put_comment_success(mock_jira):
    issue = mock_issue(key="TEST-1")
    mock_jira.issue.return_value = issue
    mock_comment = MagicMock()
    mock_comment.id = "12345"
    mock_comment.body = "Test comment"
    mock_jira.add_comment.return_value = mock_comment

    result = put_comment(issue_key="TEST-1", comment_body="Test comment")
    assert result["message"] == "Comment added to issue TEST-1"
    assert result["comment_id"] == "12345"
    mock_jira.add_comment.assert_called_with(issue, "Test comment")

def test_put_comment_error(mock_jira):
    mock_jira.issue.side_effect = JIRAError(status_code=403, text="Forbidden")
    result = put_comment(issue_key="TEST-1", comment_body="Test")
    assert "error" in result


# ----------------------------------------------------------------------
# get_comments
# ----------------------------------------------------------------------
def test_get_comments_success(mock_jira):
    comment1 = MagicMock()
    comment1.author.displayName = "Alice"
    comment1.body = "First comment"
    comment1.created = "2024-01-01T12:00:00.000+0000"

    comment2 = MagicMock()
    comment2.author.displayName = "Bob"
    comment2.body = "Second comment"
    comment2.created = "2024-01-02T12:00:00.000+0000"

    issue = mock_issue(key="TEST-1", comments=[comment1, comment2])
    mock_jira.issue.return_value = issue

    result = get_comments(issue_key="TEST-1")
    assert result["total_comments"] == 2
    assert result["comments"][0]["author"] == "Alice"
    assert result["comments"][1]["body"] == "Second comment"

def test_get_comments_empty(mock_jira):
    issue = mock_issue(key="TEST-1")  # no comments
    mock_jira.issue.return_value = issue
    result = get_comments(issue_key="TEST-1")
    assert result["total_comments"] == 0
    assert result["comments"] == []

def test_get_comments_error(mock_jira):
    mock_jira.issue.side_effect = JIRAError(status_code=404, text="Not found")
    result = get_comments(issue_key="MISSING")
    assert "error" in result


# ----------------------------------------------------------------------
# generate_summary (the big one)
# ----------------------------------------------------------------------
def create_mock_changelog():
    """Create a mock changelog with one history entry."""
    history = MagicMock()
    history.created = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime(
        "%Y-%m-%dT%H:%M:%S.%f%z"
    )
    history.author.displayName = "Bob"

    item = MagicMock()
    item.field = "status"
    item.fromString = "To Do"
    item.toString = "In Progress"
    history.items = [item]

    return [history]

def test_generate_summary_success(mock_jira):
    # Prepare two issues with changelogs and comments
    comment = MagicMock()
    comment.author.displayName = "Alice"
    comment.body = "Nice work!"
    comment.created = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime(
        "%Y-%m-%dT%H:%M:%S.%f%z"
    )

    issue1 = mock_issue(
        key="TEST-1", summary="Issue 1", comments=[comment],
        changelog=create_mock_changelog()
    )
    issue2 = mock_issue(
        key="TEST-2", summary="Issue 2",
        changelog=None  # no changelog, but still processed
    )

    # Pagination: first batch returns both, second batch empty
    mock_jira.search_issues.side_effect = [
        [issue1, issue2],  # first call
        []                 # second call (no more results)
    ]

    result = generate_summary(project_key="TEST", hours=24)

    # Check structure
    assert "error" not in result
    assert result["summary_stats"]["total_issues_processed"] == 2
    # Events: one from changelog of issue1 + one comment from issue1 = 2
    assert result["summary_stats"]["total_events_processed"] == 2
    assert "status_change" in result["summary_stats"]["event_breakdown"]
    assert "comment_added" in result["summary_stats"]["event_breakdown"]
    # Issues list truncated to 100
    assert len(result["issues"]) == 2
    # Recent events capped at 50
    assert len(result["recent_events"]) == 2
    # Check chronological order: most recent first
    times = [e["time"] for e in result["recent_events"]]
    assert times == sorted(times, reverse=True)

def test_generate_summary_safety_limit(mock_jira):
    # Simulate more than 1000 issues processed
    # We need to make search_issues return 50 items each time, for 20 calls (1000 total)
    # then on the 21st call it would be stopped by the safety break
    def fake_issues(count=50):
        return [mock_issue(key=f"TEST-{i}") for i in range(count)]

    # First 20 calls return 50 issues each, 21st call is never made due to break
    call_count = 0
    def side_effect(jql, startAt=0, maxResults=50, expand=None, fields=None):
        nonlocal call_count
        call_count += 1
        if startAt < 1000:
            return fake_issues(50)
        else:
            return []

    mock_jira.search_issues.side_effect = side_effect

    result = generate_summary(project_key="TEST", hours=1)
    # It should stop at 1000 issues (20 batches of 50)
    assert result["summary_stats"]["total_issues_processed"] == 1000

def test_generate_summary_error(mock_jira):
    mock_jira.search_issues.side_effect = JIRAError(status_code=400, text="Bad JQL")
    result = generate_summary(project_key="TEST")
    assert "error" in result
    assert "Bad JQL" in result["message"]

def test_generate_summary_unexpected_error(mock_jira):
    mock_jira.search_issues.side_effect = Exception("Boom!")
    result = generate_summary(project_key="TEST")
    assert "error" in result
    assert "Boom!" in result["message"]


# ----------------------------------------------------------------------
# Client initialization (optional, depends if you want to test that)
# ----------------------------------------------------------------------
  # make sure patch.multiple is imported

def test_get_jira_client_missing_env():
    with patch.multiple("jira_mcp", JIRA_URL="", EMAIL="", JIRA_API_TOKEN=""):
        with pytest.raises(ValueError, match="not configured properly"):
            get_jira_client()

def test_get_jira_client_connection_failure():
    with patch("jira_mcp.JIRA") as mock_jira_class:
        mock_jira_class.return_value.current_user.side_effect = Exception("Connection refused")
        with pytest.raises(Exception):
            get_jira_client()