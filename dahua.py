"""Isolate native SDK calls from Qt. stdin carries one login, stdout carries a status line followed by DHAV."""
import ctypes as c
import json
import os
from pathlib import Path
import sys
import threading

I, H, P, S = c.c_int, c.c_int64, c.c_void_p, c.c_char_p
Callback = c.CFUNCTYPE(None, H, c.c_uint, P, c.c_uint, I, P)


def library():
    # Only use a separately supplied vendor SDK, never another app's binaries.
    filename = 'dhnetsdk.dll' if sys.platform == 'win32' else 'libdhnetsdk.so'
    return Path(__file__).resolve().parent / 'sdk' / filename


def load():
    path = library()
    if not path.is_file() or c.sizeof(P) != 8:
        raise OSError
    os.chdir(path.parent)
    if sys.platform == 'win32':
        os.add_dll_directory(str(path.parent))
    sdk = c.CDLL(str(path))
    for name, result, args in [
        ('GetLastError', c.c_uint, []),
        ('Init', I, [P, P]), ('Cleanup', None, []),
        ('LoginEx2', H, [S, c.c_ushort, S, S, I, P, P, c.POINTER(I)]),
        ('Logout', I, [H]), ('RealPlayEx', H, [H, I, P, I]),
        ('SetRealDataCallBackEx', I, [H, Callback, P, c.c_uint]),
        ('StopRealPlayEx', I, [H])
    ]:
        fn = getattr(sdk, 'CLIENT_' + name)
        fn.restype, fn.argtypes = result, args
    return sdk


def stream(sdk, request, output):
    serial, user, password, sub = request
    login = play = 0
    finished = threading.Event()

    @Callback
    def receive(handle, kind, data, size, parameter, context):
        if kind == 0 and data and size:
            try:
                output.write(c.string_at(data, size))
                output.flush()
            except OSError:
                finished.set()

    try:
        info, error = c.create_string_buffer(4096), I()
        # EM_LOGIN_SPEC_CAP_P2P = 19. No automatic credential retries.
        login = sdk.CLIENT_LoginEx2(serial.encode(), 37777, user.encode(),
                                    password.encode(), 19, None, info, c.byref(error))
        if not login:
            code = sdk.CLIENT_GetLastError()
            output.write(f"FAIL {error.value} {code:08X}\n".encode("ascii"))
            output.flush()
            return 11 if error.value in (1, 2, 4, 5) else 12
        output.write(b"OK\n")
        output.flush()
        play = sdk.CLIENT_RealPlayEx(login, 0, None, 4 if sub else 0)
        if not play or not sdk.CLIENT_SetRealDataCallBackEx(play, receive, None, 1):
            return 13
        finished.wait()
        return 0
    finally:
        if play:
            sdk.CLIENT_StopRealPlayEx(play)
        if login:
            sdk.CLIENT_Logout(login)


def main():
    output = os.fdopen(os.dup(1), 'wb')
    os.dup2(2, 1)
    try:
        sdk = load()
        if not sdk.CLIENT_Init(None, None):
            return 10
    except (OSError, AttributeError):
        return 10
    try:
        if '--check' in sys.argv:
            return 0
        return stream(sdk, json.loads(sys.stdin.buffer.readline()), output)
    finally:
        sdk.CLIENT_Cleanup()


if __name__ == '__main__':
    sys.exit(main())
