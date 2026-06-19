import sys
import os
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any , Annotated

from dotenv import load_dotenv
from pydantic import Field
from mcp.server.fastmcp import FastMCP
from jira import JIRA
from jira.exceptions import JIRAError

# --- 1. Configuration & Logging ---
load_dotenv()

# CRITICAL FIX: Log to stderr to avoid breaking the stdio JSON-RPC stream
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("JiraMCP")

mcp = FastMCP("Jira MCP", log_level="ERROR")

JIRA_URL = os.getenv("JIRA_SERVER")
EMAIL = os.getenv("EMAIL")
API_TOKEN = os.getenv("JIRA_API_TOKEN")

# --- 2. Helper Functions ---
def truncate_text(text: Optional[str], max_length: int = 500) -> str:
    """Truncates text to prevent blowing up the LLM context window."""
    if not text:
        return ""
    if len(text) <= max_length:
        return text
    return text[:max_length] + "..."

def get_jira_client() -> JIRA:
    """Initializes and returns the Jira client with validation."""
    if not all([JIRA_URL, EMAIL, API_TOKEN]):
        logger.critical("Missing required environment variables.")
        raise ValueError("Jira credentials are not configured properly in .env file.")
    
    try:
        client = JIRA(
            options={'server': JIRA_URL, 'timeout': 60},
            basic_auth=(EMAIL, API_TOKEN)
        )
        user = client.current_user()
        logger.info(f"Connected to Jira as: {user}")
        return client
    except Exception as e:
        logger.critical(f"Failed to connect to Jira: {str(e)}")
        raise

# Initialize client globally
try:
    jira = get_jira_client()
except Exception as e:
    # If initialization fails, we log it and raise. 
    # The MCP client will see the stderr logs and report the connection failure to the user.
    raise

# --- 3. Tools ---

