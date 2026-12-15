"""Frente HTTP de preferencias y estados de credenciales."""

import asyncio

from fastapi import APIRouter, Depends, Request

from ..ollama import ClienteOllama
from .credential_store import CredentialTarget
from .presentation import ErrorResponse
from .settings import Credentials, CredentialStatus, CredentialStatuses, CredentialUpdate, EstadoOllama, PreferenceFile, Preferences, estado_ollama


def settings_routes(authorized, preferences: PreferenceFile, credentials: Credentials, ollama: ClienteOllama) -> APIRouter:
    router = APIRouter(
        prefix="/api/settings", tags=["Ajustes"], dependencies=[Depends(authorized)],
        responses={status: {"model": ErrorResponse} for status in (401, 403, 503)},
    )

    async def perform(request: Request, operation, *args):
        return await asyncio.get_running_loop().run_in_executor(request.app.state.settings_worker, operation, *args)

    @router.get("/preferences")
    async def load_preferences(request: Request) -> Preferences:
        return await perform(request, preferences.load)

    @router.put("/preferences", status_code=204, responses={
        status: {"model": ErrorResponse} for status in (413, 422)
    })
    async def save_preferences(request: Request, values: Preferences):
        await perform(request, preferences.save, values)

    @router.get("/ollama")
    async def ollama_status(request: Request) -> EstadoOllama:
        return await perform(request, estado_ollama, ollama, preferences)

    @router.get("/credentials")
    async def credential_statuses(request: Request) -> CredentialStatuses:
        return await perform(request, credentials.status)

    @router.put("/credentials/{target}", responses={
        status: {"model": ErrorResponse} for status in (409, 413, 422)
    })
    async def update_credential(request: Request, target: CredentialTarget, change: CredentialUpdate) -> CredentialStatus:
        return await perform(request, credentials.update, target, change)

    @router.delete("/credentials/{target}", responses={422: {"model": ErrorResponse}})
    async def remove_credential(request: Request, target: CredentialTarget) -> CredentialStatus:
        return await perform(request, credentials.remove, target)

    return router
