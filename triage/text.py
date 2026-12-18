"""Cleaning for raw GitHub issue markdown."""
import re

COMMENT = re.compile(r"<!--.*?-->", re.S)          # issue-template instructions
CODE = re.compile(r"```.*?```", re.S)
IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
URL = re.compile(r"https?://\S+")


def clean(title, body=""):
    body = body if isinstance(body, str) else ""
    title = title if isinstance(title, str) else ""
    body = COMMENT.sub(" ", body)
    # keep the start of code blocks: error names are a strong signal
    body = CODE.sub(lambda m: " codeblock " + m.group(0)[3:303] + " ", body)
    body = IMAGE.sub(" image ", body)
    body = URL.sub(" url ", body)
    body = body.replace("_No response_", " ")
    # the title is repeated so it weighs more than one body line
    return f"{title} {title} {title}\n{body[:4000]}"
