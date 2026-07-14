"""
Azure DevOps MCP server — work items only (create, read, update, list).

Fully generic: organization, project, and PAT are all supplied via
environment variables (AZURE_DEVOPS_ORG, AZURE_DEVOPS_PROJECT,
AZURE_DEVOPS_PAT). None of them are hardcoded or defaulted, so this
package carries no reference to any specific organization or project.

NOTE: all @mcp.tool() definitions live above the __main__ block on purpose —
if a tool is defined after mcp.run() is called, FastMCP never registers it.
"""

import os
from typing import Optional

from mcp.server.fastmcp import FastMCP

from .ado_client import AdoClient

REQUIRED_ENV_VARS = ("AZURE_DEVOPS_ORG", "AZURE_DEVOPS_PROJECT", "AZURE_DEVOPS_PAT")


def _load_config() -> tuple[str, str, str]:
    values = {name: os.environ.get(name, "") for name in REQUIRED_ENV_VARS}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise RuntimeError(
            "Missing required environment variable(s): "
            f"{', '.join(missing)}. Set AZURE_DEVOPS_ORG (e.g. 'my-org'), "
            "AZURE_DEVOPS_PROJECT (e.g. 'my-project'), and AZURE_DEVOPS_PAT "
            "(a Personal Access Token with 'Work Items: Read & Write' scope) "
            "in the env block of your MCP client's config."
        )
    return values["AZURE_DEVOPS_ORG"], values["AZURE_DEVOPS_PROJECT"], values["AZURE_DEVOPS_PAT"]


ORGANIZATION, PROJECT, PAT = _load_config()
client = AdoClient(organization=ORGANIZATION, project=PROJECT, pat=PAT)

mcp = FastMCP("azure-devops-work-items")


def _simplify(work_item: dict) -> dict:
    fields = work_item.get("fields", {})
    assigned_to = fields.get("System.AssignedTo") or {}
    return {
        "id": work_item.get("id"),
        "url": (work_item.get("_links", {}).get("html", {}) or {}).get("href"),
        "title": fields.get("System.Title"),
        "type": fields.get("System.WorkItemType"),
        "state": fields.get("System.State"),
        "assigned_to": assigned_to.get("displayName"),
        "area_path": fields.get("System.AreaPath"),
        "iteration_path": fields.get("System.IterationPath"),
        "tags": fields.get("System.Tags"),
        "description": fields.get("System.Description"),
        "created_date": fields.get("System.CreatedDate"),
        "changed_date": fields.get("System.ChangedDate"),
    }


def _wiql_escape(value: str) -> str:
    """Escape single quotes for safe interpolation into a WIQL string literal."""
    return value.replace("'", "''")


@mcp.tool()
def ado_get_work_item(work_item_id: int) -> dict:
    """Get a single Azure DevOps work item by its numeric ID."""
    item = client.get_work_item(work_item_id)
    return _simplify(item)


