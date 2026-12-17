#!/usr/bin/env python3

"""
scripts/test_build_third_party.py: Test release sources and notices.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import hashlib
import io
import json
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.response
from email.message import Message
from pathlib import Path
from unittest.mock import mock_open, patch

from scripts import (
    archive_notices,
    crate_notices,
    distribution_notices,
    source_comment_notices,
    source_downloads,
    upstream_sources,
)
from scripts import (
    build_third_party as third_party,
)
from scripts.build_third_party import (
    SOURCES,
    Source,
    _download,
    _source_opener,
)


def archive_bytes(files: dict[str, bytes]) -> bytes:
    """
    Create an in-memory upstream archive fixture.

    :param files: Archive paths and original bytes.
    :type files: dict[str, bytes]
    :return: Compressed archive.
    :rtype: bytes
    """

    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    return data.getvalue()


class ThirdPartyTests(unittest.TestCase):
    """
    Exercise packaging and failure boundaries.
    """

    def test_source_imports_remain_available(self) -> None:
        """
        Preserve the source catalog and download import surface.

        :return: None.
        :rtype: None
        """

        self.assertIs(SOURCES, third_party.SOURCES)
        self.assertIs(Source, third_party.Source)
        self.assertIs(_download, third_party._download)
        self.assertIs(_source_opener, third_party._source_opener)
        self.assertIs(SOURCES, upstream_sources.SOURCES)
        self.assertIs(Source, upstream_sources.Source)
        self.assertIs(_download, source_downloads._download)
        self.assertIs(_source_opener, source_downloads._source_opener)
        self.assertEqual(len(SOURCES), 10)

    def test_notice_helpers_remain_patchable_import_aliases(self) -> None:
        """
        Preserve notice helper patch seams as direct module aliases.

        :return: None.
        :rtype: None
        """

        self.assertIs(third_party._notice_file, archive_notices._notice_file)
        self.assertIs(third_party._copy_notices, archive_notices._copy_notices)
        self.assertIs(
            third_party._copy_distribution_notices,
            distribution_notices._copy_distribution_notices,
        )
        self.assertIs(
            third_party._copy_rust_notices,
            crate_notices._copy_rust_notices,
        )
        self.assertIs(
            third_party._copy_source_notices,
            source_comment_notices._copy_source_notices,
        )

    def test_source_opener_rejects_non_https_sources(self) -> None:
        """
        Reject unencrypted and local source transports.

        :return: None.
        :rtype: None
        """

        for url in (
            "http://example.invalid/archive",
            "ftp://example.invalid/archive",
            "file:///etc/hosts",
            "data:text/plain,source",
        ):
            with (
                self.subTest(url=url),
                self.assertRaises(urllib.error.URLError),
            ):
                third_party._source_opener().open(url, timeout=120)

    def test_source_opener_rejects_unsafe_redirects(self) -> None:
        """
        Prevent HTTPS redirects from enabling another transport.

        :return: None.
        :rtype: None
        """

        url = "https://example.invalid/archive"
        for target in ("http://example.invalid/archive", "file:///etc/hosts"):
            headers = Message()
            headers["Location"] = target
            response = urllib.response.addinfourl(
                io.BytesIO(), headers, url, code=302
            )
            response.msg = "Found"
            with (
                self.subTest(target=target),
                patch(
                    "urllib.request.HTTPSHandler.https_open",
                    return_value=response,
                ) as request,
                self.assertRaises(urllib.error.URLError),
            ):
                third_party._source_opener().open(url, timeout=120)
            request.assert_called_once()

    def test_source_opener_follows_https_redirects(self) -> None:
        """
        Retain secure upstream mirror redirects and request timeouts.

        :return: None.
        :rtype: None
        """

        url = "https://example.invalid/archive"
        target = "https://mirror.invalid/archive"
        headers = Message()
        headers["Location"] = target
        redirect = urllib.response.addinfourl(
            io.BytesIO(), headers, url, code=302
        )
        redirect.msg = "Found"
        response = urllib.response.addinfourl(
            io.BytesIO(b"archive"), Message(), target, code=200
        )
        response.msg = "OK"
        with (
            patch(
                "urllib.request.HTTPSHandler.https_open",
                side_effect=(redirect, response),
            ) as request,
            third_party._source_opener().open(url, timeout=120) as result,
        ):
            self.assertEqual(result.read(), b"archive")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args[0].full_url, target)
        self.assertEqual(request.call_args.args[0].timeout, 120)

    def test_prepare_copies_verbatim_sources_and_referenced_notices(
        self,
    ) -> None:
        """
        Keep source bytes outside the app and preserve referenced terms.

        :return: None.
        :rtype: None
        """

        payload = archive_bytes(
            {
                "fixture/LICENSES/MIT.txt": b"original license\n",
                "fixture/src/component/qt_attribution.json": json.dumps(
                    {
                        "Copyright": "original owner",
                        "LicenseFile": "../terms.txt",
                        "LicenseFiles": ["extra.txt", "../terms.txt"],
                    }
                ).encode(),
                "fixture/src/terms.txt": b"component terms\n",
                "fixture/src/component/extra.txt": b"extra terms\n",
                "fixture/src/code.c": b"source\n",
            }
        )
        source = third_party.Source(
            "fixture.tar.gz",
            "https://example.invalid/fixture.tar.gz",
            hashlib.sha256(payload).hexdigest(),
        )
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "fixture.app"
            archives = Path(directory) / "third-party-sources"
            (bundle / "Contents/Resources").mkdir(parents=True)
            with (
                patch.object(third_party, "_check_versions"),
                patch.object(
                    third_party, "_copy_distribution_notices"
                ) as distribution_notices,
                patch.object(
                    third_party, "_copy_rust_notices"
                ) as crate_notices,
                patch.object(
                    third_party,
                    "_build_info",
                    return_value={"architecture": "arm64"},
                ),
                patch("platform.machine", return_value="arm64"),
                patch.object(third_party, "SOURCES", (source,)),
                patch(
                    "urllib.request.OpenerDirector.open",
                    return_value=io.BytesIO(payload),
                ),
            ):
                third_party.prepare(bundle, archives, Path(directory))
            distribution_notices.assert_called_once()
            crate_notices.assert_called_once()
            root = bundle / "Contents/Resources/ThirdParty"
            self.assertEqual(
                (archives / "fixture.tar.gz").read_bytes(), payload
            )
            self.assertFalse((root / "Sources").exists())
            self.assertFalse(list(bundle.rglob("*.tar.gz")))
            self.assertEqual(
                (root / "Notices/fixture/src/terms.txt").read_bytes(),
                b"component terms\n",
            )
            self.assertEqual(
                (
                    root / "Notices/fixture/src/component/extra.txt"
                ).read_bytes(),
                b"extra terms\n",
            )
            self.assertEqual(
                {
                    path.relative_to(root / "Notices").as_posix()
                    for path in (root / "Notices").rglob("*")
                    if path.is_file()
                },
                {
                    "fixture/LICENSES/MIT.txt",
                    "fixture/src/component/qt_attribution.json",
                    "fixture/src/component/extra.txt",
                    "fixture/src/terms.txt",
                },
            )
            self.assertEqual(
                (root / "Notices/fixture/LICENSES/MIT.txt").read_bytes(),
                b"original license\n",
            )
            self.assertFalse((root / "Notices/fixture/src/code.c").exists())
            self.assertEqual(
                json.loads((root / "sources.json").read_text())[0]["sha256"],
                source.sha256,
            )
            self.assertIn(
                third_party.SOURCE_ASSET,
                (root / "README.txt").read_text(),
            )
            self.assertEqual(
                (root / "sources.json").read_bytes(),
                (archives / "sources.json").read_bytes(),
            )

    def test_prepare_rejects_sources_inside_app(self) -> None:
        """
        Reject source destinations within the signed application.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "fixture.app"
            with (
                patch.object(third_party, "_check_versions"),
                self.assertRaisesRegex(ValueError, "outside"),
            ):
                third_party.prepare(
                    bundle, bundle / "Sources", Path(directory)
                )

    def test_crate_notices_preserve_copyrights_and_unlicense(self) -> None:
        """
        Copy original crate copyright and public-domain license files.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            crate = root / "crate"
            crate.mkdir()
            (crate / "LICENSE-MIT").write_bytes(b"Copyright original owner\n")
            (crate / "UNLICENSE").write_bytes(b"Original unlicense\n")
            metadata = {
                "packages": [
                    {
                        "name": "fixture",
                        "version": "1.0.0",
                        "source": "registry",
                        "manifest_path": str(crate / "Cargo.toml"),
                    }
                ]
            }
            with (
                patch(
                    "scripts.build_common.run",
                    return_value=json.dumps(metadata),
                ),
                patch("platform.machine", return_value="arm64"),
            ):
                third_party._copy_rust_notices(root, root / "Notices")
            self.assertEqual(
                (root / "Notices/rust/fixture-1.0.0/LICENSE-MIT").read_bytes(),
                b"Copyright original owner\n",
            )
            self.assertEqual(
                (root / "Notices/rust/fixture-1.0.0/UNLICENSE").read_bytes(),
                b"Original unlicense\n",
            )

    def test_assembly_deduplicates_sources_and_keeps_both_build_records(
        self,
    ) -> None:
        """
        Merge common sources while retaining architecture provenance.

        :return: None.
        :rtype: None
        """

        payload = archive_bytes({"fixture/LICENSE": b"terms\n"})
        source = third_party.Source(
            "fixture.tar.gz",
            "https://example.invalid/source",
            hashlib.sha256(payload).hexdigest(),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            release = root / "release"
            release.mkdir()
            with patch.object(third_party, "SOURCES", (source,)):
                for architecture in ("arm64", "x86_64"):
                    package = root / f"package-{architecture}"
                    archives = package / "third-party-sources"
                    archives.mkdir(parents=True)
                    (archives / source.name).write_bytes(payload)
                    (archives / "sources.json").write_text(
                        json.dumps(third_party._manifest())
                    )
                    (archives / "THIRD-PARTY-SOURCES.txt").write_text(
                        "Build instructions\n"
                    )
                    (archives / f"build-info-{architecture}.json").write_text(
                        json.dumps({"architecture": architecture})
                    )
                    (package / f"swiftGuard-{architecture}.pkg").write_bytes(
                        b"package"
                    )
                    (package / "SHA256SUMS").write_text(
                        "".join(
                            f"{'a' * 64}  {path}\n"
                            for path in [
                                f"swiftGuard-{architecture}.pkg",
                                *(
                                    f"third-party-sources/{p.name}"
                                    for p in archives.iterdir()
                                ),
                            ]
                        )
                    )
                    third_party.verify_package(package, architecture)
                third_party.assemble(root, release)
                self.assertEqual(
                    [path.name for path in release.iterdir()],
                    ["third-party-sources.tar.gz"],
                )
                with tarfile.open(
                    release / third_party.SOURCE_ASSET
                ) as archive:
                    self.assertEqual(
                        set(archive.getnames()),
                        {
                            source.name,
                            "sources.json",
                            "THIRD-PARTY-SOURCES.txt",
                            "build-info-arm64.json",
                            "build-info-x86_64.json",
                        },
                    )
                    stream = archive.extractfile(source.name)
                    self.assertIsNotNone(stream)
                    if stream is not None:
                        with stream:
                            self.assertEqual(stream.read(), payload)
                (release / third_party.SOURCE_ASSET).unlink()
                (
                    root / "package-x86_64/third-party-sources" / source.name
                ).write_bytes(b"tampered")
                with self.assertRaisesRegex(RuntimeError, "source mismatch"):
                    third_party.assemble(root, release)

    def test_checksum_paths_reject_duplicates_traversal_and_missing_files(
        self,
    ) -> None:
        """
        Reject ambiguous or unexpected signed artifact paths.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for content in (
                f"{'a' * 64}  ../outside\n",
                f"{'a' * 64}  swiftGuard-arm64.pkg\n" * 2,
                f"{'a' * 64}  swiftGuard-arm64.pkg\n",
                f"{'g' * 64}  swiftGuard-arm64.pkg\n",
            ):
                (root / "SHA256SUMS").write_text(content)
                with self.assertRaises(ValueError):
                    third_party.verify_package(root, "arm64")

    def test_download_rejects_bad_hash_and_network_failure(self) -> None:
        """
        Fail downloads without retaining partial archive bytes.

        :return: None.
        :rtype: None
        """

        source = third_party.Source(
            "fixture.tar.gz", "https://example.invalid/source", "0" * 64
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / source.name
            with (
                patch(
                    "urllib.request.OpenerDirector.open",
                    return_value=io.BytesIO(b"bad"),
                ),
                self.assertRaisesRegex(RuntimeError, "checksum mismatch"),
            ):
                third_party._download(source, path)
            self.assertFalse(path.exists())
            with (
                patch(
                    "urllib.request.OpenerDirector.open",
                    side_effect=OSError("offline"),
                ),
                self.assertRaisesRegex(OSError, "offline"),
            ):
                third_party._download(source, path)
            self.assertFalse(path.exists())
            path.write_bytes(b"existing")
            with self.assertRaises(FileExistsError):
                third_party._download(source, path)
            self.assertEqual(path.read_bytes(), b"existing")

    def test_download_rejects_oversized_source(self) -> None:
        """
        Enforce the archive limit without writing the excess chunk.

        :return: None.
        :rtype: None
        """

        source = third_party.Source(
            "fixture.tar.gz", "https://example.invalid/source", "0" * 64
        )
        chunk = b"x" * (1024 * 1024)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / source.name
            output = mock_open()
            with (
                patch("pathlib.Path.open", output),
                patch("urllib.request.OpenerDirector.open") as opener,
                self.assertRaisesRegex(RuntimeError, "archive too large"),
            ):
                opener.return_value.__enter__.return_value.read.side_effect = [
                    chunk
                ] * 201
                third_party._download(source, path)
            opener.assert_called_once_with(source.url, timeout=120)
            self.assertEqual(output().write.call_count, 200)
            self.assertFalse(path.exists())

    def test_source_notices_retain_original_comments_without_code(
        self,
    ) -> None:
        """
        Preserve original license comments without implementation code.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "cipher.tar.gz"
            archive.write_bytes(
                archive_bytes(
                    {
                        "cipher/src/component.c": (
                            b"/* Copyright original owner. "
                            b"Permission is hereby granted. */\n"
                            b"int implementation = 1;\n"
                            b"/* implementation detail */\n"
                        )
                    }
                )
            )
            third_party._copy_source_notices(archive, root / "Notices")
            notice = (
                root / "Notices/cipher/src/component.c.notices.txt"
            ).read_bytes()
            self.assertEqual(
                notice,
                b"/* Copyright original owner. "
                b"Permission is hereby granted. */\n",
            )

    def test_rejects_unsafe_and_missing_license_references(self) -> None:
        """
        Reject unsafe archive paths and unresolved attribution licenses.

        :return: None.
        :rtype: None
        """

        cases = (
            {"fixture/../../LICENSE": b"escape"},
            {
                "fixture/qt_attribution.json": (
                    b'{"LicenseFile": "missing.txt"}'
                )
            },
            {
                "fixture/qt_attribution.json": (
                    b'{"LicenseFile": "../outside/LICENSE"}'
                ),
                "outside/LICENSE": b"outside",
            },
            {"fixture/qt_attribution.json": b'{"LicenseFiles": "not a list"}'},
            {"fixture/qt_attribution.json": b'{"LicenseFile": ""}'},
            {"fixture/qt_attribution.json": b'{"LicenseFiles": [17]}'},
            {"fixture/qt_attribution.json": b'{"LicenseFiles": [null]}'},
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, files in enumerate(cases):
                archive = root / f"{index}.tar.gz"
                archive.write_bytes(archive_bytes(files))
                with self.assertRaises((RuntimeError, TypeError)):
                    third_party._copy_notices(archive, root / f"out{index}")

    def test_versions_and_binary_metadata_are_required(self) -> None:
        """
        Reject uncovered versions and missing native library identities.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "fixture.app"
            binaries = bundle / "Contents/MacOS"
            binaries.mkdir(parents=True)
            for name in third_party._FFMPEG_LIBRARIES:
                (binaries / name).write_bytes(
                    b"LGPL version 2.1 or later\0FFmpeg version 9.0.2"
                )
            with (
                patch("PySide6.QtCore.qVersion", return_value="6.12.1"),
                patch(
                    "importlib.metadata.version", return_value="6.12.1"
                ) as version,
                patch("sys.version_info", (3, 15, 2)),
            ):
                version.side_effect = lambda name: (
                    "3.54.1.0"
                    if name == "apsw-sqlite3mc"
                    else version.return_value
                )
                third_party._check_versions(bundle)
                version.return_value = "6.12.2"
                with self.assertRaisesRegex(RuntimeError, "Uncovered PySide6"):
                    third_party._check_versions(bundle)
                version.return_value = "6.12.1"
                (binaries / "libavformat.63.dylib").write_bytes(
                    b"LGPL version 2.1 or later\0FFmpeg version 9.0.3"
                )
                with self.assertRaisesRegex(RuntimeError, "FFmpeg version"):
                    third_party._check_versions(bundle)
                (binaries / third_party._FFMPEG_LIBRARIES[0]).unlink()
                with self.assertRaisesRegex(RuntimeError, "Missing FFmpeg"):
                    third_party._check_versions(bundle)


if __name__ == "__main__":
    unittest.main()
