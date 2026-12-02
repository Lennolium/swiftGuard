#!/usr/bin/env python3

"""
scripts/build_resources.py: Compile catalogs and generate Qt assets.

Run Qt's translation and resource compilers during development or
packaging. Include application assets and Qt widget translations without
runtime build steps.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import argparse
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from PySide6.QtCore import QLibraryInfo

ROOT = Path(__file__).resolve().parents[1] / "resources"


def tool(name: str) -> str:
    """
    Locate a build executable beside Python before searching the system
    path.

    :param name: Executable basename, such as ``pyside6-rcc``.
    :type name: str
    :return: Path to the located executable.
    :rtype: str
    :raises FileNotFoundError: If neither lookup finds the tool.
    """

    local = Path(sys.executable).with_name(name)
    found = str(local) if local.is_file() else shutil.which(name)
    if found is None:
        raise FileNotFoundError(
                f"{name} not found; run with the project's PySide6 environment"
                )
    return found


def main() -> None:
    """
    Compile app catalogs and generate resources_rc.py with app and Qt
    assets.

    Rewrite a temporary manifest with absolute paths and Qt widget
    translations, leaving the checked-in manifest unchanged.

    :raises FileNotFoundError: If a build tool or Qt translation catalog
        is missing.
    :raises subprocess.CalledProcessError: If catalog or resource
        compilation fails.
    :return: None.
    :rtype: None
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
            "--documents-dir",
            type=Path,
            default=ROOT.parent.parent.parent,
            help="Directory containing LICENSE and ACKNOWLEDGEMENTS.md",
            )
    documents = parser.parse_args().documents_dir
    catalogs = sorted((ROOT / "translations").glob("swiftguard_*.ts"))
    subprocess.run(  # noqa: S603 -- Resolved Qt tool; local catalog paths.
            [tool("pyside6-lrelease"), "-nounfinished", *map(str, catalogs)],
            check=True,
            )
    # nosemgrep: python.lang.security.use-defused-xml-parse.use-
    # defused-xml-parse
    tree = ET.parse(ROOT / "resources.qrc")  # noqa: S314 -- Project XML only.
    collection = tree.getroot().find("qresource")
    if collection is None:
        raise ValueError("Resource manifest has no qresource element")
    for entry in collection.findall("file"):
        relative = entry.text
        if relative is None:
            raise ValueError("Resource manifest contains an empty file entry")
        entry.set("alias", relative)
        entry.text = str(ROOT / relative)
    for name, alias in (
                ("ACKNOWLEDGEMENTS.md", "ACKNOWLEDGEMENTS.md"),
                ("LICENSE", "LICENSE.md"),
            ):
        document = documents / name
        if not document.is_file():
            raise FileNotFoundError(f"{name} is missing")
        ET.SubElement(collection, "file", alias=alias).text = str(document)
    qt_translations = Path(
            QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
            )
    for catalog in catalogs:
        code = catalog.stem.removeprefix("swiftguard_")
        source = qt_translations / f"qtbase_{code}.qm"
        if not source.is_file():
            raise FileNotFoundError(
                    f"Qt translation catalog not found: {source}"
                    )
        ET.SubElement(
                collection, "file", alias=f"translations/qtbase_{code}.qm"
                ).text = str(source)
    with tempfile.TemporaryDirectory(
            prefix="swiftguard-resources-"
            ) as directory:
        manifest = Path(directory) / "resources.qrc"
        tree.write(manifest, encoding="utf-8", xml_declaration=True)
        subprocess.run(  # noqa: S603 -- Resolved Qt tool; generated manifest.
                [
                        tool("pyside6-rcc"),
                        str(manifest),
                        "-o",
                        str(ROOT / "resources_rc.py"),
                        ],
                check=True,
                )


if __name__ == "__main__":
    main()
