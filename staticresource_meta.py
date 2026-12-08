#!/usr/bin/env python3
"""
staticresource_meta.py - generate the Salesforce StaticResource metadata (-meta.xml)
for a given .zip, and optionally stage a ready-to-deploy folder. Works on macOS and Windows.

A zip deployed as a Salesforce static resource needs two things side by side:
    staticresources/MyResource.resource            (the zip bytes)
    staticresources/MyResource.resource-meta.xml   (this metadata file)

Usage:
    # Write both <name>.resource (a copy of the zip) and its -meta.xml
    # next to the zip (named after the zip):
    python staticresource_meta.py backup.zip

    # Choose the resource (API) name and cache setting:
    python staticresource_meta.py backup.zip -n MyAssets --cache Public

    # Stage a complete deployable tree (staticresources/ + optional package.xml):
    python staticresource_meta.py backup.zip -n MyAssets --stage build/ --package

Options:
    -n, --name NAME     resource API name (default: zip filename without extension)
    -o, --output PATH   write the -meta.xml to PATH (overrides the default location)
    --cache {Public,Private}
                        cacheControl value (default: Private)
    --content-type TYPE MIME type (default: application/zip)
    --stage DIR         also copy the zip + meta.xml into DIR/staticresources/
                        as <name>.resource / <name>.resource-meta.xml
    --package           with --stage, also write a package.xml for the resource
    --api-version VER   API version used in package.xml (default: 62.0)
    -f, --force         overwrite output files if they already exist

Notes:
    * The resource API name must start with a letter, contain only letters,
      numbers and underscores, and not end with an underscore or have two in a row.
    * cacheControl must be Public if the resource is served to unauthenticated
      users (e.g. referenced from a public Site/community page); otherwise Private.

Requires:  Python 3.6+  (standard library only - no pip install needed)
"""

import argparse
import re
import shutil
import sys
from pathlib import Path

DEFAULT_CACHE = "Private"
DEFAULT_CONTENT_TYPE = "application/zip"
DEFAULT_API_VERSION = "62.0"

# Salesforce API name rules: start with a letter, alphanumeric/underscore,
# no trailing underscore, no consecutive underscores.
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*$")


def valid_api_name(name: str) -> bool:
    return bool(NAME_RE.match(name)) and len(name) <= 40


def default_name_from_zip(zip_path: Path) -> str:
    """Turn a zip filename into a safe-ish default API name (invalid chars -> _)."""
    stem = zip_path.stem
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", stem).strip("_")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = "Resource_" + cleaned if cleaned else "Resource"
    return cleaned


def meta_xml(cache: str, content_type: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<StaticResource xmlns="http://soap.sforce.com/2006/04/metadata">\n'
        f"    <cacheControl>{cache}</cacheControl>\n"
        f"    <contentType>{content_type}</contentType>\n"
        "</StaticResource>\n"
    )


def package_xml(name: str, api_version: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Package xmlns="http://soap.sforce.com/2006/04/metadata">\n'
        "    <types>\n"
        f"        <members>{name}</members>\n"
        "        <name>StaticResource</name>\n"
        "    </types>\n"
        f"    <version>{api_version}</version>\n"
        "</Package>\n"
    )


def write_text(path: Path, text: str, force: bool) -> None:
    if path.exists() and not force:
        sys.exit(f"Error: {path} already exists. Use -f to overwrite.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def copy_file(src: Path, dst: Path, force: bool) -> None:
    if dst.exists() and not force:
        sys.exit(f"Error: {dst} already exists. Use -f to overwrite.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate the Salesforce StaticResource -meta.xml for a zip, "
                    "and optionally stage a deployable folder.",
        epilog="Examples:\n"
               "  python staticresource_meta.py backup.zip\n"
               "  python staticresource_meta.py backup.zip -n MyAssets --cache Public\n"
               "  python staticresource_meta.py backup.zip -n MyAssets --stage build/ --package",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("zip", help="path of the .zip file")
    parser.add_argument("-n", "--name", help="resource API name (default: zip filename)")
    parser.add_argument("-o", "--output", help="path for the -meta.xml (overrides default)")
    parser.add_argument("--cache", choices=["Public", "Private"], default=DEFAULT_CACHE,
                        help=f"cacheControl value (default: {DEFAULT_CACHE})")
    parser.add_argument("--content-type", default=DEFAULT_CONTENT_TYPE,
                        help=f"MIME type (default: {DEFAULT_CONTENT_TYPE})")
    parser.add_argument("--stage", help="also copy zip + meta.xml into STAGE/staticresources/")
    parser.add_argument("--package", action="store_true",
                        help="with --stage, also write package.xml")
    parser.add_argument("--api-version", default=DEFAULT_API_VERSION,
                        help=f"API version for package.xml (default: {DEFAULT_API_VERSION})")
    parser.add_argument("-f", "--force", action="store_true",
                        help="overwrite output files if they exist")
    args = parser.parse_args()

    src = Path(args.zip).expanduser()
    if not src.is_file():
        sys.exit(f"Error: file not found: {src}")
    if src.suffix.lower() != ".zip":
        print(f"Warning: {src.name} does not end in .zip (continuing anyway).", file=sys.stderr)

    name = args.name or default_name_from_zip(src)
    if not valid_api_name(name):
        sys.exit(
            f"Error: '{name}' is not a valid Salesforce API name.\n"
            "       Use -n to set one: start with a letter; letters, numbers, "
            "single underscores; no trailing underscore; max 40 chars."
        )

    meta = meta_xml(args.cache, args.content_type)
    written = []

    if args.stage:
        stage_dir = Path(args.stage).expanduser() / "staticresources"
        resource = stage_dir / f"{name}.resource"
        meta_path = stage_dir / f"{name}.resource-meta.xml"
        copy_file(src, resource, args.force)
        write_text(meta_path, meta, args.force)
        written += [resource, meta_path]
        if args.package:
            pkg_path = Path(args.stage).expanduser() / "package.xml"
            write_text(pkg_path, package_xml(name, args.api_version), args.force)
            written.append(pkg_path)
    else:
        # Default: write both the .resource (a copy of the zip) and its -meta.xml
        # next to the source zip.
        resource = src.with_name(f"{name}.resource")
        meta_path = (Path(args.output).expanduser() if args.output
                     else src.with_name(f"{name}.resource-meta.xml"))
        copy_file(src, resource, args.force)
        write_text(meta_path, meta, args.force)
        written += [resource, meta_path]

    print(f"Resource name : {name}")
    print(f"cacheControl  : {args.cache}")
    print(f"contentType   : {args.content_type}")
    print("Wrote:")
    for p in written:
        print(f"  {p}")


if __name__ == "__main__":
    main()
