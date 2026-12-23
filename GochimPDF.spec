# PyInstaller 설정: 필요한 것만 담아 폴더 형태로 만든다.
import re

from PyInstaller.utils.win32.versioninfo import FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo

NAME = "고침 PDF"
VER = re.search(r'VERSION = "([\d.]+)"', open("src/core/paths.py", encoding="utf-8").read()).group(1)      # 버전은 paths.py 한 곳에서만 바꾼다
nums = tuple((list(map(int, VER.split("."))) + [0] * 4)[:4])
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=nums, prodvers=nums, mask=0x3F, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
    kids=[StringFileInfo([StringTable("041204b0", [StringStruct(k, v) for k, v in (("FileDescription", NAME), ("FileVersion", VER), ("InternalName", NAME),
                                                                                  ("OriginalFilename", f"{NAME}.exe"), ("ProductName", NAME), ("ProductVersion", VER))])]),
          VarFileInfo([VarStruct("Translation", [1042, 1200])])])
a = Analysis(
    ["src/main.py"], pathex=["src"], datas=[("src/assets", "assets")],
    hiddenimports=["core.worker", "core.convert", "core.compress", "core.compare", "core.ocr", "core.pages", "ui.updater", "ui.about", "ui.tableview"],
    excludes=["psutil", "tkinter", "pymupdf_layout", "pymupdf4llm", "pymupdf.layout", "networkx", "yaml", "sympy", "scipy", "pandas", "matplotlib", "IPython",
              "unittest", "pydoc", "setuptools", "pip", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
              "onnxruntime.transformers", "onnxruntime.quantization", "onnxruntime.tools", "numpy.f2py", "numpy.random", "lxml.html", "lxml.isoschematron", "PIL.ImageTk", "PIL.AvifImagePlugin"])

DROP = re.compile(r"opengl32sw|Qt6(Quick|Qml|OpenGL|VirtualKeyboard|Designer|Help|Test|Sql|Pdf)|translations|qml|d3dcompiler|"
                  r"plugins[\\/](generic|networkinformation|platforminputcontexts|tls|position|sqldrivers|qmltooling|designer)|"
                  r"platforms[\\/]q(minimal|offscreen|direct2d)|imageformats[\\/]q(tga|tiff|wbmp|icns|pdf)|_avif|pymupdf[\\/]layout|table_grid_model|layout_\w*imf|mupdf-devel|onnxruntime[\\/]capi[\\/]onnxruntime\w*\.dll$|\.lib$", re.I)
a.binaries = [b for b in a.binaries if not DROP.search(b[0])]
a.datas = [d for d in a.datas if not DROP.search(d[0])]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, icon="src/assets/app.ico", console=False, version=info, upx=False)
COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)
