#!/usr/bin/env python3
"""Tests for check_version_manifest.py, run as Pages runs it: a separate process on a file.

    python3 -I tools/test_check_version_manifest.py
"""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHECK = Path(__file__).resolve().with_name("check_version_manifest.py")

PLAY = "https://play.google.com/store/apps/details?id=com.kayachess.app"
PLAY_TESTING = "https://play.google.com/apps/testing/com.kayachess.app"
TESTFLIGHT_APP = "itms-beta://beta.itunes.apple.com/v1/app/6832832349"

# Another app's links, as a manifest copied from elsewhere would hold them.
OTHER_PLAY = "https://play.google.com/store/apps/details?id=com.example.other"
OTHER_TESTFLIGHT = "itms-beta://beta.itunes.apple.com/v1/app/1234567890"

# The Go app's links, which a manifest copied from its site would hold: 카야와 함께 바둑 1단되기, which this
# app was ported from, in Google Play and in the App Store.
GO_PLAY = "https://play.google.com/store/apps/details?id=com.kayabaduk.baduk1dan"
GO_PLAY_TESTING = "https://play.google.com/apps/testing/com.kayabaduk.baduk1dan"
GO_TESTFLIGHT = "itms-beta://beta.itunes.apple.com/v1/app/6830087955"
GO_APP_STORE = "https://apps.apple.com/app/id6830087955"

# A field left out of a manifest.
ABSENT = object()

# A manifest the app reads on both platforms, holding back builds below 1201.
GOOD = {
    "schema": 1,
    "readme": ["minimumBuild보다 낮은 빌드는 업데이트해야 쓸 수 있어요."],
    "android": {"minimumBuild": 1201, "latestVersion": "1.1.0", "updateUrl": PLAY},
    "ios": {
        "minimumBuild": 1201,
        "latestVersion": "1.1.0",
        "updateUrl": TESTFLIGHT_APP,
        "fallbackUrl": "https://testflight.apple.com/",
    },
}


# GOOD, holding back no build on either platform.
NONE = copy.deepcopy(GOOD)
NONE["android"]["minimumBuild"] = NONE["ios"]["minimumBuild"] = 0


def with_field(path, value):
    """GOOD with the field at path (a list of keys) set to value, or left out for ABSENT."""
    manifest = copy.deepcopy(GOOD)
    part = manifest
    for key in path[:-1]:
        part = part[key]
    if value is ABSENT:
        del part[path[-1]]
    else:
        part[path[-1]] = value
    return manifest


def nested(levels):
    """A list nested levels deep: [] for one, [[]] for two."""
    value = []
    for _ in range(levels - 1):
        value = [value]
    return value


def android(field, value):
    return with_field(["android", field], value)


def ios(field, value):
    return with_field(["ios", field], value)


def run(*args):
    return subprocess.run(
        [sys.executable, "-I", str(CHECK), *args], capture_output=True, encoding="utf-8", check=False
    )


class CheckTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "version.json"

    def check(self, manifest):
        """The check on manifest: JSON of it, or bytes and text as they are."""
        if isinstance(manifest, bytes):
            self.file.write_bytes(manifest)
        elif isinstance(manifest, str):
            self.file.write_text(manifest, encoding="utf-8")
        else:
            self.file.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        return run(str(self.file))

    def test_passes_the_published_file(self):
        result = run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("version.json is one the app reads on both platforms.", result.stdout)

    def test_passes_manifests_the_app_reads_and_says_what_they_hold_back(self):
        fine = {
            "one that holds builds back": GOOD,
            "one that holds back none": android("minimumBuild", 0),
            "the highest store build": ios("minimumBuild", 899_999),
            "one without a readme": with_field(["readme"], ABSENT),
            "brackets, quotes and a backslash in the readme's text, which nest nothing": with_field(
                ["readme"], ["[" * 40 + "]" * 40, '따옴표 "[{" 안의 괄호', "끝에 역슬래시 \\"]
            ),
            "one without a fallback": ios("fallbackUrl", ABSENT),
            "a TestFlight invitation link": ios("updateUrl", "https://testflight.apple.com/join/abcd"),
            "an App Store link": ios("updateUrl", "https://apps.apple.com/app/id6832832349"),
            "an App Store link with a country and a name": ios(
                "updateUrl", "https://apps.apple.com/kr/app/%EC%B9%B4%EC%95%BC/id6832832349"
            ),
            "a Play link in a language": android("updateUrl", PLAY + "&hl=ko"),
            "a Play link with a slash after the page": android(
                "updateUrl", "https://play.google.com/store/apps/details/?id=com.kayachess.app"
            ),
            "a Play testing link, as before the release": android("updateUrl", PLAY_TESTING),
            "a Play testing link as the fallback": android("fallbackUrl", PLAY_TESTING),
            "TestFlight's site without the slash": ios("fallbackUrl", "https://testflight.apple.com"),
            "a version of many digits": android("latestVersion", "10.20.300"),
            "a version part of nine digits, the most the app reads": ios("latestVersion", "999999999.0.0"),
        }
        for what, manifest in fine.items():
            with self.subTest(what):
                result = self.check(manifest)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        said = self.check(ios("minimumBuild", 0)).stdout
        self.assertIn("ok   ", said)
        self.assertIn("android holds back builds below 1201, new version 1.1.0", said)
        self.assertIn("ios holds back no build, new version 1.1.0", said)

    def test_fails_every_mistake_naming_it(self):
        text = json.dumps(GOOD, ensure_ascii=False)
        unreadable = {
            "not JSON": ('{"schema": 1, "android": {', "the app cannot read it"),
            "an empty file": ("", "the app cannot read it"),
            "a byte order mark first": (b"\xef\xbb\xbf" + text.encode(), "byte order mark"),
            "text that is not UTF-8": (text[:-1].encode() + b',"x":"\xff"}', "the app cannot read it"),
            "a number JSON does not have": (text.replace("1201", "NaN", 1), "NaN is not a number the app reads"),
            "a field twice": (
                text.replace('"schema": 1', '"schema": 1, "schema": 1'),
                "appears twice in one object: schema",
            ),
            "more than the app reads": (with_field(["readme"], ["x" * 65 * 1024]), "more than the 65536 the app reads"),
            "nested too deeply": ("[" * 20_000 + "]" * 20_000, "nested too deeply"),
            "nested one level deeper than the check reads, which any Python parses": (
                with_field(["readme"], nested(32)),
                "nested too deeply: more than 32 levels",
            ),
            "nested as deeply as the check reads, which fails for what it holds": (
                with_field(["readme"], nested(31)),
                "readme must be a list of lines of text",
            ),
            "not an object": ("[1, 2]", "one JSON object"),
        }
        top_level = {
            "no schema": (with_field(["schema"], ABSENT), "schema must be the number 1"),
            "another schema": (with_field(["schema"], 2), "schema must be the number 1"),
            "the schema as text": (with_field(["schema"], "1"), "schema must be the number 1"),
            "the schema as true": (with_field(["schema"], True), "schema must be the number 1"),
            "a readme that is not lines of text": (with_field(["readme"], "읽어 보세요"), "readme must be a list"),
            "a blank readme line": (with_field(["readme"], ["메모", " "]), "readme must be a list"),
            "a message of its own": (with_field(["message"], "업데이트해 주세요."), "unknown field 'message' (the"),
            "a field the app does not know": (with_field(["minimumBuild"], 1201), "unknown field 'minimumBuild'"),
            "no part for iPhones": (with_field(["ios"], ABSENT), "ios: missing or not an object"),
            "the Android part not an object": (with_field(["android"], 1201), "android: missing or not an object"),
        }
        fields = {
            "a field of another manifest": (android("phoneClues", "show"), "android: unknown field"),
            "a misspelt field": (android("minimumbuild", 1201), "android: unknown field 'minimumbuild'"),
            "no minimum build": (android("minimumBuild", ABSENT), "android: minimumBuild is missing"),
            "the minimum build as text": (android("minimumBuild", "1201"), "android: minimumBuild must be"),
            "a fractional minimum build": (ios("minimumBuild", 1201.5), "ios: minimumBuild must be"),
            "a whole number written as a fraction": (ios("minimumBuild", 1201.0), "ios: minimumBuild must be"),
            "a negative minimum build": (android("minimumBuild", -1), "android: minimumBuild must be"),
            "the minimum build as true": (android("minimumBuild", True), "android: minimumBuild must be"),
            "a CI test build's number": (
                android("minimumBuild", 900_000),
                "android: minimumBuild must be a whole number from 0 to 899999",
            ),
            "no latest version": (ios("latestVersion", ABSENT), "ios: latestVersion is missing"),
            "a latest version that is not text": (ios("latestVersion", 2), "ios: latestVersion must be"),
            "a blank latest version": (android("latestVersion", " "), "android: latestVersion must be"),
            "a latest version with the build": (
                android("latestVersion", "1.1.0 (1201)"),
                "android: latestVersion must be a version such as 1.1.0",
            ),
            "a two-part version": (ios("latestVersion", "1.1"), "ios: latestVersion must be"),
            "a version part of ten digits, which the app does not read": (
                android("latestVersion", "1.1.1234567890"),
                "android: latestVersion must be",
            ),
            "a first part of ten digits": (ios("latestVersion", "1234567890.0.0"), "ios: latestVersion must be"),
            "a version with a leading zero": (ios("latestVersion", "0.02.0"), "ios: latestVersion must be"),
            "a version with a v": (ios("latestVersion", "v1.1.0"), "ios: latestVersion must be"),
        }
        links = {
            "no update link": (android("updateUrl", ABSENT), "android: updateUrl is missing"),
            "an update link that is not text": (android("updateUrl", 42), "android: updateUrl must be text"),
            "an update link to another site": (
                android("updateUrl", "https://example.com/kaya.apk"),
                "android: updateUrl must lead to play.google.com",
            ),
            "an update link without encryption": (
                android("updateUrl", PLAY.replace("https:", "http:")),
                "android: updateUrl must be an https link",
            ),
            "an update link with a port": (
                android("updateUrl", "https://play.google.com:8443/store"),
                "android: updateUrl must lead to",
            ),
            "an update link that hides another site": (
                android("updateUrl", "https://play.google.com@example.com/"),
                "android: updateUrl must lead to",
            ),
            "an update link with a space": (
                android("updateUrl", "https://play.google.com/store apps"),
                "such as spaces",
            ),
            "an update link with a stray bracket in its address": (
                android("updateUrl", "https://play.[google.com/apps/testing/com.kayachess.app"),
                "android: updateUrl is not a link the app can read",
            ),
            "an update link to an IPv6 address": (
                android("updateUrl", "https://[::1]/store/apps/details?id=com.kayachess.app"),
                "android: updateUrl must lead to play.google.com",
            ),
            "an update link that runs code": (
                android("updateUrl", "javascript:alert(1)"),
                "android: updateUrl must be an https link",
            ),
            "Google Play's own scheme": (
                android("updateUrl", "market://details?id=com.kayachess.app"),
                "android: updateUrl must be an https link",
            ),
            "a TestFlight link for Android": (
                android("updateUrl", TESTFLIGHT_APP),
                "android: updateUrl must be an https link",
            ),
            "a Google Play link for iPhones": (ios("updateUrl", PLAY), "ios: updateUrl must lead to"),
            "the other app's Play page": (
                android("updateUrl", OTHER_PLAY),
                "android: updateUrl must lead to this app (com.kayachess.app), not com.example.other",
            ),
            "a Play page that names no app": (
                android("updateUrl", "https://play.google.com/store/apps/details"),
                "android: updateUrl must lead to this app (com.kayachess.app), not no app",
            ),
            "two apps in one Play link, of which Play might show either": (
                android("updateUrl", PLAY + "&id=com.example.other"),
                "not com.kayachess.app,com.example.other",
            ),
            "a blank app beside this one, which the app reads as a second": (
                android("updateUrl", "https://play.google.com/store/apps/details?id=&id=com.kayachess.app"),
                "android: updateUrl must lead to this app",
            ),
            "a Play search, whose first result anyone can buy": (
                android("updateUrl", "https://play.google.com/store/search?q=chess"),
                "android: updateUrl must be this app's page",
            ),
            "Google Play's front page": (
                android("fallbackUrl", "https://play.google.com/"),
                "android: fallbackUrl must be this app's page",
            ),
            "a path the app reads as another app's page, with a '.'": (
                android("updateUrl", "https://play.google.com/store/apps/./details?id=com.example.other"),
                "android: updateUrl must be this app's page",
            ),
            "a path the app reads as another app's page, with an escape": (
                android("updateUrl", "https://play.google.com/store/apps/%64etails?id=com.example.other"),
                "android: updateUrl must be this app's page",
            ),
            "escapes that are not UTF-8, which the app does not read": (
                android("updateUrl", PLAY + "&hl=%FF"),
                "android: updateUrl holds escapes that are not UTF-8 text",
            ),
            "the other app's Play testing page": (
                android("fallbackUrl", "https://play.google.com/apps/testing/com.example.other"),
                "android: fallbackUrl must lead to this app",
            ),
            "the other app in TestFlight": (
                ios("updateUrl", OTHER_TESTFLIGHT),
                "ios: updateUrl must lead to this app (6832832349), not 1234567890",
            ),
            "the other app in the App Store": (
                ios("updateUrl", "https://apps.apple.com/app/id1234567890"),
                "ios: updateUrl must lead to this app (6832832349), not 1234567890",
            ),
            "the other app after this one in the App Store": (
                ios("updateUrl", "https://apps.apple.com/app/id6832832349/id1234567890"),
                "ios: updateUrl must lead to this app (6832832349), not 1234567890",
            ),
            "the App Store's front page": (
                ios("updateUrl", "https://apps.apple.com/"),
                "ios: updateUrl must be this app's page (https://apps.apple.com/app/id6832832349)",
            ),
            "the App Store app's own scheme": (
                ios("updateUrl", "itms-apps://apps.apple.com/app/id6832832349"),
                "ios: updateUrl must be an https link",
            ),
            "the Go app's Play page": (
                android("updateUrl", GO_PLAY),
                "android: updateUrl must lead to this app (com.kayachess.app), not com.kayabaduk.baduk1dan",
            ),
            "the Go app's Play testing page": (
                android("updateUrl", GO_PLAY_TESTING),
                "android: updateUrl must lead to this app (com.kayachess.app), not com.kayabaduk.baduk1dan",
            ),
            "the Go app in TestFlight": (
                ios("updateUrl", GO_TESTFLIGHT),
                "ios: updateUrl must lead to this app (6832832349), not 6830087955",
            ),
            "the Go app in the App Store": (
                ios("updateUrl", GO_APP_STORE),
                "ios: updateUrl must lead to this app (6832832349), not 6830087955",
            ),
            "a TestFlight page other than an invitation": (
                ios("fallbackUrl", "https://testflight.apple.com/v1/app/1234567890"),
                "ios: fallbackUrl must be TestFlight's site",
            ),
            "a fallback link that is not text": (ios("fallbackUrl", False), "ios: fallbackUrl must be text"),
            "a fallback link to another site": (
                ios("fallbackUrl", "https://testflight.apple.com.example.org/"),
                "ios: fallbackUrl must lead to",
            ),
        }
        for what, (manifest, problem) in {**unreadable, **top_level, **fields, **links}.items():
            with self.subTest(what):
                result = self.check(manifest)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(problem, result.stdout)
                self.assertIn("Do not publish it", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_notes_the_same_minimum_on_both_platforms_without_failing(self):
        note = "both platforms hold back builds below 1201"
        same = self.check(GOOD)
        self.assertEqual(same.returncode, 0, same.stdout + same.stderr)
        self.assertIn("note ", same.stdout)
        self.assertIn(note, same.stdout)
        self.assertIn("Play Console", same.stdout)
        for what, manifest in {"different minimums": ios("minimumBuild", 1202), "none held back": NONE}.items():
            with self.subTest(what):
                result = self.check(manifest)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("note ", result.stdout)

    def test_names_every_problem_at_once(self):
        manifest = android("minimumBuild", "1201")
        manifest["ios"]["updateUrl"] = PLAY
        result = self.check(manifest)
        self.assertIn("android: minimumBuild must be", result.stdout)
        self.assertIn("ios: updateUrl must lead to", result.stdout)
        self.assertIn("2 problem(s)", result.stderr)


if __name__ == "__main__":
    unittest.main()
