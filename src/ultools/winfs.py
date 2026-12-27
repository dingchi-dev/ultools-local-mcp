"""Windows 句柄级文件系统验证层。

设计要点（与设计文档 V5.1 一致）：
1. 一律先打开句柄，再用 GetFinalPathNameByHandleW 取「权威路径」并校验；
   不把 Path.resolve() / os.stat(path) 当作安全依据。
2. 目录枚举使用 GetFileInformationByHandleEx(FileIdExtdDirectoryInfo=19)，
   枚举对象由此绑定到已校验的句柄，不存在「按路径重新打开」的替换窗口。
3. ERROR_MORE_DATA 时只扩容、不重启（绝不使用 Restart 类 20），并做跨批去重。
4. 不可验证即拒绝（fail-closed），不猜测、不放行。

本模块只做 OS 层；路径白/黑名单与敏感名由 policy 通过 verify 回调注入，
以避免循环导入。
"""
from __future__ import annotations

import ctypes
import os
import struct
from collections.abc import Callable, Iterator
from ctypes import wintypes

from . import errors
from .schemas import DirEntry, VerifiedHandle

# ---------------------------------------------------------------------------
# Win32 常量
# ---------------------------------------------------------------------------
GENERIC_READ = 0x80000000
FILE_SHARE_ALL = 0x01 | 0x02 | 0x04          # READ | WRITE | DELETE
OPEN_EXISTING = 3

FILE_FLAG_BACKUP_SEMANTICS = 0x02000000      # 打开目录所必需
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000    # 打开链接本身而非目标

FILE_ATTRIBUTE_DIRECTORY = 0x00000010
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400

# GetFileInformationByHandleEx 类别
FILE_INFO_CLASS_FILE_ID_EXTD_DIR_INFO = 19   # ★ 唯一允许使用的枚举类别
FILE_INFO_CLASS_FILE_ID_EXTD_DIR_RESTART = 20  # ★ 禁止使用（会导致重复计数）

ERROR_NO_MORE_FILES = 18
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_MORE_DATA = 234
ERROR_FILE_NOT_FOUND = 2
ERROR_PATH_NOT_FOUND = 3
ERROR_ACCESS_DENIED = 5

# FILE_ID_EXTD_DIR_INFO 固定头部长度
_ID_EXTD_HDR = 88

_BUF_MIN = 64 * 1024
_BUF_MAX = 4 * 1024 * 1024

_INVALID_HANDLE = ctypes.c_void_p(-1).value


# ---------------------------------------------------------------------------
# 结构体与 API 绑定
# ---------------------------------------------------------------------------
class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", wintypes.FILETIME),
        ("ftLastAccessTime", wintypes.FILETIME),
        ("ftLastWriteTime", wintypes.FILETIME),
        ("dwVolumeSerialNumber", wintypes.DWORD),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("nNumberOfLinks", wintypes.DWORD),
        ("nFileIndexHigh", wintypes.DWORD),
        ("nFileIndexLow", wintypes.DWORD),
    ]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

_k32.GetLongPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
_k32.GetLongPathNameW.restype = wintypes.DWORD


def long_path(path: str) -> str:
    """Expand existing 8.3 names in a policy root without following a junction."""
    if "~" not in path:
        return path
    # A denied child may not exist yet. Expand its existing parent as well.
    head, tail = path, []
    buf = ctypes.create_unicode_buffer(32768)
    while "~" in head:
        length = _k32.GetLongPathNameW(head, buf, len(buf))
        if 0 < length < len(buf):
            return os.path.join(buf.value, *reversed(tail))
        parent, name = os.path.split(head)
        if not name or head == parent:
            break
        tail.append(name)
        head = parent
    return path


_k32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]
_k32.CreateFileW.restype = wintypes.HANDLE

_k32.GetFinalPathNameByHandleW.argtypes = [
    wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD,
]
_k32.GetFinalPathNameByHandleW.restype = wintypes.DWORD

_k32.GetFileInformationByHandle.argtypes = [
    wintypes.HANDLE, ctypes.POINTER(BY_HANDLE_FILE_INFORMATION),
]
_k32.GetFileInformationByHandle.restype = wintypes.BOOL

