"""
Thin wrapper around the Azure DevOps REST API (Work Items only).

Auth: Personal Access Token via HTTP Basic (empty username, PAT as password).
Docs: https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/
"""

import base64
from typing import Optional

import requests

API_VERSION = "7.1"


def _raise_with_body(resp: requests.Response) -> None:
    """Like resp.raise_for_status(), but includes the response body in the
    error message — Azure DevOps puts the actual reason (e.g. bad WIQL,
    invalid field, permission issue) in the JSON body, which plain
    raise_for_status() discards."""
    if resp.ok:
        return
    try:
        detail = resp.json()
    except ValueError:
        detail = resp.text
    raise requests.HTTPError(
        f"{resp.status_code} {resp.reason} for url {resp.url}\nBody: {detail}",
        response=resp,
    )


class AdoClient:
    def __init__(self, organization: str, project: str, pat: str):
        self.organization = organization
        self.project = project
        self.base_url = f"https://dev.azure.com/{organization}/{project}/_apis"

        token = base64.b64encode(f":{pat}".encode()).decode()
        self.headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
        }
        self.patch_headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json-patch+json",
        }

    def get_work_item(self, work_item_id: int, expand: str = "all") -> dict:
        url = f"{self.base_url}/wit/workitems/{work_item_id}"
        params = {"api-version": API_VERSION, "$expand": expand}
        resp = requests.get(url, headers=self.headers, params=params, timeout=30)
        _raise_with_body(resp)
        return resp.json()

    def query_wiql(self, wiql: str, top: Optional[int] = None) -> list:
        url = f"{self.base_url}/wit/wiql"
        params = {"api-version": API_VERSION}
        if top is not None:
            # Cap server-side via $top — without this, Azure DevOps evaluates
            # the *entire* unbounded result set before any client-side
            # slicing happens, and errors out past 20,000 matches even if
            # the caller only wanted a handful of results.
            params["$top"] = top
        resp = requests.post(
            url, headers=self.headers, params=params, json={"query": wiql}, timeout=30
        )
        _raise_with_body(resp)
        data = resp.json()
        return [item["id"] for item in data.get("workItems", [])]

    def get_work_items_batch(self, ids: list, fields: Optional[list] = None) -> list:
        if not ids:
            return []
        url = f"{self.base_url}/wit/workitems"
        params = {"api-version": API_VERSION, "ids": ",".join(str(i) for i in ids)}
        if fields:
            params["fields"] = ",".join(fields)
        resp = requests.get(url, headers=self.headers, params=params, timeout=30)
        _raise_with_body(resp)
        return resp.json().get("value", [])

    def create_work_item(self, work_item_type: str, patch_document: list) -> dict:
        url = f"{self.base_url}/wit/workitems/${work_item_type}"
        params = {"api-version": API_VERSION}
        resp = requests.post(
            url, headers=self.patch_headers, params=params, json=patch_document, timeout=30
        )
        _raise_with_body(resp)
        return resp.json()

    def update_work_item(self, work_item_id: int, patch_document: list) -> dict:
        url = f"{self.base_url}/wit/workitems/{work_item_id}"
        params = {"api-version": API_VERSION}
        resp = requests.patch(
            url, headers=self.patch_headers, params=params, json=patch_document, timeout=30
        )
        _raise_with_body(resp)
        return resp.json()
