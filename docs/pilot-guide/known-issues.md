# Known issues in the pilot build (N-03, draft)

Updated 7 Dec 2026. The full list with impact and effort is in [../gap-log.md](../gap-log.md).

| Issue | What you see | What to do |
| --- | --- | --- |
| The installer is not signed yet | "Windows protected your PC" when installing | **More info** > **Run anyway**, only for an installer from the AIOS team |
| The update server is not set up yet | **Settings > General > Check now** never finds a new version | Install the new version over the old one when the AIOS team sends it; your data is kept |
| Company server answers are only available where an operator has set them up | A Company conversation cannot be answered, and pictures cannot be made | Keep the conversation Local for the pilot |
| Cloud AI models need your own API key | **Resources** asks for a key from the provider (Claude, ChatGPT, Gemini, DeepSeek, Kimi, Mistral, Perplexity, or Hunyuan Video through fal.ai). The provider bills you directly | Link one only if your organisation allows it. AIOS asks before anything is sent and hides private details first |
| The price list cannot be refreshed yet | Costs are estimates from the price list that came with AIOS. After 30 days, **Resources** says *These prices may be out of date*, and **Check again** does not find a newer list | The provider's bill is the real figure. Set a monthly limit when you link |
| Pictures cannot be made with a linked cloud model | Only video can be made with a linked model (Hunyuan Video) | Pictures need the company server |
| Voice needs its speech model | *Voice needs its speech model* when you choose the microphone | Download it in **Settings > Voice** (needs internet once, or skip it) |
| An answer interrupted by a crash | The question and the words written so far are kept, marked as not finished | Choose **Ask again** for a full answer |
| Long conversations | AIOS keeps a summary of older messages; the model sees the most recent ones in full | Start a new conversation for a new topic |
| First start after installing is slow | "Starting AIOS…" for up to two minutes | Wait; Windows checks the new program once |
