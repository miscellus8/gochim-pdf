"""윈도우 '연결 프로그램'과 탐색기 오른쪽 단추 메뉴 등록. 현재 사용자에게만 적용되어 관리자 권한이 필요 없다."""
import os
import sys

from .paths import APP_NAME

PROG = "GochimPDF.Document"
KEY = "GochimPDF"
_CLS = r"Software\Classes"
_CAP = r"Software\GochimPDF\Capabilities"
_VERB = rf"{_CLS}\SystemFileAssociations\.pdf\shell\{KEY}"
_OWTH = rf"{_CLS}\.pdf\OpenWithProgids"
_APPS = r"Software\RegisteredApplications"


def _command():
    return f'"{sys.executable}" "%1"'


def _set(path, name, value):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


def _get(path, name=""):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def available():
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def registered():
    return available() and _get(rf"{_CLS}\{PROG}\shell\open\command") == _get(rf"{_VERB}\command") == _command()


def register():
    """.pdf의 '연결 프로그램' 목록, 윈도우 '기본 앱' 설정, 탐색기 오른쪽 단추 메뉴에 나타나게 한다."""
    icon = f'"{sys.executable}",0'
    app = rf"{_CLS}\Applications\{os.path.basename(sys.executable)}"
    for path, name, val in (
            (rf"{_CLS}\{PROG}", "", "PDF 문서"), (rf"{_CLS}\{PROG}", "FriendlyTypeName", "PDF 문서"),
            (rf"{_CLS}\{PROG}\DefaultIcon", "", icon), (rf"{_CLS}\{PROG}\shell\open\command", "", _command()),
            (_OWTH, PROG, ""),
            (app, "FriendlyAppName", APP_NAME), (rf"{app}\DefaultIcon", "", icon), (rf"{app}\shell\open\command", "", _command()),
            (rf"{app}\SupportedTypes", ".pdf", ""),
            (_VERB, "", f"{APP_NAME}로 열기"), (_VERB, "Icon", icon), (rf"{_VERB}\command", "", _command()),
            (_CAP, "ApplicationName", APP_NAME), (_CAP, "ApplicationDescription", "PDF 편집·변환·보안 프로그램"), (_CAP, "ApplicationIcon", icon),
            (rf"{_CAP}\FileAssociations", ".pdf", PROG), (_APPS, KEY, _CAP)):
        _set(path, name, val)
    _notify()


def _drop(path):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            while True:
                try:
                    _drop(path + "\\" + winreg.EnumKey(k, 0))
                except OSError:
                    break
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except OSError:
        pass


def _clear(keys, values):
    import winreg
    for p in keys:
        _drop(p)
    for p, n in values:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, p, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, n)
        except OSError:
            pass


def unregister():
    _clear((rf"{_CLS}\{PROG}", rf"{_CLS}\Applications\{os.path.basename(sys.executable)}", rf"Software\{KEY}", _VERB), ((_OWTH, PROG), (_APPS, KEY)))
    _notify()


def forget_old():
    """예전 이름으로 등록했던 항목을 지운다."""
    for key, name in (("PDFEditor", "PDF Editor"), ("EZPDFEditor", "EZ PDF Editor")):
        if _get(rf"{_CLS}\{key}.Document") is not None:
            _clear((rf"{_CLS}\{key}.Document", rf"{_CLS}\Applications\{name}.exe", rf"Software\{key}", rf"{_CLS}\SystemFileAssociations\.pdf\shell\{key}"),
                   ((_OWTH, f"{key}.Document"), (_APPS, key)))
            _notify()


def _notify():
    """탐색기가 아이콘과 메뉴를 새로 읽게 한다."""
    import ctypes
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