_k32.GetFileInformationByHandleEx.argtypes = [
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
]
_k32.GetFileInformationByHandleEx.restype = wintypes.BOOL

_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CloseHandle.restype = wintypes.BOOL

_k32.SetFilePointer.argtypes = [
    wintypes.HANDLE, wintypes.LONG, ctypes.POINTER(wintypes.LONG), wintypes.DWORD,
]
_k32.SetFilePointer.restype = wintypes.DWORD

_k32.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong, ctypes.c_void_p, wintypes.DWORD]
_k32.SetFilePointerEx.restype = wintypes.BOOL

_k32.ReadFile.argtypes = [
    wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
]
_k32.ReadFile.restype = wintypes.BOOL


# ---------------------------------------------------------------------------
# 基础封装
# ---------------------------------------------------------------------------
def _check_handle(h: int) -> int:
    if h in (None, 0, _INVALID_HANDLE, -1):
        err = ctypes.get_last_error()
        # 区分「确实不存在」与「无法验证」：前者是可解释的普通失败，
        # 后者属于 fail-closed 场景，必须让调用方知道"不是路径写错，而是不可信"。
        if err in (ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND):
            raise errors.NotFoundError(errors.E_NOT_FOUND, "路径不存在")
        if err == ERROR_ACCESS_DENIED:
            raise errors.PolicyError(
                errors.E_PATH_DENIED, "操作系统拒绝访问该路径"
            )
        raise errors.PolicyError(
            errors.E_PATH_UNVERIFIABLE,
            f"CreateFileW 失败 (GetLastError={err})",
        )
    return int(h)


def _create_handle(path: str, *, is_dir: bool, open_reparse: bool) -> int:
    flags = 0
    if is_dir:
        flags |= FILE_FLAG_BACKUP_SEMANTICS
    if open_reparse:
        flags |= FILE_FLAG_OPEN_REPARSE_POINT
    h = _k32.CreateFileW(
        path,
        GENERIC_READ,
        FILE_SHARE_ALL,
        None,
        OPEN_EXISTING,
        flags,
        None,
    )
    return _check_handle(h)


def _final_path(h: int) -> str:
    """取句柄对应的最终规范化路径（权威路径）。"""
    size = 32768
    buf = ctypes.create_unicode_buffer(size)
    n = _k32.GetFinalPathNameByHandleW(wintypes.HANDLE(h), buf, size, 0)
    if n == 0:
        raise errors.PolicyError(
            errors.E_PATH_UNVERIFIABLE,
            f"GetFinalPathNameByHandleW 失败 (GetLastError={ctypes.get_last_error()})",
        )
    if n > size:
        raise errors.PolicyError(
            errors.E_PATH_UNVERIFIABLE,
            f"路径过长 (需要 {n} 个字符)",
        )
    p = buf.value
    # \\?\UNC\server\share -> \\server\share
    if p.startswith("\\\\?\\UNC\\"):
        p = "\\\\" + p[len("\\\\?\\UNC\\"):]
    elif p.startswith("\\\\?\\"):
        p = p[len("\\\\?\\"):]
    return p


def _file_info(h: int) -> BY_HANDLE_FILE_INFORMATION:
    info = BY_HANDLE_FILE_INFORMATION()
    if not _k32.GetFileInformationByHandle(wintypes.HANDLE(h), ctypes.byref(info)):
        raise errors.PolicyError(
            errors.E_PATH_UNVERIFIABLE,
            f"GetFileInformationByHandle 失败 (GetLastError={ctypes.get_last_error()})",
        )
    return info


def _require_file_id(info: BY_HANDLE_FILE_INFORMATION) -> None:
    """卷不支持文件 ID 时无法做对象同一性保证 -> 拒绝。"""
    if info.nFileIndexHigh == 0 and info.nFileIndexLow == 0:
        raise errors.PolicyError(
            errors.E_PATH_UNVERIFIABLE,
            "该卷未提供文件 ID（nFileIndex 为 0），无法保证对象同一性",
        )


