"""Query the issue fields of an org once per run."""

from __future__ import annotations

import functools
from typing import Any

from llm_prompts.github import api

ORG_FIELDS = """
query($o: String!) {
  organization(login: $o) {
    issueFields(first: 50) {
      nodes {
        __typename
        ... on IssueFieldMultiSelect { id name options { id name } }
        ... on IssueFieldNumber { id name }
        ... on IssueFieldDate { id name }
        ... on IssueFieldSingleSelect { id name options { id name } }
      }
    }
  }
}
"""


@functools.cache
def issue_field_nodes(owner: str) -> list[dict[str, Any]]:
    """Return the issue field nodes of ``owner``, queried once per owner."""
    nodes: list[dict[str, Any]] = api.graphql(ORG_FIELDS, {"o": owner})["organization"][
        "issueFields"
    ]["nodes"]
    return nodes