@mcp.tool()
def ado_list_work_items(
    state: Optional[str] = None,
    work_item_type: Optional[str] = None,
    assigned_to: Optional[str] = None,
    area_path: Optional[str] = None,
    custom_filter: Optional[str] = None,
    top: int = 50,
) -> list:
    """
    List work items in the configured project (set via AZURE_DEVOPS_PROJECT),
    optionally filtered by state (e.g. 'Active', 'New', 'Closed'), work
    item type (e.g. 'Bug', 'Task', 'User Story', 'Epic'), assignee (display
    name or email), or area_path (e.g. 'MyProject\\SubArea' — matches that
    area and any sub-areas under it). Returns up to `top` items, most
    recently changed first.

    For anything not covered by the parameters above (sprint/iteration,
    tags, priority, custom fields, date ranges, OR-logic, etc.), pass a raw
    WIQL WHERE-clause fragment via `custom_filter` — it is ANDed together
    with the other filters. Reference fields by their WIQL name in square
    brackets. Examples:
      - Sprint:        "[System.IterationPath] UNDER 'MyProject\\\\Sprint 24'"
      - Priority:      "[Microsoft.VSTS.Common.Priority] = 1"
      - Tags:          "[System.Tags] CONTAINS 'urgent'"
      - Date range:    "[System.CreatedDate] >= '2026-06-01'"
      - OR-logic:      "([System.Tags] CONTAINS 'urgent' OR [Microsoft.VSTS.Common.Priority] = 1)"
    String literals inside custom_filter must use single quotes; escape a
    literal single quote by doubling it ('').
    """
    conditions = [f"[System.TeamProject] = '{_wiql_escape(PROJECT)}'"]
    if state:
        conditions.append(f"[System.State] = '{_wiql_escape(state)}'")
    if work_item_type:
        conditions.append(f"[System.WorkItemType] = '{_wiql_escape(work_item_type)}'")
    if assigned_to:
        conditions.append(f"[System.AssignedTo] = '{_wiql_escape(assigned_to)}'")
    if area_path:
        conditions.append(f"[System.AreaPath] UNDER '{_wiql_escape(area_path)}'")
    if custom_filter:
        conditions.append(f"({custom_filter})")

    wiql = (
        "SELECT [System.Id] FROM WorkItems "
        f"WHERE {' AND '.join(conditions)} "
        "ORDER BY [System.ChangedDate] DESC"
    )
    ids = client.query_wiql(wiql, top=top)
    items = client.get_work_items_batch(ids)
    return [_simplify(item) for item in items]


@mcp.tool()
def ado_create_work_item(
    work_item_type: str,
    title: str,
    description: Optional[str] = None,
    assigned_to: Optional[str] = None,
    area_path: Optional[str] = None,
    iteration_path: Optional[str] = None,
    tags: Optional[str] = None,
) -> dict:
    """
    Create a new Azure DevOps work item in the configured project.
    work_item_type is e.g. 'Bug', 'Task', 'User Story', 'Epic'.
    area_path/iteration_path default to the project root if omitted.
    tags is a semicolon-separated string, e.g. 'urgent;client-facing'.
    """
    patch = [{"op": "add", "path": "/fields/System.Title", "value": title}]
    if description:
        patch.append({"op": "add", "path": "/fields/System.Description", "value": description})
    if assigned_to:
        patch.append({"op": "add", "path": "/fields/System.AssignedTo", "value": assigned_to})
    if area_path:
        patch.append({"op": "add", "path": "/fields/System.AreaPath", "value": area_path})
    if iteration_path:
        patch.append(
            {"op": "add", "path": "/fields/System.IterationPath", "value": iteration_path}
        )
    if tags:
        patch.append({"op": "add", "path": "/fields/System.Tags", "value": tags})

    item = client.create_work_item(work_item_type, patch)
    return _simplify(item)


@mcp.tool()
def ado_update_work_item(
    work_item_id: int,
    title: Optional[str] = None,
    state: Optional[str] = None,
    description: Optional[str] = None,
    assigned_to: Optional[str] = None,
    area_path: Optional[str] = None,
    iteration_path: Optional[str] = None,
    tags: Optional[str] = None,
) -> dict:
    """
    Update fields on an existing Azure DevOps work item. Only fields you
    provide are changed; everything else is left as-is.
    """
    field_map = {
        "System.Title": title,
        "System.State": state,
        "System.Description": description,
        "System.AssignedTo": assigned_to,
        "System.AreaPath": area_path,
        "System.IterationPath": iteration_path,
        "System.Tags": tags,
    }
    patch = [
        {"op": "add", "path": f"/fields/{field}", "value": value}
        for field, value in field_map.items()
        if value is not None
    ]
    if not patch:
        raise ValueError("Provide at least one field to update.")

    item = client.update_work_item(work_item_id, patch)
    return _simplify(item)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
