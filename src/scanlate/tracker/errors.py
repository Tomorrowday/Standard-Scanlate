from __future__ import annotations


class AppError(Exception):
    status_code = 400

    def __init__(self, detail: str, status_code: int | None = None):
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class LockedContentError(AppError):
    status_code = 423


class JobCancelled(Exception):
    """Задачу отменил пользователь во время выполнения."""