def _build_handle(h: int, *, fd: int | None, verify: Callable[[str], None]) -> VerifiedHandle:
    real = _final_path(h)
    verify(real)                                  # 白名单/黑名单/敏感名（权威路径）
    info = _file_info(h)
    _require_file_id(info)

    attrs = info.dwFileAttributes
    if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
        raise errors.PolicyError(
            errors.E_PATH_REPARSE_DETECTED,
            "目标是重解析点（junction / 符号链接）",
            hint="本工具不跟随任何链接",
        )
    if info.nNumberOfLinks > 1:
        raise errors.PolicyError(
            errors.E_PATH_HARDLINK_DENIED,
            f"目标存在 {info.nNumberOfLinks} 个硬链接",
            hint="硬链接可绕过路径检查，已一律拒绝",
        )

    return VerifiedHandle(
        handle=h,
        fd=fd,
        real_path=real,
        volume_serial=int(info.dwVolumeSerialNumber),
        file_index_high=int(info.nFileIndexHigh),
        file_index_low=int(info.nFileIndexLow),
        attributes=int(attrs),
        nlinks=int(info.nNumberOfLinks),
        is_dir=bool(attrs & FILE_ATTRIBUTE_DIRECTORY),
    )


def close_handle(vh: VerifiedHandle) -> None:
    if vh.handle and vh.fd is None:
        _k32.CloseHandle(wintypes.HANDLE(vh.handle))
        vh.handle = 0  # type: ignore[misc]


def read_range(vh: VerifiedHandle, offset: int, count: int) -> bytes:
    """Seek and read without reopening a path or loading earlier chunks."""
    if vh.is_dir:
        raise errors.PolicyError(errors.E_IS_A_DIRECTORY, "目标是目录")
    if not _k32.SetFilePointerEx(vh.handle, offset, None, 0):
        raise errors.ArgsError(errors.E_BAD_ARGS, "无法定位到指定字节")
    buf, read = ctypes.create_string_buffer(count), wintypes.DWORD()
    if not _k32.ReadFile(vh.handle, buf, count, ctypes.byref(read), None):
        raise errors.ToolError(errors.E_INTERNAL, "分段读取失败")
    return buf.raw[:read.value]


def read_all_from_handle(vh: VerifiedHandle, *, max_bytes: int) -> bytes:
    """从**已校验的句柄**读取内容（不按路径二次打开）。

    超过 max_bytes 时抛 E_TOO_LARGE（不做静默截断）。
    """
    if vh.is_dir:
        raise errors.PolicyError(errors.E_IS_A_DIRECTORY, "目标是目录，无法读取内容")

    # 复位到开头
    low = wintypes.LONG(0)
    _k32.SetFilePointer(wintypes.HANDLE(vh.handle), 0, ctypes.byref(low), 0)  # FILE_BEGIN

    chunks: list[bytes] = []
    total = 0
    buf = ctypes.create_string_buffer(65536)
    read = wintypes.DWORD(0)

    while True:
        ok = _k32.ReadFile(
            wintypes.HANDLE(vh.handle), buf, len(buf), ctypes.byref(read), None
        )
        if not ok:
            raise errors.ToolError(
                errors.E_INTERNAL,
                f"ReadFile 失败 (GetLastError={ctypes.get_last_error()})",
            )
        if read.value == 0:
            break
        total += read.value
        if total > max_bytes:
            raise errors.ToolError(
                errors.E_TOO_LARGE,
                f"文件超过读取上限 {max_bytes} 字节",
                hint="请用 ult_fs_read_chunk 分段读取文本或提高策略上限",
            )
        chunks.append(buf.raw[: read.value])
    return b"".join(chunks)


# ---------------------------------------------------------------------------
# 对外：打开并验证
# ---------------------------------------------------------------------------
def open_dir_verified(path: str, *, verify: Callable[[str], None]) -> VerifiedHandle:
    """打开目录句柄并完成权威校验。失败即抛 PolicyError。"""
    h = 0
    try:
        h = _create_handle(path, is_dir=True, open_reparse=True)
        vh = _build_handle(h, fd=None, verify=verify)
        if not vh.is_dir:
            raise errors.PolicyError(errors.E_NOT_A_DIRECTORY, "目标不是目录")
        return vh
    except BaseException:
        if h:
            _k32.CloseHandle(wintypes.HANDLE(h))
        raise


