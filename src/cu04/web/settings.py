"""Preferencias del piloto y operaciones sobre credenciales del usuario local."""

from __future__ import annotations

import os
import stat
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from ..ollama import ClienteOllama, ErrorOllama, modelo_local
from .credential_store import CredentialStore, CredentialTarget
from .temporaries import exclusive_root

LEGACY_MODELS = {"ollama-light", "ollama-general", "llama-light", "llama-general"}
REDCAP_URLS = {"", "https://redcap-pruebas.invalid/api", "https://redcap-pruebas.invalid/api/"}
CREDENTIAL_TARGETS = ("redcap", "openrouter")


def default_settings_root() -> Path:
    if os.name == "nt":
        from .windows_storage import default_root

        return default_root().with_name("CU04-Settings")
    return Path.home() / ".config" / "cu04"


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class InferencePreferences(SettingsInput):
    mode: Literal["rules", "local", "api"] = "rules"
    runtime: Literal["ollama", "llama.cpp"] = "ollama"
    localModel: Annotated[str, Field(max_length=200)] = ""
    provider: Literal["openrouter"] = "openrouter"
    apiModel: Literal["api-light", "api-general"] = "api-light"

    @field_validator("localModel")
    @classmethod
    def migrate_model(cls, value):
        if value in LEGACY_MODELS:
            return ""
        if value and not modelo_local(value):
            raise ValueError("Identificador de modelo local no válido.")
        return value


class EstadoOllama(BaseModel):
    status: Literal["ready", "unavailable", "model_missing", "unsupported", "cloud_blocked"]
    models: list[str]
    message: str


def estado_ollama(ollama: ClienteOllama, preferences: PreferenceFile) -> EstadoOllama:
    seleccion = preferences.load().inference
    modelos = []
    try:
        modelos = ollama.modelos()
        if seleccion.mode == "local":
            if seleccion.runtime != "ollama":
                raise ErrorOllama("ollama_unsupported")
            ollama.comprobar_modelo(seleccion.localModel, instalados=modelos)
        else:
            ollama.comprobar_nube_desactivada()
    except ErrorOllama as error:
        estado = {
            "ollama_model_missing": "model_missing", "ollama_unsupported": "unsupported",
            "ollama_cloud_enabled": "cloud_blocked", "ollama_cloud_unverified": "cloud_blocked",
        }.get(error.codigo, "unavailable")
        return EstadoOllama(status=estado, models=modelos, message=str(error))
    return EstadoOllama(status="ready", models=modelos, message="Ollama local disponible.")


class RedcapPreferences(SettingsInput):
    url: Annotated[str, Field(max_length=128)] = ""

    @field_validator("url")
    @classmethod
    def check_url(cls, value):
        value = value.strip()
        if value not in REDCAP_URLS:
            raise ValueError("Destino REDCap fuera de la lista permitida.")
        return value


class Preferences(SettingsInput):
    inference: InferencePreferences
    redcap: RedcapPreferences


class CredentialUpdate(SettingsInput):
    action: Literal["configure", "replace"]
    secret: Annotated[SecretStr, Field(min_length=1, max_length=512)]

    @field_validator("secret")
    @classmethod
    def check_secret(cls, value):
        secret = value.get_secret_value()
        if any(not 33 <= ord(char) <= 126 for char in secret):
            raise ValueError("Formato de credencial no admitido.")
        return value


class CredentialStatuses(BaseModel):
    redcap: bool
    openrouter: bool


class CredentialStatus(BaseModel):
    configured: bool


class PreferencesUnavailable(Exception):
    pass


class CredentialStoreUnavailable(Exception):
    pass


class CredentialConflict(Exception):
    pass


class PreferenceFile:
    def __init__(self, root: Path):
        self.root = root
        self.file = root / "preferences.json"
        self.lock = Lock()

    def load(self) -> Preferences:
        try:
            with self.lock:
                if not self.root.exists() and not self.root.is_symlink():
                    return Preferences(inference=InferencePreferences(), redcap=RedcapPreferences())
                with exclusive_root(self.root):
                    try:
                        info = self.file.lstat()
                    except FileNotFoundError:
                        return Preferences(inference=InferencePreferences(), redcap=RedcapPreferences())
                    if not stat.S_ISREG(info.st_mode) or (
                        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    ):
                        raise PreferencesUnavailable
                    if os.name != "nt" and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600):
                        raise PreferencesUnavailable
                    with self.file.open("rb") as source:
                        payload = source.read(4097)
                        if len(payload) > 4096:
                            raise PreferencesUnavailable
                        return Preferences.model_validate_json(payload)
        except (OSError, RuntimeError, ValueError):
            raise PreferencesUnavailable from None

    def save(self, preferences: Preferences) -> None:
        try:
            with self.lock:
                self.root.parent.mkdir(parents=True, exist_ok=True)
                with exclusive_root(self.root):
                    # El archivo transitorio contiene solo preferencias ya validadas.
                    with NamedTemporaryFile(dir=self.root, prefix="preferences-", delete=False) as target:
                        pending = Path(target.name)
                        try:
                            target.write((preferences.model_dump_json(indent=2) + "\n").encode())
                            target.flush()
                            os.fsync(target.fileno())
                            target.close()
                            pending.replace(self.file)
                        finally:
                            target.close()
                            with suppress(FileNotFoundError):
                                pending.unlink()
        except (OSError, RuntimeError):
            raise PreferencesUnavailable from None


class Credentials:
    def __init__(self, store: CredentialStore):
        self.store = store
        self.lock = Lock()

    def status(self) -> CredentialStatuses:
        try:
            with self.lock:
                return CredentialStatuses(**{target: self.store.get(target) is not None
                                             for target in CREDENTIAL_TARGETS})
        except Exception:
            raise CredentialStoreUnavailable from None

    def update(self, target: CredentialTarget, change: CredentialUpdate) -> CredentialStatus:
        try:
            with self.lock:
                configured = self.store.get(target) is not None
                if configured != (change.action == "replace"):
                    raise CredentialConflict
                self.store.put(target, change.secret.get_secret_value())
                return CredentialStatus(configured=True)
        except CredentialConflict:
            raise
        except Exception:
            raise CredentialStoreUnavailable from None

    def remove(self, target: CredentialTarget) -> CredentialStatus:
        try:
            with self.lock:
                if self.store.get(target) is not None:
                    self.store.delete(target)
                return CredentialStatus(configured=False)
        except Exception:
            raise CredentialStoreUnavailable from None
