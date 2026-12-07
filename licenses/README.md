# Licence texts

The licence texts for the AI models and third-party binaries that AIOS ships or downloads. Where an
upstream repository publishes a licence file, the text here is a verbatim copy of it at the pinned
revision, fetched from `https://huggingface.co/<repo>/raw/<revision>/LICENSE` (first on
2026-10-28). Where it publishes none, the table says where the text came from instead.

The sha256 values are of the bytes committed to Git. The exceptions are the two Qwen3 GGUF rows,
which record the upstream CRLF bytes; Git holds them with LF endings
(`05cab46843576551502bfdf712f84e93e6e9590d9997306ed4f6635ef82811d9`). A Windows checkout with `core.autocrlf=true`
may convert line endings, because `.gitattributes` has no rule for this folder yet (see
[Open items](#open-items-licence-review-2026-12-07)).

| File | Upstream repo @ revision | Licence | sha256 of file | Catalogue entries |
|---|---|---|---|---|
| `models/Qwen3-4B-LICENSE.txt` | `Qwen/Qwen3-4B` @ `1cfa9a7208912126459214e8b04321603b3df60c` | Apache-2.0 ("Copyright 2024 Alibaba Cloud") | `832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e` | `qwen3-4b-q4_k_m` |
| `models/Qwen3-8B-LICENSE.txt` | `Qwen/Qwen3-8B` @ `b968826d9c46dd6066d109eabc6255188de91218` | Apache-2.0 ("Copyright 2024 Alibaba Cloud") | `832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e` | `qwen3-8b-q4_k_m` |
| `models/Qwen3-4B-GGUF-LICENSE.txt` | `Qwen/Qwen3-4B-GGUF` @ `bc640142c66e1fdd12af0bd68f40445458f3869b` | Apache-2.0 ("Copyright 2025 Alibaba Cloud", CRLF line endings) | `5de36594c10839788a8c589443a8ef9d8b8d17c65a1b5807206ae037fc36c6bd` | `qwen3-4b-q4_k_m-qwen-gguf` (fallback) |
| `models/Qwen3-8B-GGUF-LICENSE.txt` | `Qwen/Qwen3-8B-GGUF` @ `7c41481f57cb95916b40956ab2f0b139b296d974` | Apache-2.0 ("Copyright 2025 Alibaba Cloud", CRLF line endings) | `5de36594c10839788a8c589443a8ef9d8b8d17c65a1b5807206ae037fc36c6bd` | `qwen3-8b-q4_k_m-qwen-gguf` (fallback) |
| `models/MiniCPM5-2B-GGUF-LICENSE.txt` | `openbmb/MiniCPM5-2B-GGUF` @ `2079a22f3beaa4e306449978533478fe0522f4b3` | Apache-2.0 ("Copyright [OpenBMB]"). The Hugging Face repo has no licence file; its model card says Apache-2.0 and links to the licence in GitHub `OpenBMB/MiniCPM`, copied here from commit `f4293a1a7bde05d1acce99488235792615fc241b` on 2026-11-10 | `202d02b14796563546e1a1d1e761410fa9e399bf7e1b85d8b43c972658341202` | `minicpm5-2b-q4_k_m-openbmb-gguf` (small) |
| `models/Ornith-1.5-9B-GGUF-LICENSE.txt` | `ornith-ai/Ornith-1.5-9B-GGUF` @ `abdd624b12ebf020b767fff532ff44fe552b28c3` | MIT ("Copyright (c) 2026 deepreinforce.ai"). Neither Hugging Face repo has a licence file (the card's `license_link` is a 404); its model card says MIT. Text copied from GitHub `ornith-ai/Ornith-1` at commit `7ad11eb9ea871255fcf78006077a12a9843cf57a` on 2026-11-10. **Open:** ask Ornith for the licence file of the 1.5 weights | `ba0b4cc44cd824e63b2aa20691ab8707ed7407a91b3772d8ed47896d8c4d9629` | `ornith-1.5-9b-q4_k_m-ornith-gguf` (medium) |
| `models/Sage-A1.5-GGUF-LICENSE.txt` | `mradermacher/Sage-A1.5-GGUF` @ `fedd56b69117f706f48d0ac4ec565e9211d4407d` (GGUF of `InternScience/Sage-A1.5` @ `0e3205cf441cf01df0c0d238cc4738d0e43b4ca7`) | Apache-2.0. Neither repository has a licence file; the model card declares `apache-2.0`. The file is a short provenance header plus the standard Apache-2.0 text, **not** a verbatim upstream copy | `29108e7059a30a30945478a4f1e7e3398a2d65fc624a18dab69a41e23c5129c3` | `sage-a1.5-q4_k_m-mradermacher-gguf` (large) |
| `models/Qwen3.8-27B-LICENSE.txt` | `unsloth/Qwen3.8-27B-GGUF` @ `4af51b3542f775b0a8e4b310bfb3f17e01c306c9` (GGUF of `Qwen/Qwen3.8-27B`) | Apache-2.0. The standard Apache-2.0 text with no provenance header. **Open:** record which repository and revision it was copied from, as for the other entries | `50cbab8a892c5f2993b8c7351a99182507472def3b1374558308605d99b86b32` | `qwen3.8-27b-ud-q4_k_m-unsloth-gguf` (large) |

The four Qwen3 4B/8B files serve the draft catalogue in `catalogue/`. The app's catalogue
(`services/backend/aios_backend/apps/models/catalogue_dev.json`) uses MiniCPM5, Ornith 1.5,
Sage A1.5 and Qwen3.8 27B.

The two Qwen3 base-repo files are byte-identical, and so are the two GGUF-repo files. The base and
GGUF texts differ only in the copyright year and the line endings. We keep one file per upstream
repo so each catalogue entry's `licence.reference` points at the exact text published with it.

## Redistribution notes (Apache-2.0 section 4)

When we ship a GGUF, we must also:

- ship a copy of the licence,
- state that we modified the files (conversion and quantisation count as changes), and
- keep any NOTICE file. None of the four upstream repos has a NOTICE file at the pinned revision.

The installer and the model download UI need to show the licence.

## Excluded

- **Llama 4**: the Llama 4 Community License is not Apache-2.0. See `docs/models/A-04-shortlist.md`.
- **Gemma 4** is Apache-2.0, but it is not in the catalogue yet. Its Hugging Face repos have no
  LICENSE file; the model card points to https://ai.google.dev/gemma/docs/gemma_4_license. If Gemma 4
  is added, file that Apache-2.0 text here.

## Bundled third-party binaries

| File | Upstream @ revision | Licence | Shipped in |
|---|---|---|---|
| `third-party/llama.cpp-LICENSE.txt` | `ggml-org/llama.cpp` @ `52e53a76df0298d2c316ae7e704eeec03b0bf478` (release b12111, `build/llama/manifest.json`) | MIT | installer: `resources/llama/` (CPU + Vulkan llama-server) |
| `third-party/whisper.cpp-LICENSE.txt` | `ggml-org/whisper.cpp` @ `d1be6fde11ac6e0407606b4e42fe72d34add8037` (release v1.9.5, `build/whisper/manifest.json`) | MIT | installer: `resources/whisper/` (CPU + Vulkan whisper-server, ADR 0016) |

llama.cpp and whisper.cpp publish the same ggml MIT text, so the two files are byte-identical in
Git. `build/llama/build.py` builds llama.cpp from source with OpenMP off, so no LLVM OpenMP runtime
(and no `LICENSE-LLVM-OpenMP`) ships.

The whole `licenses/` folder is copied into the installer as `resources/licenses/`
(`apps/desktop/electron-builder.yml`), next to AIOS's own `LICENSE.txt` and `NOTICE.txt`.
electron-builder adds `LICENSE.electron.txt` and `LICENSES.chromium.html` for Electron and Chromium
itself.

## Downloaded or bundled without a text in this folder

| Component | How it reaches the user | Licence | Text shipped? |
| --- | --- | --- | --- |
| Whisper speech model `ggml-small-q5_1.bin` (`ggerganov/whisper.cpp` @ `5359861c739e955e79d9a303bcbc70fb988958b1`; OpenAI Whisper weights) | Downloaded at setup or from Settings › Voice (`aios_backend/voice/model.py`) | MIT (OpenAI Whisper) | **No** |
| spaCy `xx_ent_wiki_sm` 3.8.0 (prompt masking, layer B) | Bundled in `backend.exe` | MIT. Trained on WikiNER, whose data is CC BY 4.0 (Nothman et al.) | Only as its `dist-info`, inside `backend.exe`'s `_internal` folder |
| SQLCipher 4.19.0 community + OpenSSL 3.6.0 + SQLite, statically linked into `sqlcipher3` 0.6.4 | Bundled in `backend.exe` | SQLCipher: BSD-style (Zetetic; binary redistributions must reproduce the notice). OpenSSL 3: Apache-2.0. SQLite: public domain. The `sqlcipher3` wrapper: zlib | **No** |
| CPython 3.12 runtime (PyInstaller) | Bundled in `backend.exe` and `evidence-writer.exe` | PSF-2.0 | **No** |
| Python packages in `backend.exe` (about 75; all permissive: MIT, BSD, Apache-2.0, ISC, PSF; `certifi` and part of `tqdm` MPL-2.0) | Bundled in `backend.exe` | See `pnpm sbom` | Partly: 24 packages carry their `dist-info` licences because `collect_all` pulls them in |
| Node packages in the UI and Electron main (about 215; MIT, ISC, 0BSD, BlueOak-1.0.0, Python-2.0) | Bundled in `resources/ui` and `app.asar` | See `pnpm sbom` | Partly: only the packages whose banners keep an `@license` comment in the Vite bundle |
| Fonts: Public Sans, IBM Plex Mono, Gloock (`@fontsource`) | Bundled in `resources/ui/assets` | SIL OFL 1.1 (the licence must accompany the fonts) | **No** |
| Microsoft Visual C++ runtime DLLs (`vcruntime140*.dll`, `msvcp140*.dll`, `concrt140.dll`, `vccorlib140.dll`) next to llama-server and whisper-server | Bundled in `resources/llama/*`, `resources/whisper/*` | Microsoft Visual Studio "Distributable Code" terms | Not needed as a text, but should be listed in the SBOM |

## Open items (licence review, 2026-12-07)

1. **A third-party notices file for the installer.** Generate one file (for example
   `THIRD-PARTY-NOTICES.txt`) at build time from `uv.lock` and `pnpm-lock.yaml`, with the
   licence text of every bundled Python and Node package. Add SQLCipher, OpenSSL, CPython, the
   three OFL fonts and the Whisper and spaCy models by hand. Ship it next to `NOTICE.txt`. The
   MIT, BSD and OFL licences require the notice to travel with binary copies, and today most of them
   do not.
2. **The speech model licence.** Add `models/whisper-ggml-small-LICENSE.txt` (OpenAI Whisper MIT).
   Show it where the speech model is downloaded, as for the AI models.
3. **Provenance of `Qwen3.8-27B-LICENSE.txt`.** Record its source repository and revision.
4. **Ornith 1.5.** Still waiting for a licence file for the 1.5 weights (see the table above).
5. **Line endings.** Add `licenses/** -text` to `.gitattributes`, so checkouts and the installer
   keep the committed bytes and the sha256 values above stay true. The Qwen3 GGUF texts were
   committed after a CRLF → LF conversion, so their committed bytes are no longer the upstream
   CRLF bytes. Re-add them once the rule is in place.
6. **Provider logos** (`apps/ui/src/assets/brands/`: Claude, OpenAI, Gemini, Mistral, Perplexity
   and others) are trademarks, not open-licence assets. Confirm with the legal contact (gates
   L1–L7) that showing them to identify the provider follows each brand's guidelines.
7. **`publisherName`** in `electron-builder.yml` is still a placeholder. The legal entity name
   also belongs in `NOTICE`.
