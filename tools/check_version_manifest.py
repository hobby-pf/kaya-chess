#!/usr/bin/env python3
"""Checks version.json, which tells older builds of the app to update, before it is published.

The app reads it from https://hobby-pf.github.io/kaya-chess/version.json when it opens. A file
the app cannot read changes nothing on the phones: each keeps the last rule it read, so a broken file
published while lowering minimumBuild leaves every build held back as it was. This check is stricter
than the app on purpose, so that every file it passes is one the app reads on both platforms.
Standard library only:

    python3 -I tools/check_version_manifest.py [path]

Without a path it checks version.json at the top of this repository.
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "version.json"

# The app gives up on a larger answer.
MAX_BYTES = 64 * 1024

# The layout the app reads.
SCHEMA = 1

# A manifest nests two levels: the file's object, and in it the readme's list and each platform's object.
# A file nested deeper fails for that alone, as nothing the app reads nests further, and before it is
# parsed, so that every Python answers alike: some raise RecursionError on deep nesting, others parse
# tens of thousands of levels.
MAX_DEPTH = 32

# Store builds stay below this (1000 + run number x 100 + attempt, in the app's Release workflows), and
# CI's test builds take it and up, so that no minimumBuild holds them back. A minimumBuild from here
# would hold back every store build, with no update to offer them.
CI_BUILDS = 900_000

PLATFORMS = ("android", "ios")
TOP_LEVEL = {"schema", "readme", *PLATFORMS}
FIELDS = {"minimumBuild", "latestVersion", "updateUrl", "fallbackUrl"}
REQUIRED = ("minimumBuild", "latestVersion", "updateUrl")

# A field other manifests of this layout carry, and why this one has none.
NOT_HERE = {"message": "the update screen's words are the app's own, in its five languages"}

# As pubspec.yaml names a version, and the update screen shows it: '1.1.0'. The app compares versions part by
# part and reads no part longer than nine digits.
VERSION = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")

# This app in each store, so that a link copied from another app's manifest does not pass.
PLAY_PACKAGE = "com.kayachess.app"
APP_STORE_ID = "6832832349"
OURS = {"android": PLAY_PACKAGE, "ios": APP_STORE_ID}

# Where each platform's links may lead: the store's own site over https, or on iPhones the TestFlight
# app. The app opens nothing else.
STORE_HOSTS = {"android": {"play.google.com"}, "ios": {"testflight.apple.com", "apps.apple.com"}}
TESTFLIGHT = re.compile(r"itms-beta://beta\.itunes\.apple\.com/v1/app/(\d+)")

# The pages on those sites that the app takes (UpdateRule.storeLink), each with what to write instead.
# Written out in full rather than as the app reads them, so that a path the app would read as another
# page, such as one with '.' in it or an escape for a letter, does not pass: a group named app is the
# app the page is for. Google Play's details page names its app in the query, checked apart.
PLAY_DETAILS = "/store/apps/details"
PAGES = {
    "play.google.com": (
        re.compile(r"/store/apps/details/?|/apps/testing/(?P<app>[^/]*)/?"),
        f"this app's page (https://play.google.com{PLAY_DETAILS}?id={PLAY_PACKAGE}) or its testing page",
    ),
    "testflight.apple.com": (
        re.compile(r"/?|/join/[A-Za-z0-9]+/?"),
        "TestFlight's site (https://testflight.apple.com/) or an invitation (https://testflight.apple.com/join/...)",
    ),
    "apps.apple.com": (
        re.compile(r"(?:/[a-z]{2})?/app(?:/[^/]+)?/id(?P<app>[0-9]+)/?"),
        f"this app's page (https://apps.apple.com/app/id{APP_STORE_ID})",
    ),
}

# The characters a link may hold, percent escapes included; no spaces.
LINK = re.compile(r"(?:[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=]|%[0-9A-Fa-f]{2})+")


def unique_keys(pairs):
    keys = [key for key, _ in pairs]
    repeated = sorted({key for key in keys if keys.count(key) > 1})
    if repeated:
        raise ValueError(f"a field appears twice in one object: {', '.join(repeated)}")
    return dict(pairs)


def no_constant(name):
    raise ValueError(f"{name} is not a number the app reads")


class TooDeep(ValueError):
    """A file nested deeper than MAX_DEPTH, which no manifest is."""


def depth(text):
    """How deeply the arrays and objects of the JSON text nest, read without parsing it."""
    deepest = level = 0
    in_text = escaped = False
    for char in text:
        if in_text:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_text = False
        elif char == '"':
            in_text = True
        elif char in "[{":
            level += 1
            deepest = max(deepest, level)
        elif char in "]}":
            level -= 1
    return deepest


def load(path):
    """The manifest at path, read as the app reads it; raises ValueError (TooDeep among them), RecursionError or
    OSError otherwise."""
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        raise ValueError(f"{len(data)} bytes, more than the {MAX_BYTES} the app reads")
    if data.startswith(b"\xef\xbb\xbf"):
        raise ValueError("it starts with a byte order mark; save it as UTF-8 without one")
    text = data.decode("utf-8")
    if depth(text) > MAX_DEPTH:
        raise TooDeep(f"it is nested too deeply: more than {MAX_DEPTH} levels, where a manifest has two")
    return json.loads(text, object_pairs_hook=unique_keys, parse_constant=no_constant)


def is_whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def unknown(where, key):
    why = f" ({NOT_HERE[key]})" if key in NOT_HERE else ""
    return f"{where}unknown field {key!r}{why}"


def link_problem(platform, url):
    if not isinstance(url, str):
        return f"must be text, not {url!r}"
    if not LINK.fullmatch(url):
        return f"holds characters a link cannot, such as spaces: {url!r}"
    # The app reads escapes as UTF-8 and takes no link with any other bytes.
    try:
        unquote(url, errors="strict")
    except UnicodeDecodeError:
        return f"holds escapes that are not UTF-8 text: {url!r}"
    if platform == "ios" and (testflight := TESTFLIGHT.fullmatch(url)):
        named = testflight[1]
    else:
        try:
            parts = urlsplit(url)
        except ValueError:
            # Such as a '[' in the address that opens no IPv6 address, which the app takes for no link either.
            return f"is not a link the app can read: {url!r}"
        hosts = " or ".join(sorted(STORE_HOSTS[platform]))
        if parts.scheme != "https":
            app = " or the TestFlight app (itms-beta://beta.itunes.apple.com/v1/app/...)" if platform == "ios" else ""
            return f"must be an https link to {hosts}{app}: {url!r}"
        # The whole address part, so that no name, password or port rides along.
        if parts.netloc not in STORE_HOSTS[platform]:
            return f"must lead to {hosts}: {url!r}"
        page, instead = PAGES[parts.netloc]
        if not (match := page.fullmatch(parts.path)):
            return f"must be {instead}: {url!r}"
        named = match["app"] if "app" in page.groupindex else None
        if parts.path.rstrip("/") == PLAY_DETAILS:
            # Blank ones too, which the app reads as an id: of two ids, Play might show either app.
            named = ",".join(parse_qs(parts.query, keep_blank_values=True).get("id", []))
    if named is not None and named != OURS[platform]:
        return f"must lead to this app ({OURS[platform]}), not {named or 'no app'}: {url!r}"
    return None


def platform_problems(platform, rule):
    if not isinstance(rule, dict):
        return [f"{platform}: missing or not an object; builds held back there would stay held back"]
    problems = [unknown(f"{platform}: ", key) for key in sorted(set(rule) - FIELDS)]
    problems += [f"{platform}: {key} is missing" for key in REQUIRED if key not in rule]
    build = rule.get("minimumBuild")
    if "minimumBuild" in rule and not (is_whole(build) and 0 <= build < CI_BUILDS):
        problems.append(
            f"{platform}: minimumBuild must be a whole number from 0 to {CI_BUILDS - 1}, not {build!r} "
            f"(from {CI_BUILDS} up are CI's test builds, which no store build reaches)"
        )
    version = rule.get("latestVersion")
    if "latestVersion" in rule and not (isinstance(version, str) and VERSION.fullmatch(version)):
        problems.append(f"{platform}: latestVersion must be a version such as 1.1.0, not {version!r}")
    for key in ("updateUrl", "fallbackUrl"):
        if key in rule and (problem := link_problem(platform, rule[key])):
            problems.append(f"{platform}: {key} {problem}")
    return problems


def problems_in(manifest):
    """What keeps the app from reading manifest on either platform, or makes it likely a mistake."""
    if not isinstance(manifest, dict):
        return ["the file must hold one JSON object"]
    problems = [unknown("", key) for key in sorted(set(manifest) - TOP_LEVEL)]
    schema = manifest.get("schema")
    if not (is_whole(schema) and schema == SCHEMA):
        problems.append(f"schema must be the number {SCHEMA}, which the app reads, not {schema!r}")
    readme = manifest.get("readme", [])
    if not (isinstance(readme, list) and all(isinstance(line, str) and line.strip() for line in readme)):
        problems.append("readme must be a list of lines of text")
    for platform in PLATFORMS:
        problems += platform_problems(platform, manifest.get(platform))
    return problems


def main(argv):
    path = Path(argv[1]).resolve() if len(argv) > 1 else MANIFEST
    name = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    try:
        manifest = load(path)
    except TooDeep as error:
        # The app reads past it; this check does not.
        problems = [str(error)]
    except RecursionError:
        problems = ["the app cannot read it: it is nested too deeply"]
    except (OSError, ValueError) as error:
        problems = [f"the app cannot read it: {error}"]
    else:
        problems = problems_in(manifest)
    if problems:
        for problem in problems:
            print(f"FAIL {name}: {problem}")
        sys.exit(f"\n{len(problems)} problem(s) in {name}. Do not publish it: phones keep the last rule they read.")
    for platform in PLATFORMS:
        rule = manifest[platform]
        build = rule["minimumBuild"]
        held = "holds back no build" if build == 0 else f"holds back builds below {build}"
        print(f"ok   {name}: {platform} {held}, new version {rule['latestVersion']}")
    # The stores' builds are numbered by two workflows that count apart, so the same number on both is
    # often right but is also what copying one into the other gives: it would hold back every build of
    # a platform that has none so high.
    android, ios = (manifest[platform]["minimumBuild"] for platform in PLATFORMS)
    if android == ios != 0:
        print(
            f"note {name}: both platforms hold back builds below {android}. Each store numbers its builds"
            " apart: check that number in Play Console's version codes and in TestFlight's build list."
        )
    print(f"\n{name} is one the app reads on both platforms.")


if __name__ == "__main__":
    main(sys.argv)
