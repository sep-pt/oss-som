"""Monthly participant retention for a GitHub repository using PyGithub.

Counts GitHub account activity in commits, issues, and pull requests.
"""

import argparse
import csv
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from dateutil.relativedelta import relativedelta
from github import Auth, Github

import logging
import sys

# Настраиваем общий обработчик для вывода
handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))

# Включаем DEBUG только для логгера библиотеки github
# github_logger = logging.getLogger("github")
# github_logger.setLevel(logging.DEBUG)
# github_logger.addHandler(handler)


def month_start(value: str) -> datetime:
    """Convert YYYY-MM to the first day of that month at 00:00 UTC."""
    return datetime.strptime(value, "%Y-%m").replace(tzinfo=timezone.utc)


def next_month(value: datetime) -> datetime:
    return value + relativedelta(months=1)


def to_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iter_months(start: datetime, stop: datetime):
    month = start
    while month < stop:
        yield month.strftime("%Y-%m")
        month = next_month(month)


def commit_date(commit) -> datetime | None:
    """Use committer date, falling back to author date."""
    raw = commit.commit
    if raw.committer is not None and raw.committer.date is not None:
        return raw.committer.date
    if raw.author is not None:
        return raw.author.date
    return None


def collect_activity(repo, start, stop, exclude_bots=False):
    active = defaultdict(set)  # YYYY-MM -> {stable GitHub user IDs}
    logins = {}               # user ID -> latest login seen
    commits_by_sha = {}       # SHA -> (author, committer, earliest activity time)

    def add(user, when):
        if user is None or when is None:
            return
        timestamp = to_utc(when)
        if not (start <= timestamp < stop):
            return

        login = user.login
        if exclude_bots and (
            getattr(user, "type", None) == "Bot"
            or login.lower().endswith("[bot]")
        ):
            return

        user_id = user.id  # stable across login renames
        active[timestamp.strftime("%Y-%m")].add(user_id)
        logins[user_id] = login

    def add_commit(commit, visible_since=None):
        """Attribute a commit to both its linked author and committer.

        For a PR created from a fork, changes made before PR creation are
        treated as visible to the target repository when the PR was opened.
        """
        timestamp = to_utc(commit_date(commit))
        if timestamp is None:
            return
        if visible_since is not None:
            timestamp = max(timestamp, to_utc(visible_since))

        # A SHA may appear on several branches / in several pull requests.
        # Keep its earliest known contribution time to avoid artificial retention
        # from repeatedly counting the same commit in different months.
        earlier = commits_by_sha.get(commit.sha)
        if earlier is None or timestamp < earlier[2]:
            commits_by_sha[commit.sha] = (
                commit.author, commit.committer, timestamp
            )

    print("1/3 Scanning commits in current branches...")
    for branch in repo.get_branches():
        print(f"  Branch: {branch.name}")
        for commit in repo.get_commits(sha=branch.name, since=start, until=stop):
            add_commit(commit)

    # Загрузка issues слишком медленная, нужно оптимизировать.
    # print("2/3 Scanning issues...")
    # for issue in repo.get_issues(state="all", sort="created", direction="asc"):
    #     if to_utc(issue.created_at) >= stop:
    #         break
    #     if issue.pull_request is not None:
    #         continue  # PRs are retrieved separately below

    #     add(issue.user, issue.created_at)

    #     for comment in issue.get_comments():
    #         add(comment.user, comment.created_at)

    #     for event in issue.get_events():
    #         if event.event == "closed":
    #             add(event.actor, event.created_at)

    #     # Fallback when no corresponding historical close event was returned.
    #     add(issue.closed_by, issue.closed_at)

    # такая же проблема с pull requests, слишком долго грузит
    # print("3/3 Scanning pull requests...")
    # for pull in repo.get_pulls(state="all", sort="created", direction="asc"):
    #     if to_utc(pull.created_at) >= stop:
    #         break

    #     add(pull.user, pull.created_at)

    #     # Regular discussion comments (same API family as issue comments)
    #     for comment in pull.get_issue_comments():
    #         add(comment.user, comment.created_at)

    #     # Inline comments attached to the diff
    #     for comment in pull.get_review_comments():
    #         add(comment.user, comment.created_at)

    #     # APPROVED, COMMENTED, CHANGES_REQUESTED, etc.
    #     for review in pull.get_reviews():
    #         if review.state.upper() != "PENDING":
    #             add(review.user, review.submitted_at)

    #     # Who actually closed or merged the PR (not its original author)
    #     for event in pull.get_issue_events():
    #         if event.event in {"closed", "merged"}:
    #             add(event.actor, event.created_at)

    #     # Explicit merger; safe to repeat, since we store user IDs in sets.
    #     add(pull.merged_by, pull.merged_at)

    #     # Include contributions made in PR branches, including forks.
    #     for commit in pull.get_commits():
    #         add_commit(commit, visible_since=pull.created_at)

    for author, committer, timestamp in commits_by_sha.values():
        add(author, timestamp)
        add(committer, timestamp)

    return active, logins


# Fixed column sets also allow writing an empty list with a CSV header.
RETENTION_FIELDS = [
    "month", "active_users", "retained_from_previous", "retention_pct",
    "lost_from_previous", "not_active_previous",
]
PARTICIPANT_FIELDS = ["month", "user_id", "login"]


def calculate_retention_list(active, start, stop) -> list[dict]:
    """Return monthly retention as a list of dictionaries (no I/O).

    Retention in month t is the share of active users from month t-1 who
    were also active in t. For the first month (or when t-1 has no users),
    retention is undefined and represented by None.
    """
    rows = []
    previous = None

    for month in iter_months(start, stop):
        current = active.get(month, set())
        if previous is None:
            retained = None
            retention_pct = None
            lost = None
            not_active_previous = None
        else:
            retained = len(previous & current)
            retention_pct = (
                round(100 * retained / len(previous), 2)
                if previous else None
            )
            lost = len(previous - current)
            not_active_previous = len(current - previous)

        rows.append({
            "month": month,
            "active_users": len(current),
            "retained_from_previous": retained,
            "retention_pct": retention_pct,
            "lost_from_previous": lost,
            "not_active_previous": not_active_previous,
        })
        previous = current

    return rows


def list_participants(active, logins, start, stop) -> list[dict]:
    """Return one dictionary per active GitHub account per month."""
    return [
        {"month": month, "user_id": user_id, "login": logins[user_id]}
        for month in iter_months(start, stop)
        for user_id in sorted(active.get(month, set()))
    ]


def save_csv(rows: list[dict], filepath: str | Path, fieldnames=None) -> Path:
    """Write an already calculated list of dictionaries to CSV.

    If rows can be empty, pass fieldnames to preserve the CSV header.
    """
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    if fieldnames is None:
        if not rows:
            raise ValueError("fieldnames must be provided for an empty list")
        fieldnames = list(rows[0].keys())

    with filepath.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    return filepath


def calculate_retention(repo_name: str, start: str, stop: str, exclude_bots=True):
    start_month = month_start(start)
    last_month = month_start(stop)
    
    if last_month < start_month:
        print("end must be greater than or equal to start")
        return None
    
    stop_month = next_month(last_month)
    
    token = os.getenv("GITHUB_API_TOKEN")
    if not token:
        print("Set the GITHUB_API_TOKEN environment variable")
        return None
    
    with Github(auth=Auth.Token(token), per_page=100) as client:
        repository = client.get_repo(repo_name)
        active, logins = collect_activity(
            repository, start_month, stop_month, exclude_bots=exclude_bots
        )
        retention_rows = calculate_retention_list(active, start_month, stop_month)

        return retention_rows

