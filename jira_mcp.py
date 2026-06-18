from jira import JIRA
from dotenv import load_dotenv
import os
from pydantic import Field
from mcp.server.fastmcp import FastMCP
from datetime import datetime, timedelta, timezone
from collections import defaultdict

load_dotenv()
mcp = FastMCP("Jira MCP" , log_level="ERROR")


JIRA_URL = os.getenv("JIRA_SERVER")
EMAIL = os.getenv("EMAIL")
API_TOKEN = os.getenv("JIRA_API_TOKEN")

jira = JIRA(
    server=JIRA_URL,
    basic_auth=(EMAIL, API_TOKEN)
)

# Test connection
user = jira.current_user()
print(f"Connected as: {user}")

#---list_issues tool---
@mcp.tool(
        name="list_issues",
        description="List recent Jira issues from a project.",
)
def list_issues(
        project_key: str = Field(description="The key of the project to list issues for"), 
        limit: int = 10
    ) -> list[dict]:

    issues = jira.search_issues(
        f"project = {project_key} ORDER BY created DESC",
        maxResults=limit
    )

    return [
        {
            "key": issue.key,
            "summary": issue.fields.summary,
            "status": issue.fields.status.name,
            "issue_type": issue.fields.issuetype.name,
        }
        for issue in issues
    ]

#---get_issue_details tool---
@mcp.tool(
        name="get_issue_details",
        description="Get details of a specific Jira issue by its key."
)
def get_issue_details(
        issue_key: str = Field(description="The key of the issue to retrieve details for")
    ) -> dict:
    
    issue = jira.issue(issue_key)
    return {
        "key": issue.key,
        "summary": issue.fields.summary,
        "description": issue.fields.description,
        "status": issue.fields.status.name,
        "issue_type": issue.fields.issuetype.name,
    }

#---create_issue tool---
@mcp.tool(
    name="create_issue",
    description="Create a new Jira issue in a specified project."
)
def create_issue(
        project_key: str = Field(description="The key of the project to create the issue in"),
        summary: str = Field(description="The summary of the issue"),
        description: str = Field(description="The description of the issue"),
        issue_type: str = Field(description="The type of the issue (e.g., Bug, Task, Story)")
    ) -> dict:
    
    new_issue = jira.create_issue(
        project=project_key,
        summary=summary,
        description=description,
        issuetype={'name': issue_type}
    )
    
    return {
        "key": new_issue.key,
        "summary": new_issue.fields.summary,
        "description": new_issue.fields.description,
        "status": new_issue.fields.status.name,
        "issue_type": new_issue.fields.issuetype.name,
    }

#---assign_issue tool---
@mcp.tool(
    name="assign_issue",
    description="Assign a Jira issue to a specific user."
)
def assign_issue(
        issue_key: str = Field(description="The key of the issue to assign"),
        assignee: str = Field(description="The username of the user to assign the issue to")
    ) -> dict:
    
    issue = jira.issue(issue_key)
    jira.assign_issue(issue, assignee)
    
    return {
        "key": issue.key,
        "summary": issue.fields.summary,
        "status": issue.fields.status.name,
        "assignee": assignee
    }

#---update_issue tool---
@mcp.tool(
    name="update_issue",
    description="Update fields of a Jira issue. as well as the status of the issue. You can update the summary, description, and status of the issue."
)
def update_issue(
        issue_key: str = Field(description="The key of the issue to update"),
        summary: str = Field(description="The new summary of the issue", default=None),
        description: str = Field(description="The new description of the issue", default=None),
    ) -> dict:
    
    issue = jira.issue(issue_key)
    
    update_fields = {}
    if summary:
        update_fields['summary'] = summary
    if description:
        update_fields['description'] = description
    
    if update_fields:
        issue.update(fields=update_fields)
    
    return {
        "key": issue.key,
        "summary": issue.fields.summary,
        "description": issue.fields.description,
        "issue_type": issue.fields.issuetype.name,
    }

@mcp.tool(
    name="transition_issue",
    description="Transition a Jira issue to a new status. You can specify the new status to transition the issue to."
)
def transition_issue(
    issue_key: str = Field(description="The key of the issue to transition"),
    new_status: str = Field(description="The name of the new status to transition the issue to")
) -> dict:
    
    issue = jira.issue(issue_key)
    transitions = jira.transitions(issue)
    
    transition_id = None
    for t in transitions:
        if t['name'].lower() == new_status.lower():
            transition_id = t['id']
            break
    
    if not transition_id:
        raise ValueError(f"Status '{new_status}' not found in available transitions.")
    
    jira.transition_issue(issue, transition_id)
    
    return {
        "key": issue.key,
        "summary": issue.fields.summary,
        "status": new_status,
        "issue_type": issue.fields.issuetype.name,
    }

#---jql_query tool---
@mcp.tool(
    name="jql_query",
    description="Execute a JQL query and return the results."
)
def jql_query(
    jql: str = Field(description="The JQL query to execute")
) -> list[dict]:
    issues = jira.search_issues(jql)
    return [
        {
            "key": issue.key,
            "summary": issue.fields.summary,
            "status": issue.fields.status.name,
            "issue_type": issue.fields.issuetype.name,
        }
        for issue in issues
    ]

#---generate_summary tool---
@mcp.tool(
    name="generate_summary",
    description="Generate Jira project activity summary using changelog (true event-based tracking)."
)
def generate_summary(
    project_key: str = Field(description="The key of the Jira project"),
    hours: int = Field(default=24, description="Number of hours to consider"),
) -> dict:

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=hours)

    # Step 1: Get issues updated recently (fast index)
    jql = f"project = {project_key} AND updated >= -{hours}h"
    issues = jira.search_issues(jql, maxResults=100)

    events = []
    issue_summaries = []

    # Step 2: Expand changelog per issue
    for issue in issues:

        issue_detail = jira.issue(issue.key, expand="changelog")

        issue_summaries.append({
            "key": issue.key,
            "summary": issue.fields.summary,
            "status": issue.fields.status.name,
            "issue_type": issue.fields.issuetype.name,
        })

        changelog = issue_detail.changelog

        if not changelog or not hasattr(changelog, "histories"):
            continue

        # Step 3: Extract meaningful events
        for history in changelog.histories:

            created_time = datetime.strptime(
                history.created,
                "%Y-%m-%dT%H:%M:%S.%f%z"
            )

            # Step 4: filter last N hours only
            if created_time < cutoff:
                continue

            for item in history.items:

                event = {
                    "issue": issue.key,
                    "time": history.created,
                    "author": getattr(history.author, "displayName", None),
                    "field": item.field,
                    "from": getattr(item, "fromString", None),
                    "to": getattr(item, "toString", None),
                }

                # classify event type
                if item.field == "status":
                    event["type"] = "status_change"
                elif item.field == "assignee":
                    event["type"] = "assignee_change"
                elif item.field == "priority":
                    event["type"] = "priority_change"
                else:
                    event["type"] = "field_update"

                events.append(event)

    # Step 5: Aggregate insights
    event_types = defaultdict(int)
    issue_activity = defaultdict(int)

    for e in events:
        event_types[e["type"]] += 1
        issue_activity[e["issue"]] += 1

    # Step 6: Final structured output for Claude
    return {
        "project": project_key,
        "window_hours": hours,

        "summary_stats": {
            "total_events": len(events),
            "total_issues": len(issues),
            "event_breakdown": dict(event_types),
        },

        "issue_activity_counts": dict(issue_activity),

        "issues": issue_summaries,

        "events": events
    }

if __name__ == "__main__":
    mcp.run()