def open_file_verified(path: str, *, verify: Callable[[str], None]) -> VerifiedHandle:
    """打开文件句柄并完成权威校验。"""
    h = 0
    try:
        h = _create_handle(path, is_dir=False, open_reparse=True)
        vh = _build_handle(h, fd=None, verify=verify)
        if vh.is_dir:
            raise errors.PolicyError(errors.E_IS_A_DIRECTORY, "目标是目录")
        return vh
    except BaseException:
        if h:
            _k32.CloseHandle(wintypes.HANDLE(h))
        raise


def create_new_file_verified(
    parent_real_path: str,
    name: str,
    *,
    verify: Callable[[str], None],
) -> tuple[int, VerifiedHandle]:
    """在**已验证的父目录真实路径**下原子新建文件，创建后再做权威校验。

    返回 (fd, VerifiedHandle)。失败会关闭 fd 并尽量回滚已创建的文件。
    O_CREAT|O_EXCL 保证：要么我们新建成功，要么操作根本没发生（不会覆盖）。
    限制：父目录按路径定位，存在极短窗口；校验失败时会回滚并报错。
    """
    target = os.path.join(parent_real_path, name)
    try:
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise errors.ExistsError(errors.E_EXISTS, "目标已存在，本工具不覆盖") from exc
    except OSError as exc:
        raise errors.PolicyError(errors.E_PATH_UNVERIFIABLE, f"创建失败: {exc}") from exc

    created = target
    try:
        import msvcrt  # 仅 Windows

        h = msvcrt.get_osfhandle(fd)
        vh = _build_handle(int(h), fd=fd, verify=verify)

        # 校验：必须落在已验证的父目录之下
        parent_norm = os.path.normcase(os.path.abspath(parent_real_path))
        real_norm = os.path.normcase(os.path.abspath(vh.real_path))
        if os.path.dirname(real_norm) != parent_norm:
            raise errors.PolicyError(
                errors.E_PATH_RACE_DETECTED,
                "创建位置与已验证父目录不一致",
            )
        return fd, vh
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        # 回滚：O_EXCL 保证这是我们刚创建的文件
        try:
            if os.path.exists(created):
                os.unlink(created)
        except OSError as exc:
            raise errors.ToolError(
                errors.E_ROLLBACK_FAILED,
                f"回滚删除失败，可能残留: {created} ({exc})",
            ) from exc
        raise


# ---------------------------------------------------------------------------
# 目录枚举（按句柄，不按路径）
# ---------------------------------------------------------------------------
def _parse_batch(raw: bytes) -> Iterator[tuple[str, int, bytes, int]]:
    """解析 FILE_ID_EXTD_DIR_INFO 变长链表。

    产出 (name, attributes, file_id_16B, size)。
    """
    off = 0
    total = len(raw)
    while off + _ID_EXTD_HDR <= total:
        next_off = struct.unpack_from("<I", raw, off + 0)[0]
        # FILE_ID_EXTD_DIR_INFO 固定偏移（已核对）
        #   0   NextEntryOffset  ULONG
        #   40  EndOfFile        LARGE_INTEGER
        #   56  FileAttributes   ULONG
        #   60  FileNameLength   ULONG (字节数)
        #   72  FileId           FILE_ID_128
        #   88  FileName         WCHAR[]
        eof = struct.unpack_from("<Q", raw, off + 40)[0]
        attrs = struct.unpack_from("<I", raw, off + 56)[0]
        name_len = struct.unpack_from("<I", raw, off + 60)[0]
        file_id = bytes(raw[off + 72 : off + 88])
        name_bytes = raw[off + _ID_EXTD_HDR : off + _ID_EXTD_HDR + name_len]
        try:
            name = name_bytes.decode("utf-16-le", "surrogatepass")
        except UnicodeDecodeError:
            name = name_bytes.decode("utf-16-le", "replace")

        yield name, attrs, file_id, int(eof)

        if next_off == 0:
            break
        off += next_off


