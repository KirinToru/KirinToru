import datetime
import os
from pathlib import Path
import sys
import requests
from dateutil import relativedelta
from lxml import etree

REPO_ROOT = Path(__file__).resolve().parent
USER_NAME = os.environ.get("USER_NAME", "KirinToru")
USER_EMAIL = os.environ.get("USER_EMAIL", "maxdom2604@gmail.com").lower()
TOKEN = os.environ.get("ACCESS_TOKEN") or os.environ.get("GITHUB_TOKEN")
BIRTHDAY = datetime.date(2006, 4, 26)
API_URL = "https://api.github.com/graphql"


def run_graphql(query: str, variables: dict) -> dict:
    headers = {"Authorization": f"bearer {TOKEN}"}
    resp = requests.post(
        API_URL,
        json={"query": query, "variables": variables},
        headers=headers,
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"GraphQL HTTP {resp.status_code}: {resp.text}")
    payload = resp.json()
    if "errors" in payload:
        raise RuntimeError(f"GraphQL error: {payload['errors']}")
    return payload["data"]


def format_uptime(birth_date: datetime.date) -> str:
    today = datetime.date.today()
    diff = relativedelta.relativedelta(today, birth_date)
    parts = [
        f"{diff.years} {'year' if diff.years == 1 else 'years'}",
        f"{diff.months} {'month' if diff.months == 1 else 'months'}",
        f"{diff.days} {'day' if diff.days == 1 else 'days'}",
    ]
    return " " + ", ".join(parts)


def fetch_profile_stats() -> dict:
    repo_query = """
    query($login: String!, $cursor: String) {
      user(login: $login) {
        repositories(first: 100, after: $cursor, ownerAffiliations: [OWNER]) {
          totalCount
          pageInfo { hasNextPage endCursor }
          nodes {
            nameWithOwner
            releases { totalCount }
            defaultBranchRef { name }
          }
        }
        repositoriesContributedTo(
          first: 1
          includeUserRepositories: false
          contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, REPOSITORY]
        ) {
          totalCount
        }
      }
    }
    """

    repos = []
    cursor = None
    total_repos = 0
    contributed_extra = 0

    while True:
        data = run_graphql(repo_query, {"login": USER_NAME, "cursor": cursor})["user"]
        repo_conn = data["repositories"]
        total_repos = repo_conn["totalCount"]
        contributed_extra = data["repositoriesContributedTo"]["totalCount"]
        repos.extend(r for r in repo_conn["nodes"] if r)
        if not repo_conn["pageInfo"]["hasNextPage"]:
            break
        cursor = repo_conn["pageInfo"]["endCursor"]

    total_releases = sum(r["releases"]["totalCount"] for r in repos)
    total_commits = 0
    total_additions = 0
    total_deletions = 0

    commit_query = """
    query($owner: String!, $name: String!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        defaultBranchRef {
          target {
            ... on Commit {
              history(first: 100, after: $cursor) {
                pageInfo { hasNextPage endCursor }
                nodes {
                  additions
                  deletions
                  author {
                    email
                    user { login }
                  }
                }
              }
            }
          }
        }
      }
    }
    """

    for repo in repos:
        if not repo.get("defaultBranchRef"):
            continue
        owner, name = repo["nameWithOwner"].split("/", 1)
        c_cursor = None
        while True:
            cdata = run_graphql(
                commit_query, {"owner": owner, "name": name, "cursor": c_cursor}
            )
            repo_obj = cdata.get("repository")
            if not repo_obj:
                break
            branch = repo_obj.get("defaultBranchRef")
            if not branch or not branch.get("target"):
                break
            history = branch["target"]["history"]
            for commit in history["nodes"]:
                if not commit:
                    continue
                author = commit.get("author") or {}
                user_obj = author.get("user") or {}
                login = (user_obj.get("login") or "").lower()
                email = (author.get("email") or "").lower()
                if login == USER_NAME.lower() or email == USER_EMAIL:
                    total_commits += 1
                    total_additions += commit["additions"]
                    total_deletions += commit["deletions"]
            if not history["pageInfo"]["hasNextPage"]:
                break
            c_cursor = history["pageInfo"]["endCursor"]

    return {
        "uptime": format_uptime(BIRTHDAY),
        "repos": total_repos,
        "contributed": total_repos + contributed_extra,
        "releases": total_releases,
        "commits": total_commits,
        "additions": total_additions,
        "deletions": total_deletions,
        "loc_net": max(0, total_additions - total_deletions),
    }


def set_text(root: etree._Element, elem_id: str, text: str) -> None:
    el = root.find(f".//*[@id='{elem_id}']")
    if el is not None:
        el.text = text


def set_justified(root: etree._Element, elem_id: str, new_text: str, total_len: int) -> None:
    set_text(root, elem_id, new_text)
    just_len = max(0, total_len - len(new_text))
    if just_len <= 1:
        dots = " "
    elif just_len == 2:
        dots = "  "
    else:
        dots = " " + ("." * (just_len - 2)) + " "
    set_text(root, f"{elem_id}_dots", dots)


def update_svg(svg_path: Path, stats: dict) -> None:
    parser = etree.XMLParser(remove_blank_text=False)
    tree = etree.parse(str(svg_path), parser)
    root = tree.getroot()

    repo_s = f"{stats['repos']:,}"
    contrib_s = f"{stats['contributed']:,}"
    release_s = f"{stats['releases']:,}"
    commit_s = f"{stats['commits']:,}"
    loc_s = f"{stats['loc_net']:,}"
    add_s = f"+{stats['additions']:,}"
    del_s = f"-{stats['deletions']:,}"

    set_text(root, "age_data", stats["uptime"])
    set_text(root, "contrib_data", contrib_s)
    set_justified(root, "repo_data", repo_s, 10 - len(contrib_s))
    set_justified(root, "release_data", release_s, 12)
    set_justified(root, "commit_data", commit_s, 48)
    set_justified(root, "loc_data", loc_s, 35 - len(add_s) - len(del_s))
    set_text(root, "loc_add", add_s)
    set_text(root, "loc_del", del_s)

    tree.write(str(svg_path), encoding="utf-8", xml_declaration=True)


def main() -> None:
    if not TOKEN:
        print(
            "Missing ACCESS_TOKEN or GITHUB_TOKEN environment variable.",
            file=sys.stderr,
        )
        sys.exit(1)
    stats = fetch_profile_stats()
    for svg_name in ("dark_mode.svg", "light_mode.svg"):
        update_svg(REPO_ROOT / svg_name, stats)
    print("Updated SVGs successfully:", stats)


if __name__ == "__main__":
    main()
