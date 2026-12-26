#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""alert.py - the brain-images job failed: open one GitHub issue, or add to the open one (DEV-440).

Run by the workflow brain-images. From the environment: GITHUB_TOKEN (issues: write), GITHUB_REPOSITORY,
RUN_URL, CODE and DIFFERS (outputs of check_images.py, empty if the check never ran), ASSIGNEE (optional,
so that somebody is notified), TEST (not empty = a trial of the alarm, DEV-449: own title, says so). The issue is PUBLIC: it says which image differs and links the run, nothing else.
"""
import json
import os
import sys
import urllib.request

TITLE = "brain-images: the check of the published brain images failed"
TEST_TITLE = "TEST, no real alarm: " + TITLE       # its own title: a real failure never ends up in a test issue


def text(code, differs, run_url, test=""):
    """The body of the issue or comment."""
    try:
        found = [str(x) for x in json.loads(differs)]
    except (ValueError, TypeError):
        found = []
    if found:
        what = "**A PUBLISHED IMAGE DIFFERS.** Release, file and what differs:\n\n" + "\n".join("- `%s`" % x.replace("`", "'") for x in found[:30])
        if len(found) > 30:
            what += "\n- and %d more" % (len(found) - 30)
        what += "\n\nDo not download these files until this is cleared up."
    elif code == "1":
        what = "**ERROR IN THE LISTS.** The check reported an error that concerns no single image. The run shows it."
    else:
        what = "**COULD NOT CHECK.** The check could not run to the end, so the published images are NOT checked."
    if found and code != "1":
        what += "\n\nThe check also did not run to the end: other images may be unchecked."
    if test:
        what = "**This is a test of the alarm.** The fault was made on purpose, no published file was changed. " \
               "A real alarm would say:\n\n---\n\n" + what + "\n\n---"
    return "%s\n\nRun: %s" % (what, run_url)


def api(method, path, body=None):
    req = urllib.request.Request("https://api.github.com" + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"User-Agent": "noknok-image-check", "Accept": "application/vnd.github+json",
                                          "Authorization": "Bearer " + os.environ["GITHUB_TOKEN"]})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def report(repo, body, assignee=None, api=api, title=TITLE):
    """Number of the issue that now says it."""
    # only an issue this workflow opened: anybody can open one with the same title
    mine = api("GET", "/repos/%s/issues?state=open&creator=github-actions%%5Bbot%%5D&per_page=100" % repo)
    for i in mine:
        if i["title"] == title and "pull_request" not in i:
            api("POST", "/repos/%s/issues/%d/comments" % (repo, i["number"]), {"body": body})
            return i["number"]
    new = {"title": title, "body": body}
    if assignee:
        new["assignees"] = [assignee]       # GitHub drops a name it cannot assign, the issue is still opened
    return api("POST", "/repos/%s/issues" % repo, new)["number"]


def main():
    e = os.environ
    test = e.get("TEST", "")
    body = text(e.get("CODE", ""), e.get("DIFFERS", ""), e.get("RUN_URL", ""), test)
    print("issue %d" % report(e["GITHUB_REPOSITORY"], body, e.get("ASSIGNEE"), title=TEST_TITLE if test else TITLE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
