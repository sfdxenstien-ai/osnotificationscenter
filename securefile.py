#!/usr/bin/env python3
"""
securefile.py - password-protect / unlock a file (e.g. a .zip). Works on macOS and Windows.

Usage:
    python securefile.py lock    path/to/archive.zip        ->  path/to/data.dat
    python securefile.py unlock  path/to/data.dat           ->  restores the original file

Options:
    -o, --output PATH   write the result to PATH instead of the default name
    -f, --force         overwrite the output file if it already exists

The original filename is stored (encrypted) inside the locked file, so "unlock"
restores it automatically; you do not need to remember what it was.

You are asked for a password (typing is hidden). Locking asks twice to confirm.
Use the same password to unlock. If the password is lost, the file cannot be recovered.

Requires:  pip install cryptography
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
except ImportError:
    sys.exit("Missing dependency. Install it with:  pip install cryptography")

MAGIC = b"SF2\n"          # identifies files made by this script (not shown in the filename)
SALT_LEN = 16
NONCE_PREFIX_LEN = 8      # + 4-byte counter = 12-byte GCM nonce
TAG_LEN = 16
CHUNK = 1024 * 1024       # 1 MiB of plaintext per data chunk
HEADER_LEN = len(MAGIC) + SALT_LEN + NONCE_PREFIX_LEN
LOCKED_STEM = "data"      # neutral default name for locked files
LOCKED_SUFFIX = ".dat"    # neutral default extension for locked files


def derive_key(password: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode("utf-8"))


def nonce_for(prefix: bytes, index: int) -> bytes:
    return prefix + index.to_bytes(4, "big")


def read_chunks(f, size):
    """Yield (chunk, is_last). Always yields at least once (empty input -> one empty chunk)."""
    cur = f.read(size)
    while True:
        nxt = f.read(size)
        yield cur, not nxt
        if not nxt:
            return
        cur = nxt


def data_aad(header: bytes, index: int, is_last: bool) -> bytes:
    # Binding header, position and the "last" flag detects reordering/truncation.
    return header + index.to_bytes(4, "big") + (b"\x01" if is_last else b"\x00")


def lock_file(src: Path, dst: Path, password: str) -> None:
    salt = os.urandom(SALT_LEN)
    prefix = os.urandom(NONCE_PREFIX_LEN)
    header = MAGIC + salt + prefix
    aes = AESGCM(derive_key(password, salt))

    # Metadata = the original filename, encrypted under nonce index 0.
    meta_ct = aes.encrypt(nonce_for(prefix, 0), src.name.encode("utf-8"), header + b"META")

    with src.open("rb") as fin, dst.open("wb") as fout:
        fout.write(header)
        fout.write(len(meta_ct).to_bytes(4, "big"))
        fout.write(meta_ct)
        # Data chunks start at nonce index 1 (0 is reserved for metadata).
        for i, (chunk, last) in enumerate(read_chunks(fin, CHUNK), start=1):
            fout.write(aes.encrypt(nonce_for(prefix, i), chunk, data_aad(header, i, last)))


def unlock_file(src: Path, dst: Path, password: str) -> str:
    """Decrypt src into dst. Returns the original filename stored inside src."""
    with src.open("rb") as fin:
        header = fin.read(HEADER_LEN)
        if len(header) < HEADER_LEN or not header.startswith(MAGIC):
            raise ValueError("This file was not produced by securefile.py.")
        salt = header[len(MAGIC):len(MAGIC) + SALT_LEN]
        prefix = header[len(MAGIC) + SALT_LEN:]
        aes = AESGCM(derive_key(password, salt))

        mlen_raw = fin.read(4)
        if len(mlen_raw) < 4:
            raise ValueError("File is truncated or corrupted.")
        meta_ct = fin.read(int.from_bytes(mlen_raw, "big"))
        original_name = aes.decrypt(nonce_for(prefix, 0), meta_ct, header + b"META").decode("utf-8")

        with dst.open("wb") as fout:
            for i, (chunk, last) in enumerate(read_chunks(fin, CHUNK + TAG_LEN), start=1):
                fout.write(aes.decrypt(nonce_for(prefix, i), chunk, data_aad(header, i, last)))

    return original_name


def ask_password(confirm: bool) -> str:
    pw = getpass.getpass("Password: ")
    if not pw:
        sys.exit("Error: password cannot be empty.")
    if confirm and getpass.getpass("Confirm password: ") != pw:
        sys.exit("Error: passwords do not match.")
    return pw


def neutral_locked_name(folder: Path) -> Path:
    """A generic name like data.dat in folder, numbered if it already exists."""
    candidate = folder / f"{LOCKED_STEM}{LOCKED_SUFFIX}"
    n = 1
    while candidate.exists():
        candidate = folder / f"{LOCKED_STEM}-{n}{LOCKED_SUFFIX}"
        n += 1
    return candidate


def resolve_dst(dst: Path, src: Path, force: bool) -> Path:
    if dst.resolve() == src.resolve():
        sys.exit("Error: output path must be different from the input file.")
    if dst.exists() and not force:
        sys.exit(f"Error: {dst} already exists. Use -o to choose another name or -f to overwrite.")
    return dst


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Password-protect or unlock a file (e.g. a .zip).",
        epilog="Examples:\n"
               "  python securefile.py lock backup.zip            # -> data.dat\n"
               "  python securefile.py unlock data.dat            # restores backup.zip\n"
               "  python securefile.py unlock data.dat -o out.zip",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("mode", choices=["lock", "unlock"], help="what to do")
    parser.add_argument("file", help="path of the file to lock or unlock")
    parser.add_argument("-o", "--output", help="output file path (optional)")
    parser.add_argument("-f", "--force", action="store_true", help="overwrite output if it exists")
    args = parser.parse_args()

    src = Path(args.file).expanduser()
    if not src.is_file():
        sys.exit(f"Error: file not found: {src}")

    password = ask_password(confirm=(args.mode == "lock"))

    if args.mode == "lock":
        dst = Path(args.output).expanduser() if args.output else neutral_locked_name(src.parent)
        dst = resolve_dst(dst, src, args.force)

    # Write to a temp file first so a failed run never leaves a half-written output.
    # For unlock, the final name may come from inside the file, so use a temp next to the source.
    tmp = (dst if args.mode == "lock" else src).with_name(src.name + ".part")
    try:
        if args.mode == "lock":
            lock_file(src, tmp, password)
            os.replace(tmp, dst)
        else:
            original_name = unlock_file(src, tmp, password)
            dst = Path(args.output).expanduser() if args.output else src.with_name(original_name)
            dst = resolve_dst(dst, src, args.force)
            os.replace(tmp, dst)
    except InvalidTag:
        tmp.unlink(missing_ok=True)
        sys.exit("Error: wrong password, or the file is corrupted.")
    except ValueError as e:
        tmp.unlink(missing_ok=True)
        sys.exit(f"Error: {e}")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    action = "Locked" if args.mode == "lock" else "Unlocked"
    print(f"{action}: {src}  ->  {dst}")


if __name__ == "__main__":
    main()
