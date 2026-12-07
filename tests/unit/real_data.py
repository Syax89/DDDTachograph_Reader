"""Shared access to real DDD sample files.

The files in ``DDD/`` contain personal data (driver names, card numbers, VINs)
and are intentionally excluded from version control (see ``.gitignore``). Tests
that require them should cleanly skip when the folder is not present
(e.g. in CI) instead of failing.

Without ``DDD/`` the corpus helpers below (``corpus_files``, ``corpus_file``)
fall back to the committed C01 samples in ``tests/c01/``, so those tests run
in CI too. A test whose property no C01 sample has keeps its skip and says why.
"""
import glob
import json
import os
import shutil
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DDD_DIR = os.path.join(ROOT_DIR, "DDD")


def real_ddd_files():
    """Paths to present .ddd files, empty list if DDD/ is absent."""
    if not os.path.isdir(DDD_DIR):
        return []
    return [os.path.join(DDD_DIR, n) for n in sorted(os.listdir(DDD_DIR))
            if n.lower().endswith(".ddd")]


def require_real_file(name):
    """Return a named private fixture or skip only tests that require it.

    ``name`` may use ``*``/``?`` glob characters (e.g. match by the file's
    hash suffix): the private names carry plates, VINs and card numbers and
    must never be embedded in tracked code.
    """
    path = os.path.join(DDD_DIR, name)
    if not os.path.isfile(path):
        matches = sorted(glob.glob(path))
        if not matches:
            raise unittest.SkipTest(f"Private DDD fixture not available: {name}")
        path = matches[0]
    return path


#: Leading TRTP of a VU download (``0x76 TRTP``), per generation (Annex 1B
#: TREP table; Annex 1C TRTP table). ``0x76 0x06`` is a VU-relayed card image.
VU_TRTP = {
    "g1": frozenset(range(0x01, 0x06)),
    "g2": frozenset(range(0x21, 0x26)),
    "g22": frozenset({0x31, 0x32, 0x33, 0x35}),
}


def vu_generation(path):
    """``"g1"``/``"g2"``/``"g22"`` for a VU download, ``None`` for anything else.

    Read from the leading message header only, so tests can state which *kind*
    of file they need without knowing the private file names.
    """
    with open(path, "rb") as handle:
        head = handle.read(2)
    if len(head) != 2 or head[0] != 0x76:
        return None
    for generation, trtps in VU_TRTP.items():
        if head[1] in trtps:
            return generation
    return None


def real_vu_files(*generations):
    """Present VU downloads, optionally restricted to the given generations."""
    wanted = set(generations or VU_TRTP)
    return [path for path in real_ddd_files() if vu_generation(path) in wanted]


#: Hash-suffixed fixtures of the original author's private corpus. Assertions
#: that pin facts of *that* corpus (exact record counts, corpus-wide totals) run
#: only when all of them are present; any other corpus gets the invariants only.
AUTHOR_CORPUS_MARKERS = (
    "*_3B330594AC.ddd", "*_D47C4D98DF.ddd", "*98F20BEDC7.ddd", "*95537A1054.ddd",
)


def is_author_corpus():
    """True when ``DDD/`` holds the original author's private corpus."""
    return all(glob.glob(os.path.join(DDD_DIR, name))
               for name in AUTHOR_CORPUS_MARKERS)


HAS_REAL_FILES = bool(real_ddd_files())

requires_real_files = unittest.skipUnless(
    HAS_REAL_FILES,
    "real DDD files absent (DDD/ is git-ignored: contains personal data)")


# ── C01: the committed, anonymised and test-signed samples ────────────────
#
# ``tests/c01/`` holds six anonymised derivatives of real downloads, re-signed
# with test chains (see ``tests/c01/manifest.json`` and
# ``docs/developer/testing.md``). Without ``DDD/`` the corpus tests run on them,
# so CI exercises the real-file paths. A C01 sample is never a real verified
# file: it verifies only with its own test roots (``c01_trust_dir``).

C01_DIR = os.path.join(ROOT_DIR, "tests", "c01")
C01_MANIFEST = os.path.join(C01_DIR, "manifest.json")