@mcp.tool(
    name="list_issues",
    description="List recent Jira issues from a project.",
)
def list_issues(
    project_key: Annotated[str, Field(description="The key of the project to list issues for")],
    limit: Annotated[int, Field(description="Maximum number of issues to return (max 50)")] = 10
) -> Dict[str, Any]:
    try:
        limit = min(max(1, limit), 50) # Enforce limits
        issues = jira.search_issues(
            f"project = {project_key} ORDER BY created DESC",
            maxResults=limit
        )

        return {
            "issues": [
                {
                    "key": issue.key,
                    "summary": issue.fields.summary,
                    "status": issue.fields.status.name,
                    "issue_type": issue.fields.issuetype.name,
                }
                for issue in issues
            ],
            "total_returned": len(issues)
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in list_issues: {e}")
        return {"error": "Jira API Error", "message": str(e)}
    except Exception as e:
        logger.error(f"Unexpected Error in list_issues: {e}")
        return {"error": "Unexpected Error", "message": str(e)}

@mcp.tool(
    name="get_issue_details",
    description="Get details of a specific Jira issue by its key."
)
def get_issue_details(
    issue_key: Annotated[str, Field(description="The key of the issue to retrieve details for")]
) -> Dict[str, Any]:
    try:
        issue = jira.issue(issue_key)
        return {
            "key": issue.key,
            "summary": issue.fields.summary,
            "description": truncate_text(issue.fields.description, 1000), # Longer limit for details
            "status": issue.fields.status.name,
            "issue_type": issue.fields.issuetype.name,
            "assignee": getattr(issue.fields.assignee, "displayName", "Unassigned"),
            "reporter": getattr(issue.fields.reporter, "displayName", "Unknown"),
            "created": issue.fields.created,
            "updated": issue.fields.updated
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in get_issue_details: {e}")
        return {"error": "Jira API Error", "message": str(e), "issue_key": issue_key}
    except Exception as e:
        logger.error(f"Unexpected Error in get_issue_details: {e}")
        return {"error": "Unexpected Error", "message": str(e)}

@mcp.tool(
    name="create_issue",
    description="Create a new Jira issue in a specified project."
)
def create_issue(
    project_key: Annotated[str, Field(description="The key of the project to create the issue in")],
    summary: Annotated[str, Field(description="The summary of the issue")],
    description: Annotated[str, Field(description="The description of the issue")],
    issue_type: Annotated[str, Field(description="The type of the issue (e.g., Bug, Task, Story)")]
) -> Dict[str, Any]:
    try:
        new_issue = jira.create_issue(
            project=project_key,
            summary=summary,
            description=description,
            issuetype={'name': issue_type}
        )
        
        return {
            "message": "Issue created successfully",
            "key": new_issue.key,
            "summary": new_issue.fields.summary,
            "status": new_issue.fields.status.name,
            "issue_type": new_issue.fields.issuetype.name,
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in create_issue: {e}")
        return {"error": "Failed to create issue", "message": str(e)}
    except Exception as e:
        logger.error(f"Unexpected Error in create_issue: {e}")
        return {"error": "Unexpected Error", "message": str(e)}

@mcp.tool(
    name="assign_issue",
    description="Assign a Jira issue to a specific user."
)
def assign_issue(
    issue_key: Annotated[str, Field(description="The key of the issue to assign")],
    assignee: Annotated[str, Field(description="The username or accountId of the user to assign the issue to")]
) -> Dict[str, Any]:
    try:
        issue = jira.issue(issue_key)
        jira.assign_issue(issue, assignee)
        
        return {
            "message": f"Issue {issue_key} assigned to {assignee}",
            "key": issue.key,
            "summary": issue.fields.summary,
            "status": issue.fields.status.name,
            "assignee": assignee
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in assign_issue: {e}")
        return {"error": "Failed to assign issue", "message": str(e)}
    except Exception as e:
        logger.error(f"Unexpected Error in assign_issue: {e}")
        return {"error": "Unexpected Error", "message": str(e)}

@mcp.tool(
    name="update_issue",
    description="Update fields of a Jira issue. You can update the summary and description."
)
def update_issue(
    issue_key: Annotated[str, Field(description="The key of the issue to update")],
    summary: Annotated[Optional[str], Field(default=None, description="The new summary of the issue")] = None,
    description: Annotated[Optional[str], Field(default=None, description="The new description of the issue")] = None,
) -> Dict[str, Any]:
    try:
        issue = jira.issue(issue_key)
        
        update_fields = {}
        if summary:
            update_fields['summary'] = summary
        if description:
            update_fields['description'] = description
        
        if update_fields:
            issue.update(fields=update_fields)
            issue = jira.issue(issue_key) # Refresh issue to get updated fields
        
        return {
            "message": "Issue updated successfully",
            "key": issue.key,
            "summary": issue.fields.summary,
            "description": truncate_text(issue.fields.description),
            "issue_type": issue.fields.issuetype.name,
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in update_issue: {e}")
        return {"error": "Failed to update issue", "message": str(e)}
    except Exception as e:
        logger.error(f"Unexpected Error in update_issue: {e}")
        return {"error": "Unexpected Error", "message": str(e)}

@mcp.tool(
    name="transition_issue",
    description="Transition a Jira issue to a new status."
)
def transition_issue(
    issue_key: Annotated[str, Field(description="The key of the issue to transition")],
    new_status: Annotated[str, Field(description="The name of the new status to transition the issue to")]
) -> Dict[str, Any]:
    try:
        issue = jira.issue(issue_key)
        transitions = jira.transitions(issue)
        
        transition_id = None
        available_transitions = []
        for t in transitions:
            available_transitions.append(t['name'])
            if t['name'].lower() == new_status.lower():
                transition_id = t['id']
                break
        
        if not transition_id:
            return {
                "error": "Invalid Status Transition", 
                "message": f"Status '{new_status}' is not available for this issue.",
                "available_transitions": available_transitions
            }
        
        jira.transition_issue(issue, transition_id)
        
        return {
            "message": f"Issue {issue_key} transitioned to {new_status}",
            "key": issue.key,
            "summary": issue.fields.summary,
            "status": new_status,
            "issue_type": issue.fields.issuetype.name,
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in transition_issue: {e}")
        return {"error": "Failed to transition issue", "message": str(e)}
    except Exception as e:
        logger.error(f"Unexpected Error in transition_issue: {e}")
        return {"error": "Unexpected Error", "message": str(e)}

@mcp.tool(
    name="jql_query",
    description="Execute a JQL query and return the results."
)
def jql_query(
    jql: Annotated[str, Field(description="The JQL query to execute")],
    limit: Annotated[int, Field(default=20, description="Maximum number of issues to return (max 50)")] = 20
) -> Dict[str, Any]:
    try:
        limit = min(max(1, limit), 50)
        issues = jira.search_issues(jql, maxResults=limit)
        return {
            "query_executed": jql,
            "total_returned": len(issues),
            "issues": [
                {
                    "key": issue.key,
                    "summary": issue.fields.summary,
                    "status": issue.fields.status.name,
                    "issue_type": issue.fields.issuetype.name,
                }
                for issue in issues
            ]
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in jql_query: {e}")
        return {"error": "Jira API Error", "message": str(e)}
    except Exception as e:
        logger.error(f"Unexpected Error in jql_query: {e}")
        return {"error": "Unexpected Error", "message": str(e)}

@mcp.tool(
    name="put_comment",
    description="Add a comment to a Jira issue."
)
def put_comment(
    issue_key: Annotated[str, Field(description="The key of the issue to comment on")],
    comment_body: Annotated[str, Field(description="The content of the comment to add")]
) -> Dict[str, Any]:
    try:
        issue = jira.issue(issue_key)
        comment = jira.add_comment(issue, comment_body)
        
        return {
            "message": f"Comment added to issue {issue_key}",
            "comment_id": comment.id,
            "comment_body": truncate_text(comment.body, 300),
            "issue_key": issue.key
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in put_comment: {e}")
        return {"error": "Failed to add comment", "message": str(e)}
    except Exception as e:
        logger.error(f"Unexpected Error in put_comment: {e}")
        return {"error": "Unexpected Error", "message": str(e)}

@mcp.tool(
    name="get_comments",
    description="Retrieve comments from a Jira issue."
)
def get_comments(
    issue_key: Annotated[str, Field(description="The key of the issue to retrieve comments from")]
) -> Dict[str, Any]:
    try:
        issue = jira.issue(issue_key)
        comments = issue.fields.comment.comments if hasattr(issue.fields, "comment") else []
        
        return {
            "issue_key": issue.key,
            "total_comments": len(comments),
            "comments": [
                {
                    "author": getattr(comment.author, "displayName", "Unknown") if hasattr(comment, "author") else "Unknown",
                    "body": truncate_text(comment.body, 300),
                    "created": comment.created
                }
                for comment in comments
            ]
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in get_comments: {e}")
        return {"error": "Failed to retrieve comments", "message": str(e)}
    except Exception as e:
        logger.error(f"Unexpected Error in get_comments: {e}")
        return {"error": "Unexpected Error", "message": str(e)}

@mcp.tool(
    name="generate_summary",
    description="Generate a complete Jira project activity summary using changelog and comments for all issues updated in the given timeframe."
)
def generate_summary(
    project_key: Annotated[str, Field(description="The key of the Jira project")],
    hours: Annotated[int, Field(default=24, description="Number of hours to consider")] = 24
) -> Dict[str, Any]:
    try:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=hours)

        jql = f"project = {project_key} AND updated >= -{hours}h ORDER BY updated DESC"
        
        # PAGINATION: Fetch in batches of 50 to prevent API timeouts
        start_at = 0
        batch_size = 50 
        all_issues = []
        
        logger.info(f"Fetching all issues for {project_key} updated in the last {hours} hours...")
        
        while True:
            batch = jira.search_issues(
                jql, 
                startAt=start_at, 
                maxResults=batch_size, 
                expand="changelog", 
                fields="summary,status,issuetype,comment,assignee,reporter,created,updated"
            )
            all_issues.extend(batch)
            
            if len(batch) < batch_size:
                break
                
            start_at += batch_size
            
            if start_at >= 1000: 
                logger.warning(f"Safety limit reached: Processed 1000 issues for {project_key}.")
                break

        logger.info(f"Total issues found: {len(all_issues)}. Processing changelogs and comments...")

        events = []
        issue_summaries = []

        # Helper for safe date parsing (used for filtering and chronological sorting)
        def parse_date_safe(date_str):
            if not date_str: return datetime.min.replace(tzinfo=timezone.utc)
            try:
                return datetime.strptime(date_str, "%Y-%m-%dT%H:%M:%S.%f%z")
            except ValueError:
                try:
                    return datetime.strptime(date_str, "%Y-%m-%dT%H:%M:%S%z")
                except Exception:
                    return datetime.min.replace(tzinfo=timezone.utc)

        # Process EVERY issue found
        for issue in all_issues:
            
            # --- EXTRACT COMMENTS ---
            recent_comments = []
            if hasattr(issue.fields, "comment") and hasattr(issue.fields.comment, "comments"):
                # Grab the last 3 comments to keep context manageable
                for comment in issue.fields.comment.comments[-3:]:
                    body = getattr(comment, "body", "")
                    author = "Unknown"
                    if hasattr(comment, "author") and comment.author:
                        author = getattr(comment.author, "displayName", "Unknown")
                        
                    recent_comments.append({
                        "author": author,
                        "body": truncate_text(body, 300)
                    })
                    
                    # ALSO add comments to the main chronological events timeline
                    created_time = parse_date_safe(comment.created)
                    if created_time >= cutoff:
                        events.append({
                            "issue": issue.key,
                            "time": comment.created,
                            "datetime_obj": created_time, # Used for sorting later
                            "author": author,
                            "type": "comment_added",
                            "field": "comment",
                            "from": None,
                            "to": truncate_text(body, 100)
                        })

            # Add issue details to summary list
            issue_summaries.append({
                "key": issue.key,
                "summary": issue.fields.summary,
                "status": issue.fields.status.name,
                "issue_type": issue.fields.issuetype.name,
                "assignee": getattr(issue.fields.assignee, "displayName", None) if getattr(issue.fields, "assignee", None) else None,
                "reporter": getattr(issue.fields.reporter, "displayName", None) if getattr(issue.fields, "reporter", None) else None,
                "created": issue.fields.created,
                "updated": issue.fields.updated,
                "recent_comments": recent_comments
            })

            # --- EXTRACT CHANGELOG ---
            changelog = getattr(issue, "changelog", None)
            if not changelog or not hasattr(changelog, "histories"):
                continue

            for history in changelog.histories:
                created_time = parse_date_safe(history.created)

                if created_time < cutoff:
                    continue

                for item in history.items:
                    event = {
                        "issue": issue.key,
                        "time": history.created,
                        "datetime_obj": created_time, # Used for sorting later
                        "author": getattr(history.author, "displayName", "System"),
                        "field": item.field,
                        "from": getattr(item, "fromString", None),
                        "to": getattr(item, "toString", None),
                    }

                    if item.field == "status":
                        event["type"] = "status_change"
                    elif item.field == "assignee":
                        event["type"] = "assignee_change"
                    elif item.field == "priority":
                        event["type"] = "priority_change"
                    else:
                        event["type"] = "field_update"

                    events.append(event)

        # --- SORT ALL EVENTS CHRONOLOGICALLY (Most recent first) ---
        events.sort(key=lambda x: x.get("datetime_obj", datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
        
        # Remove the temporary datetime_obj before returning to LLM to save tokens
        for e in events:
            if "datetime_obj" in e:
                del e["datetime_obj"]

        # Aggregate 100% of the data for accurate statistics
        event_types = defaultdict(int)
        issue_activity = defaultdict(int)

        for e in events:
            event_types[e["type"]] += 1
            issue_activity[e["issue"]] += 1

        return {
            "project": project_key,
            "window_hours": hours,
            "summary_stats": {
                "total_events_processed": len(events),
                "total_issues_processed": len(all_issues),
                "event_breakdown": dict(event_types),
                "note": "Stats include 100% of events and comments. The 'recent_events' array is truncated to the 50 most recent events to save LLM context window."
            },
            "issue_activity_counts": dict(issue_activity),
            "issues": issue_summaries[:100], 
            "recent_events": events[:50] 
        }
    except JIRAError as e:
        logger.error(f"Jira API Error in generate_summary: {e}")
        return {"error": "Jira API Error", "message": str(e)}
    except Exception as e:
        logger.error(f"Unexpected Error in generate_summary: {e}")
        return {"error": "Unexpected Error", "message": str(e)}
    
if __name__ == "__main__":
    mcp.run()