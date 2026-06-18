from jira import JIRA
from dotenv import load_dotenv
import os

load_dotenv()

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

print("\nProjects:")
for project in jira.projects():
    print(project.key, "-", project.name)

issues = jira.search_issues(
    "project = SAM1 ORDER BY created DESC",
    maxResults=10
)

print("Issues found:", len(issues))

for issue in issues:
    print(issue.key, "-", issue.fields.summary)