def c01_samples():
    """The manifest's sample entries, empty list if the manifest is absent."""
    if not os.path.isfile(C01_MANIFEST):
        return []
    with open(C01_MANIFEST, encoding="utf-8") as handle:
        return json.load(handle).get("samples") or []


def c01_path(code):
    """Path of the C01 sample *code* (e.g. ``"C01-G1-V1"``), None if absent."""
    for sample in c01_samples():
        if sample["code"] == code:
            path = os.path.join(C01_DIR, sample["file"])
            return path if os.path.isfile(path) else None
    return None


def c01_files():
    """Paths to the present C01 samples, sorted by file name."""
    paths = (os.path.join(C01_DIR, sample["file"]) for sample in c01_samples())
    return sorted(path for path in paths if os.path.isfile(path))


def is_c01_sample(path):
    """True when *path* is one of the committed C01 samples."""
    real = os.path.realpath(path)
    return any(os.path.realpath(p) == real for p in c01_files())


def c01_trust_dir(path):
    """The test roots of the C01 sample at *path*; None for any other file.

    Pass it as ``TachoParser(..., trust_dir=...)`` where a test needs the
    sample's "Verified" verdict: with the program's ``certs/`` a C01 sample
    never verifies (the test chains are not anchored to the real ERCA roots).
    """
    real = os.path.realpath(path)
    for sample in c01_samples():
        if os.path.realpath(os.path.join(C01_DIR, sample["file"])) == real:
            return os.path.join(C01_DIR, sample["roots"])
    return None


def c01_merged_trust_dir(target_dir, *paths):
    """One trust folder holding the test roots of several C01 samples.

    The root files of different samples share names (``root.bin``), so each is
    copied under ``<code>-<name>``. A generation-1 sample brings only its G1 RSA
    key (136 bytes): the spare G2 ERCA certificate written next to it by
    ``card_crypto.write_card_test_roots`` carries the same CAR as every other
    test chain's and would shadow a G2 sample's own root. Returns *target_dir*.
    """
    os.makedirs(target_dir, exist_ok=True)
    for path in paths:
        roots = c01_trust_dir(path)
        if roots is None:
            raise ValueError(f"not a C01 sample: {os.path.basename(path)}")
        code = os.path.basename(roots)
        generation_1 = code.startswith("C01-G1-")
        for name in sorted(os.listdir(roots)):
            source = os.path.join(roots, name)
            if generation_1 and os.path.getsize(source) != 136:
                continue
            shutil.copyfile(source, os.path.join(target_dir, f"{code}-{name}"))
    return target_dir


def corpus_files():
    """The real files of ``DDD/`` when present, otherwise the C01 samples."""
    return real_ddd_files() or c01_files()


def corpus_vu_files(*generations):
    """VU downloads of :func:`corpus_files`, optionally by generation."""
    wanted = set(generations or VU_TRTP)
    return [path for path in corpus_files() if vu_generation(path) in wanted]


def corpus_file(name, c01):
    """The private fixture *name* when present, else the C01 sample *c01*.

    *c01* is the code of the sample with the property the test needs (the
    caller states it next to the call). Skips only when neither exists.
    """
    try:
        return require_real_file(name)
    except unittest.SkipTest:
        path = c01_path(c01)
        if path is None:
            raise unittest.SkipTest(
                f"Private DDD fixture not available and no C01 sample {c01}: "
                f"{name}") from None
        return path


def private_file(name, missing):
    """A private fixture whose property no C01 sample has.

    Skips without ``DDD/``, naming *missing* (what the six C01 samples lack),
    so the report says why the test cannot run on them.
    """
    try:
        return require_real_file(name)
    except unittest.SkipTest:
        raise unittest.SkipTest(
            f"no C01 sample has {missing}; private fixture {name} "
            "not available") from None


HAS_CORPUS = bool(corpus_files())

requires_corpus = unittest.skipUnless(
    HAS_CORPUS,
    "neither real DDD files (DDD/ is git-ignored) nor C01 samples are present")
