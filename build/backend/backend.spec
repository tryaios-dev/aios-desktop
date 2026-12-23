# PyInstaller spec for backend.exe (one-folder).
# Alembic loads env.py and the numbered migration files from disk, so they ship as data files.
# The model catalogue (catalogue_dev.json until the signed one exists) is read from disk too, and
# so is the Network security script (aios_common/platforms/windows/network-check.ps1), run with -File.
# Prompt masking, layer B: spaCy and its multilingual names-and-places model (xx_ent_wiki_sm)
# are collected whole: spaCy finds its components through entry points and registries, and the
# model's weights and config are data files read at load time.
# My secure knowledge, meaning search: ONNX Runtime and tokenizers are collected whole (native
# libraries). The search model itself is not shipped here: it is downloaded on request (R10).
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

# keyring's Secret Service backend (Linux, B3) imports secretstorage and jeepney inside a try block;
# they are listed so a missing import can never fall back silently. Not installed on Windows.
hidden = (collect_submodules("aios_backend") + collect_submodules("db") + collect_submodules("uvicorn")
          + collect_submodules("aios_common") + collect_submodules("keyring.backends")
          + collect_submodules("secretstorage")
          + collect_submodules("jeepney", filter=lambda name: ".trio" not in name)
          + ["sqlcipher3", "sqlcipher3.dbapi2"])
# Documents as output (B4, B6, T10): AIOS's own .docx and .pptx templates ship as data files, and
# so do the XML parts python-docx and python-pptx read from disk when a file gets a footer, a
# numbering part or speaker notes.
datas = (collect_data_files("db", include_py_files=True, includes=["migrations/**/*"])
         + collect_data_files("aios_backend", includes=["apps/models/*.json", "provider_prices.json",
                                                        "office/templates/*"])
         + collect_data_files("docx") + collect_data_files("pptx")
         + collect_data_files("aios_common", includes=["platforms/windows/*.ps1", "platforms/windows/*.xml", "platforms/windows/*.json"]))
binaries = []
for package in ("spacy", "thinc", "xx_ent_wiki_sm", "spacy_legacy", "spacy_loggers", "srsly",
                "blis", "cymem", "preshed", "murmurhash", "catalogue", "confection", "wasabi",
                "onnxruntime", "tokenizers"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hidden += [m for m in pkg_hidden if ".tests" not in m]  # their test suites do not ship

a = Analysis(["../../services/backend/aios_backend/__main__.py"],
             pathex=["../../services/backend", "../../packages/py/aios-common/src"],
             hiddenimports=hidden, datas=datas, binaries=binaries)
# Linux: HTTPS and hashing use the system's OpenSSL (libssl3t64, a dependency of the .deb), which
# Ubuntu patches through apt; AIOS has no update check there (P6), so a bundled copy would never
# get its fixes (ADR 0019). These are the Linux file names only: Windows has no system OpenSSL
# and keeps its own DLLs. SQLCipher and cryptography carry their own crypto inside their wheels.
SYSTEM_OPENSSL = {"libssl.so.3", "libcrypto.so.3"}
a.binaries = [b for b in a.binaries if b[0].rsplit("/", 1)[-1] not in SYSTEM_OPENSSL]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="backend", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="backend")
