"""共用契約的資料形狀（A1 第 1、4、6、7.1 節）。線上就是 JSON，所以用 TypedDict。"""
from typing import Any, Literal, NotRequired, TypedDict

Classification = Literal["A", "B", "C", "property"]
CLASSIFICATION_ORDER: tuple[Classification, ...] = ("A", "B", "C", "property")  # 由高到低（1.4）
State = Literal["active", "stale", "tombstoned"]  # 1.6
ReviewAction = Literal["approve", "reject", "correct", "adjudicate"]  # 第 4 節
ReviewStatus = Literal["human-reviewed", "auto-passed", "flagged"]  # 第 4 節第 4 點


class Locator(TypedDict):  # 1.3
    page: int  # 容器（頁、投影片、工作表）的序號，從 1 起算；沒有容器的檔案為 1
    kind: NotRequired[Literal["page", "slide", "sheet", "document"]]  # 容器的種類，未填視為 page
    region: NotRequired[list[float]]  # x0, y0, x1, y1，正規化到 0–1
    range: NotRequired[str]  # 格狀容器內的儲存格範圍，例如 B2:D9
    order: NotRequired[int]  # 容器內的閱讀順序
    anchor: NotRequired[str]  # 格式原生的定位，框架不解讀
    label: NotRequired[str]  # 頁層級、給人看的位置說明（例「第 120 行起」、sheet 名稱）。同一頁的 locator 都相同，合併時保留。page 只用來排序與分組
    grid: NotRequired[dict[str, list[float]]]  # 表格的格線位置 {"xs", "ys"}，正規化；看不到的列不列出
    line: NotRequired[list[float]]  # 線條的起點與終點 x0, y0, x1, y1，正規化；有箭頭時終點是箭頭所指的一端


class Support(TypedDict):
    id: str
    rev: int
    locator: NotRequired[Locator]  # 指向來源版本時必填
    within: NotRequired[dict[str, Any]]  # 指向上游 record 時選填：把位置縮小到它的一部分（region、range），例如表格的一列 [D139]


class SourceLocator(Locator):  # 多帶來源版本的 id
    source: str


class RecordLineage(TypedDict):
    support: list[Support]  # plugin 宣告
    inputs_fp: NotRequired[str]  # 框架記錄：實際輸入集合（id 清單）的雜湊，清單存在 project 的 input_sets 表 [D195]
    inputs: NotRequired[list[str]]  # 舊紀錄（D195 之前）直接帶清單，讀取時兩種都要接受
    locators: list[SourceLocator]  # 框架記錄：沿 support 走到來源版本所得的位置，不計入 id 與指紋


class Acl(TypedDict):  # 1.4
    project: str
    classification: Classification


class Producer(TypedDict):
    plugin: str
    plugin_version: str
    cfg: NotRequired[str]  # 生效設定的雜湊，框架填寫
    model: NotRequired[str]  # 由 gateway 回報，plugin 不得自填


class Version(TypedDict):  # 1.5
    rev: int
    at: str
    producer: Producer
    fingerprint: str  # 1.2


class Record(TypedDict):  # 第 1 節
    id: str
    type: str
    payload: dict[str, Any]
    lineage: RecordLineage
    acl: Acl
    version: Version
    state: State


class ReviewRecord(TypedDict):  # 第 4 節
    target_id: str
    fingerprint: str
    action: ReviewAction
    value: NotRequired[Any]  # correct、adjudicate 時必填
    reason: str
    reviewer: str
    at: str


class Composer(TypedDict):
    plugin: str
    plugin_version: str


class ArtifactVersion(TypedDict):  # 第 6 節
    artifact: str
    version: str
    snapshot: str
    composer: Composer
    cfg: dict[str, Any]


class EnvelopeArtifact(TypedDict):
    name: str
    version: str


class Envelope(TypedDict):  # 7.1
    item_id: str
    artifact: EnvelopeArtifact
    content: Any
    classification: Classification
    source_project: str
    review: Literal["human-reviewed", "auto-passed"]
    state: Literal["active", "stale"]
    locators: list[SourceLocator]
    retained: NotRequired[list[str]]  # 內容有一部分來自作者保留、但不在畫面上的內容時，列出種類


class LineageRecord(TypedDict):
    id: str
    type: str
    rev: int


class LineageSource(TypedDict):
    source: str
    locator: Locator


class Lineage(TypedDict):  # 7.3 第 5 點
    records: list[LineageRecord]
    sources: list[LineageSource]