def enumerate_dir(
    vh: VerifiedHandle,
    *,
    rel_prefix: tuple[str, ...],
    is_sensitive: Callable[[tuple[str, ...]], bool],
    max_entries: int,
) -> tuple[list[DirEntry], int, bool]:
    """按句柄枚举目录。

    返回 (条目列表, 被敏感规则过滤的计数, 是否截断)。
    - 扩容不重启（只使用类别 19）
    - 跨批去重（FileId + Name）
    - 过滤项只计数，不输出名称
    """
    buf_size = _BUF_MIN
    buf = ctypes.create_string_buffer(buf_size)

    items: list[DirEntry] = []
    filtered = 0
    last_id: bytes | None = None
    last_name: str | None = None
    truncated = False

    while True:
        ok = _k32.GetFileInformationByHandleEx(
            wintypes.HANDLE(vh.handle),
            FILE_INFO_CLASS_FILE_ID_EXTD_DIR_INFO,      # ★ 恒为 19
            buf,
            buf_size,
        )
        if ok:
            got_any = False
            for name, attrs, fid, size in _parse_batch(buf.raw[:buf_size]):
                got_any = True
                # FILE_ID_EXTD_DIR_INFO 原生包含 "." 与 ".."，调用方一律不需要
                if name in (".", ".."):
                    continue
                # 跨批去重
                if fid == last_id and name == last_name:
                    continue
                last_id, last_name = fid, name

                if is_sensitive(rel_prefix + (name,)):
                    filtered += 1
                    continue

                items.append(
                    DirEntry(
                        name=name,
                        attributes=attrs,
                        file_id=fid,
                        size=size if not (attrs & FILE_ATTRIBUTE_DIRECTORY) else None,
                    )
                )
                if len(items) >= max_entries:
                    truncated = True
                    return items, filtered, truncated
            if not got_any:
                # 返回 TRUE 但没有条目：防御性退出，避免死循环
                return items, filtered, truncated
            continue

        err = ctypes.get_last_error()
        if err == ERROR_NO_MORE_FILES:
            return items, filtered, truncated

        if err in (ERROR_MORE_DATA, ERROR_INSUFFICIENT_BUFFER):
            if buf_size >= _BUF_MAX:
                raise errors.PolicyError(
                    errors.E_ENUM_FAILED,
                    f"缓冲区已达上限 {_BUF_MAX} 仍无法容纳条目",
                )
            buf_size *= 2
            buf = ctypes.create_string_buffer(buf_size)
            continue                                     # ★ 扩容后继续，不 restart

        raise errors.PolicyError(errors.E_ENUM_FAILED, f"目录枚举失败 (GetLastError={err})")


# ---------------------------------------------------------------------------
# 路径形态检查（在打开文件之前执行，纯字符串）
# ---------------------------------------------------------------------------
def reject_illegal_path_form(path: str) -> None:
    """拒绝可绕过后续校验的路径形态。"""
    if not isinstance(path, str) or not path:
        raise errors.ArgsError(errors.E_BAD_ARGS, "path 必须是非空字符串")
    if "\x00" in path:
        raise errors.ArgsError(errors.E_BAD_ARGS, "path 含 NUL 字符")
    if len(path) > 32000:
        raise errors.ArgsError(errors.E_BAD_ARGS, "path 过长")

    p = path.replace("/", "\\")

    if p.startswith("\\\\"):
        raise errors.PolicyError(errors.E_PATH_OUTSIDE_ALLOWLIST, "不支持 UNC 路径")
    if p.startswith("\\\\.\\") or p.startswith("\\\\?\\"):
        raise errors.PolicyError(errors.E_PATH_OUTSIDE_ALLOWLIST, "不支持设备/扩展前缀路径")
    if len(p) >= 2 and p[1] == ":" and len(p) > 2 and p[2] != "\\":
        raise errors.PolicyError(errors.E_PATH_OUTSIDE_ALLOWLIST, "不支持驱动器相对路径")
    # 交替数据流：盘符之后的 ':' 一律拒绝
    if ":" in p[2:]:
        raise errors.PolicyError(errors.E_PATH_OUTSIDE_ALLOWLIST, "不支持备用数据流(ADS)语法")
