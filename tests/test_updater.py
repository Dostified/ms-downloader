"""Unit tests for the GitHub Releases Windows updater."""

from __future__ import annotations

import unittest

from msdownloader.updater import (
    is_newer_version,
    is_trusted_github_url,
    is_valid_github_repo,
    parse_semver,
    select_windows_asset,
)


class TestWindowsUpdater(unittest.TestCase):
    def test_repo_and_version_helpers(self) -> None:
        self.assertTrue(is_valid_github_repo("mukesh/ms-downloader"))
        self.assertFalse(is_valid_github_repo("https://github.com/mukesh/ms-downloader"))
        self.assertFalse(is_valid_github_repo("../evil"))
        self.assertEqual(parse_semver("v1.6.0"), (1, 6, 0))
        self.assertEqual(parse_semver("windows-v2.0.1"), (2, 0, 1))
        self.assertTrue(is_newer_version("v1.7.0", "1.6.0"))
        self.assertTrue(is_newer_version("2.0", "1.9.9"))
        self.assertFalse(is_newer_version("v1.6.0", "1.6.0"))
        self.assertFalse(is_newer_version("v1.5.9", "1.6.0"))

    def test_trusted_hosts_and_asset_selection(self) -> None:
        self.assertTrue(
            is_trusted_github_url("https://github.com/org/repo/releases/download/v1.7.0/MSDownloader-Setup.exe")
        )
        self.assertTrue(
            is_trusted_github_url("https://objects.githubusercontent.com/some-release-file")
        )
        self.assertFalse(is_trusted_github_url("http://github.com/org/repo/file.exe"))
        self.assertFalse(is_trusted_github_url("https://evil.example/MSDownloader-Setup.exe"))

        assets = [
            {"name": "MSDownloader-Android-v1.7.0.apk", "browser_download_url": "https://github.com/a/b/1.apk"},
            {"name": "MSDownloader-v1.7.0-linux.tar.gz", "browser_download_url": "https://github.com/a/b/l.tgz"},
            {"name": "msdownloader_host.exe", "browser_download_url": "https://github.com/a/b/host.exe"},
            {"name": "MSDownloader-Setup.exe", "browser_download_url": "https://github.com/a/b/setup.exe"},
        ]
        chosen = select_windows_asset(assets)
        self.assertIsNotNone(chosen)
        assert chosen is not None
        self.assertEqual(chosen["name"], "MSDownloader-Setup.exe")

        only_android = [
            {"name": "MSDownloader-Android.apk", "browser_download_url": "https://github.com/a/b/1.apk"},
        ]
        self.assertIsNone(select_windows_asset(only_android))


if __name__ == "__main__":
    unittest.main()
