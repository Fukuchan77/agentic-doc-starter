"""Domain errors for the document service."""

from __future__ import annotations


class DomainError(Exception):
    """Base error mapped to a structured HTTP error response."""

    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message


class UnsupportedFileType(DomainError):  # noqa: N818 - public contract name
    """Raised when an uploaded file has an extension outside the allowlist."""

    def __init__(self, message: str = "Unsupported file type.") -> None:
        super().__init__(code="UNSUPPORTED_FILE_TYPE", status=415, message=message)


class ContentTypeMismatch(DomainError):  # noqa: N818 - public contract name
    """Raised when uploaded file bytes do not match the declared extension."""

    def __init__(
        self,
        message: str = "Uploaded file content does not match its extension.",
    ) -> None:
        super().__init__(code="CONTENT_TYPE_MISMATCH", status=415, message=message)


class UploadTooLarge(DomainError):  # noqa: N818 - public contract name
    """Raised when an uploaded file exceeds the configured byte limit."""

    def __init__(self, message: str = "Uploaded file exceeds configured size limit.") -> None:
        super().__init__(code="FILE_TOO_LARGE", status=413, message=message)
