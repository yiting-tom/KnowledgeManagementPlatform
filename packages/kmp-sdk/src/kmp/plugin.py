"""Pipeline plugin 介面（A1 第 5 節）。"""
from dataclasses import dataclass, field
from collections.abc import Callable, Iterable
from typing import Any, Literal, NotRequired, Protocol, TypedDict, TypeVar

from kmp.contract import Record, Support

T, R = TypeVar("T"), TypeVar("R")

Stage = Literal["acquire", "extract", "densify", "cluster", "synthesize", "compose"]


class Manifest(TypedDict):  # 5.1
    name: str
    version: str
    stage: Stage
    input_types: list[str]
    output_types: list[str]
    internal_types: NotRequired[list[str]]  # output_types 的子集：階段內部 type，其他階段讀不到
    deterministic: bool
    models: list[str]
    unit_of_work: Literal["document", "group", "project"]  # 5.4
    config_schema: NotRequired[dict[str, Any]]
    optional: NotRequired[bool]  # true 才能由 project 的設定關閉
    prompt_variables: NotRequired[list[str]]  # 設定中名為 prompt 的樣板可用的變數
    before: NotRequired[list[str]]  # 同階段、互相讀對方輸出的 plugin：列在這裡的排在自己之後 [D145]
    check_notes: NotRequired[dict[str, str]]  # Cluster 用：check 代碼 → 處理報告的說明。會發佈，只寫固定的文字 [D258]
    formats: NotRequired[list[str]]  # 只處理這些副檔名（小寫）的來源；document 單位時，其他文件對它沒有輸入 [D153]。project 單位時只過濾 core/source@1 [D295]


@dataclass
class Draft:  # 5.3：id、lineage.inputs_fp、lineage.locators、acl、version、state 由框架填寫
    type: str
    payload: dict[str, Any]
    support: list[Support]


@dataclass
class Dropped:
    input_id: str
    reason: str


@dataclass
class Proposal:
    replaces_id: str
    draft: Draft


@dataclass
class Check:
    level: Literal["error", "warning", "info"]  # info 只記錄，不影響審核狀態與執行狀態（3.5）
    code: str
    target: str
    detail: str = ""


@dataclass
class StageResult:
    outputs: list[Draft] = field(default_factory=list)
    dropped: list[Dropped] = field(default_factory=list)
    proposals: list[Proposal] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


class ModelHandle(Protocol):
    def call(self, model: str, messages: list[dict[str, Any]], *, cache: bool = True, **options: Any) -> Any: ...


class OcrLine(TypedDict):
    text: str
    bbox: list[float]  # x0, y0, x1, y1，正規化到 0–1（相對於送入的影像）
    confidence: float


class OcrHandle(Protocol):  # engine 須列在 manifest 的 models
    def read(self, engine: str, image: bytes, media_type: str) -> list[OcrLine]: ...
    # 影像中的表格 [D143]：[{bbox, rows, cols, header_rows, grid?, cells: [{row, col, rowspan, colspan, text, bbox, fill}]}]，bbox 與 grid 正規化到 0–1
    def table(self, engine: str, image: bytes, media_type: str) -> list[dict[str, Any]]: ...
    # 單頁文件的元素 [D153]：{width, height, ocr, items: [{ref, label, bbox, text?, level?, depth?, marker?, visible?, captions?, 表格另有 table 的欄位}]}
    def document(self, engine: str, data: bytes, media_type: str) -> dict[str, Any]: ...


class BlobHandle(Protocol):
    def read(self, record_id: str) -> bytes: ...
    def put(self, data: bytes, media_type: str) -> str: ...


class SourceHandle(Protocol):  # 僅 Acquire；skeleton 不提供
    def fetch(self, item: Any) -> bytes: ...


class StageContext(Protocol):  # 5.2：新增 handle 屬於 spec 變更
    model: ModelHandle
    ocr: OcrHandle
    blob: BlobHandle
    source: SourceHandle
    # 文字 -> 向量，每段文字一個，用平台的 embedding model（general-pipeline-formats design 9.1）。沒有設定 embedding 服務時是 None。
    # plugin 在它是 None 或不存在時（例如驗收測試的 fake driver）也要能完成。
    embed: Callable[[list[str]], list[list[float]]] | None

    def log(self, message: str, **fields: Any) -> None: ...
    def metric(self, name: str, value: float) -> None: ...
    # 對每個項目呼叫 fn，項目之間可能同時執行，結果依 items 的順序 [D151]。並行度由框架決定；plugin 不自己開執行緒。
    # fn 只回傳值，不改共用的狀態（例如往外層的清單 append）；任一項丟出例外時整個呼叫丟出同一個例外。
    def map(self, fn: Callable[[T], R], items: Iterable[T]) -> list[R]: ...


class Run(Protocol):  # plugin 套件須匯出名為 run 的函式
    def __call__(self, ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict[str, Any]) -> StageResult: ...
