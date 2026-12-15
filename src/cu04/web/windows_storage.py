"""Raíz por usuario con DACL protegida y exclusión mutua Win32."""

from contextlib import ExitStack, contextmanager
from pathlib import Path

import ntsecuritycon
import pywintypes
import win32api
import win32con
import win32file
import win32security
import winerror
from win32com.shell import shell, shellcon


def default_root() -> Path:
    return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_LOCAL_APPDATA, None, 0)) / "CU04-Web"


def _user_sid():
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        sid, _ = win32security.GetTokenInformation(token, win32security.TokenUser)
        return sid
    finally:
        token.Close()


def _validate_root(handle, sid):
    attributes = win32file.GetFileInformationByHandle(handle)[0]
    if not attributes & win32con.FILE_ATTRIBUTE_DIRECTORY or attributes & win32con.FILE_ATTRIBUTE_REPARSE_POINT:
        raise RuntimeError("La raíz temporal debe ser un directorio privado sin enlaces.")
    security = win32security.GetSecurityInfo(
        handle, win32security.SE_FILE_OBJECT,
        win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION,
    )
    control, _ = security.GetSecurityDescriptorControl()
    dacl = security.GetSecurityDescriptorDacl()
    expected_ace = ((win32security.ACCESS_ALLOWED_ACE_TYPE, win32security.OBJECT_INHERIT_ACE |
                     win32security.CONTAINER_INHERIT_ACE), ntsecuritycon.FILE_ALL_ACCESS, sid)
    if (security.GetSecurityDescriptorOwner() != sid or not control & win32security.SE_DACL_PROTECTED
            or dacl is None or dacl.GetAceCount() != 1 or dacl.GetAce(0) != expected_ace):
        raise RuntimeError("La raíz temporal debe tener una DACL protegida y exclusiva del usuario actual.")


@contextmanager
def exclusive_root(root: Path):
    try:
        sid = _user_sid()
        sid_text = win32security.ConvertSidToStringSid(sid)
        attributes = win32security.SECURITY_ATTRIBUTES()
        attributes.SECURITY_DESCRIPTOR = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
            f"O:{sid_text}D:P(A;OICI;FA;;;{sid_text})", 1,
        )
        try:
            win32file.CreateDirectory(str(root), attributes)
        except pywintypes.error as error:
            if error.winerror != winerror.ERROR_ALREADY_EXISTS:
                raise

        with ExitStack() as handles:
            directory = win32file.CreateFile(
                str(root), ntsecuritycon.READ_CONTROL | ntsecuritycon.FILE_READ_ATTRIBUTES,
                win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE,
                None, win32con.OPEN_EXISTING,
                win32file.FILE_FLAG_BACKUP_SEMANTICS | win32file.FILE_FLAG_OPEN_REPARSE_POINT, None,
            )
            handles.callback(directory.Close)
            _validate_root(directory, sid)
            try:
                lock = win32file.CreateFile(
                    str(root / "server.lock"), win32con.GENERIC_READ | win32con.GENERIC_WRITE, 0,
                    None, win32con.OPEN_ALWAYS, win32file.FILE_FLAG_OPEN_REPARSE_POINT, None,
                )
            except pywintypes.error as error:
                if error.winerror == winerror.ERROR_SHARING_VIOLATION:
                    raise RuntimeError("Ya hay un servidor del piloto usando el directorio temporal.") from None
                raise
            handles.callback(lock.Close)
            flags = win32file.GetFileInformationByHandle(lock)[0]
            if flags & win32con.FILE_ATTRIBUTE_REPARSE_POINT:
                raise RuntimeError("El bloqueo temporal no admite enlaces.")
            yield
    except pywintypes.error:
        raise RuntimeError("No se pudo garantizar el almacenamiento temporal privado de Windows.") from None
