"""Entry point for GitHub Actions: triage the issue that was just opened."""
import json
import os

from triage import github
from triage.engine import Triager, comment


def main():
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        issue = github.normalize(json.load(f)["issue"])
    repo = os.environ["GITHUB_REPOSITORY"]
    token = os.environ.get("GITHUB_TOKEN")
    existing = [i for i in github.open_issues(repo, limit=100, token=token)
                if i["number"] != issue["number"]]
    result = Triager().triage([issue], existing)[0]
    print(json.dumps(result, indent=2))
    github.apply(repo, issue["number"], result["labels"], comment(result), token)


if __name__ == "__main__":
    main()
