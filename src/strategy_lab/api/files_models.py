from pydantic import BaseModel


class UploadedFile(BaseModel):
    instrument: str
    file: str
    candles: int
    first_candle: str
    last_candle: str
    size_bytes: int


class UploadedFileItem(BaseModel):
    file: str
    candles: int | None
    first_candle: str | None
    last_candle: str | None
    size_bytes: int
    error: str | None


class UploadedFilesResponse(BaseModel):
    instrument: str
    files: list[UploadedFileItem]


class DeletedFile(BaseModel):
    instrument: str
    file: str
    deleted: bool
