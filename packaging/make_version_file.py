"""生成 PyInstaller 用的 Windows 版本信息（产品名、版本号），代码签名要求必须设置。

用法：python packaging/make_version_file.py  → 生成 build/version_info.txt
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_version() -> str:
    with open(os.path.join(ROOT, "gamemicdj", "__init__.py"), encoding="utf-8") as f:
        return re.search(r'__version__\s*=\s*"([^"]+)"', f.read()).group(1)


def main() -> None:
    version = read_version()
    nums = [int(x) for x in re.findall(r"\d+", version)[:4]]
    nums += [0] * (4 - len(nums))
    tup = ", ".join(map(str, nums))
    dotted = ".".join(map(str, nums))
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({tup}), prodvers=({tup}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'GameMic DJ contributors'),
      StringStruct('FileDescription', 'GameMic DJ - play music into game voice chat'),
      StringStruct('FileVersion', '{dotted}'),
      StringStruct('InternalName', 'GameMicDJ'),
      StringStruct('LegalCopyright', 'MIT License'),
      StringStruct('OriginalFilename', 'GameMicDJ.exe'),
      StringStruct('ProductName', 'GameMic DJ'),
      StringStruct('ProductVersion', '{dotted}')])]),
    VarFileInfo([VarStruct('Translation', [0x0409, 1200])])
  ]
)
"""
    out = os.path.join(ROOT, "build", "version_info.txt")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print(out)
    if "--print-version" in sys.argv:
        print(dotted)


if __name__ == "__main__":
    main()
