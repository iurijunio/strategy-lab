from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request

from strategy_lab.api.models import (
    ConfigPatchBody,
    ConfigResetBody,
    ConfigResponse,
    ConfigsResponse,
)
from strategy_lab.config import commands
from strategy_lab.errors import SlabError

router = APIRouter()


def _single_name(request: Request, name: str = Query(...)) -> str:
    if len(request.query_params.getlist("name")) != 1:
        raise _usage("Query parameter 'name' must appear once.", "name")
    return name


@router.get("/configs", response_model=ConfigsResponse)
def list_configs(request: Request) -> ConfigsResponse:
    return ConfigsResponse(**commands.list_configs(request.app.state.root))


@router.get("/config", response_model=ConfigResponse)
def show_config(
    request: Request,
    name: str = Depends(_single_name),
) -> ConfigResponse:
    return ConfigResponse(**commands.show_config(request.app.state.root, name))


@router.get("/config/schema")
def schema_config(
    request: Request,
    name: str = Depends(_single_name),
) -> dict[str, Any]:
    return commands.schema_config(request.app.state.root, name)


@router.patch("/config", response_model=ConfigResponse)
def patch_config(
    request: Request,
    name: str = Depends(_single_name),
    body: ConfigPatchBody = Body(...),
) -> ConfigResponse:
    payload = commands.patch_config(
        request.app.state.root,
        name,
        body.changes,
    )
    return ConfigResponse(**payload)


@router.post("/config/reset", response_model=ConfigResponse)
def reset_config(
    request: Request,
    name: str = Depends(_single_name),
    body: ConfigResetBody = Body(...),
) -> ConfigResponse:
    fields = _reset_fields(body)
    if fields is None:
        payload = commands.reset_config(request.app.state.root, name)
    else:
        payload = commands.reset_config(request.app.state.root, name, fields)
    return ConfigResponse(**payload)


def _reset_fields(body: ConfigResetBody) -> list[str] | None:
    if "fields" not in body.model_fields_set:
        return None
    if body.fields is None or not body.fields:
        raise _usage("'fields' must be a non-empty list of field names.", "fields")
    return body.fields


def _usage(message: str, field: str | None = None) -> SlabError:
    return SlabError(
        "usage_error",
        message,
        "Check the request parameters and body.",
        field=field,
    )
