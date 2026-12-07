import enum


class SourceType(str, enum.Enum):
    webpage = "webpage"
    pdf = "pdf"
    youtube = "youtube"


class SourceStatus(str, enum.Enum):
    ok = "ok"
    failed = "failed"
    unchanged = "unchanged"


class ApplicationStatus(str, enum.Enum):
    queued = "queued"
    researching = "researching"
    ready = "ready"
    failed = "failed"


class ResourceType(str, enum.Enum):
    video = "video"
    pdf = "pdf"
    article = "article"


class TaskType(str, enum.Enum):
    learn = "learn"
    revise = "revise"
    mock_test = "mock_test"


class JobStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"


class NoticeType(str, enum.Enum):
    recruitment = "recruitment"
    result = "result"
    admit_card = "admit_card"
    exam_date_change = "exam_date_change"
    other = "other"
