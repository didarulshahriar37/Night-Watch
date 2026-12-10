class ApiError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def missing() -> ApiError:
    return ApiError(400, "MISSING_FIELD")


def invalid() -> ApiError:
    return ApiError(400, "INVALID_FIELD")
