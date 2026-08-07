"""企业信息域错误。"""

from app.core.errors import AppError


class EnterpriseUploadError(AppError):
    def __init__(self, message: str = "企业资料上传失败") -> None:
        super().__init__(message=message, code=40087, http_status=400)
