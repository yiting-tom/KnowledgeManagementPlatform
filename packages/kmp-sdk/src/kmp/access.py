"""Access layer 介面（A1 7.2、7.3 節）。Skeleton 實作 query 與 trace，其餘只有簽名。"""
from typing import Any, Literal, NotRequired, Protocol, TypedDict

from kmp.contract import Envelope, Lineage

ArtifactRef = str  # "name"（跟隨 current）或 "name@version"（鎖定）
RequestId = str
ReportId = str


class RequestContext(TypedDict):  # 7.2：每個請求必帶
    principal: str
    access_project: str
    on_behalf_of: NotRequired[str]


class CatalogEntry(TypedDict):  # 欄位未定
    artifact: str


class AccessLayer(Protocol):  # 7.3
    def query(self, artifacts: list[ArtifactRef], request: dict[str, Any], *, review: Literal["any", "human-reviewed"] = "any") -> list[Envelope]: ...
    def trace(self, item_id: str) -> Lineage: ...
    def discover(self, filter: dict[str, Any]) -> list[CatalogEntry]: ...
    def request_grant(self, artifact: str, purpose: str) -> RequestId: ...
    def report(self, item_id: str, kind: str, note: str) -> ReportId: ...
