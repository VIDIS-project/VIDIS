"""Credenciales de CU-04 mediante los almacenes nativos permitidos."""

import sys
from typing import Literal, Protocol

CredentialTarget = Literal["redcap", "openrouter"]

_SERVICES = {"redcap": "CU04/Web/REDCap", "openrouter": "CU04/Web/OpenRouter"}
_ACCOUNT = "CU04"


class CredentialStore(Protocol):
    def get(self, target: CredentialTarget) -> str | None: ...
    def put(self, target: CredentialTarget, secret: str) -> None: ...
    def delete(self, target: CredentialTarget) -> None: ...


def _linux_backend():
    import secretstorage
    from keyring.backends.SecretService import Keyring
    from secretstorage.exceptions import ItemNotFoundException

    class PersistentSecretService(Keyring):
        appid = "CU04"

        def get_preferred_collection(self):
            connection = secretstorage.dbus_init()
            try:
                collection = secretstorage.get_collection_by_alias(connection, "default")
                try:
                    transient = secretstorage.get_collection_by_alias(connection, "session").collection_path
                except ItemNotFoundException:
                    transient = "/org/freedesktop/secrets/collection/session"
                if collection.collection_path == transient or collection.is_locked():
                    raise RuntimeError("Secret Service requiere una colección persistente desbloqueada.")
                return collection
            except Exception:
                connection.close()
                raise

        def unlock(self, item):
            if item.is_locked():
                raise RuntimeError("La credencial está bloqueada en Secret Service.")

    return PersistentSecretService()


def _windows_backend():
    import win32cred
    from keyring.backends.Windows import WinVaultKeyring

    class LocalWinVault(WinVaultKeyring):
        def set_password(self, service, username, password):
            # CredWrite sustituye el destino sin guardar la credencial anterior en un alias.
            win32cred.CredWrite({
                "Type": win32cred.CRED_TYPE_GENERIC,
                "TargetName": service,
                "UserName": username,
                "CredentialBlob": password,
                "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            }, 0)

    backend = LocalWinVault()
    if not backend.priority:
        raise RuntimeError("El Administrador de credenciales no está disponible.")
    return backend


def _native_backend():
    # No se usa el selector de keyring ni su configuración de entorno o plugins.
    if sys.platform == "linux":
        return _linux_backend()
    if sys.platform == "win32":
        return _windows_backend()
    raise RuntimeError("Sistema operativo sin almacén admitido.")


class NativeCredentialStore:
    def get(self, target):
        return _native_backend().get_password(_SERVICES[target], _ACCOUNT)

    def put(self, target, secret):
        _native_backend().set_password(_SERVICES[target], _ACCOUNT, secret)

    def delete(self, target):
        _native_backend().delete_password(_SERVICES[target], _ACCOUNT)
