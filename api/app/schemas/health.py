from pydantic import BaseModel


class HealthData(BaseModel):
    status: str
    sqlite_reachable: bool
    files_root_writable: bool
    sqlite_path: str
    app_env: str
    schema_ok: bool | None = None
    disk_free_mb: float | None = None
