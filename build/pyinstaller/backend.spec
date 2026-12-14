# PyInstaller spec for backend.exe (one-folder).
# Alembic loads env.py and the numbered migration files from disk, so they ship as data files.
# The model catalogue (catalogue_dev.json until the signed one exists) is read from disk too, and
# so is the Network security script (aios_common/platforms/network-check.ps1), run with -File.
# Prompt masking, layer B: spaCy and its multilingual names-and-places model (xx_ent_wiki_sm)
# are collected whole: spaCy finds its components through entry points and registries, and the
# model's weights and config are data files read at load time.
# My secure knowledge, meaning search: ONNX Runtime and tokenizers are collected whole (native
# libraries). The search model itself is not shipped here: it is downloaded on request (R10).
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

hidden = (collect_submodules("aios_backend") + collect_submodules("db") + collect_submodules("uvicorn")
          + collect_submodules("aios_common") + collect_submodules("keyring.backends")
          + ["sqlcipher3", "sqlcipher3.dbapi2"])
datas = (collect_data_files("db", include_py_files=True, includes=["migrations/**/*"])
         + collect_data_files("aios_backend", includes=["apps/models/*.json", "provider_prices.json"])
         + collect_data_files("aios_common", includes=["platforms/*.ps1", "platforms/*.xml", "platforms/*.json"]))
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
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="backend", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="backend")
