from fastapi import APIRouter, Depends, Query, Request
from starlette.concurrency import run_in_threadpool

from strategy_lab import uploads
from strategy_lab.api.files_models import (
    DeletedFile,
    UploadedFile,
    UploadedFilesResponse,
)
from strategy_lab.api.params import usage_error, valid_text

router = APIRouter()


def _single_name(request: Request, name: str = Query(...)) -> str:
    if len(request.query_params.getlist("name")) != 1:
        raise usage_error("name", "Query parameter 'name' must appear once.")
    return valid_text(name, "name")


async def _stream_body(request: Request, session: uploads.UploadSession) -> int:
    handle = await run_in_threadpool(open, session.raw_path, "wb")
    total = 0
    try:
        async for chunk in request.stream():
            if not chunk:
                continue
            total += len(chunk)
            if total > uploads.MAX_UPLOAD_BYTES:
                raise uploads.file_too_large()
            await run_in_threadpool(handle.write, chunk)
    finally:
        await run_in_threadpool(handle.close)
    return total


@router.post(
    "/instruments/{instrument}/files",
    response_model=UploadedFile,
    status_code=201,
)
async def upload_file(
    request: Request,
    instrument: str,
    name: str = Depends(_single_name),
) -> UploadedFile:
    file_name = uploads.normalize_name(name)
    session = await run_in_threadpool(
        uploads.begin_upload, request.app.state.root, instrument, file_name
    )
    try:
        size_bytes = await _stream_body(request, session)
        payload = await run_in_threadpool(uploads.publish_upload, session, size_bytes)
    except BaseException:
        uploads.close_upload(session)
        raise
    await run_in_threadpool(uploads.close_upload, session)
    return UploadedFile(**payload)


@router.get(
    "/instruments/{instrument}/files",
    response_model=UploadedFilesResponse,
)
def list_files(request: Request, instrument: str) -> UploadedFilesResponse:
    payload = uploads.list_files(request.app.state.root, instrument)
    return UploadedFilesResponse(**payload)


@router.delete(
    "/instruments/{instrument}/files/{file}",
    response_model=DeletedFile,
)
def delete_file(request: Request, instrument: str, file: str) -> DeletedFile:
    payload = uploads.delete_file(request.app.state.root, instrument, file)
    return DeletedFile(**payload)
