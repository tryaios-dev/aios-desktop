"""Where each model fits on this computer, how fast it writes, and the one AIOS suggests.

Pure logic, the same on every OS; the hardware comes from the platform layer and the engine's
``--list-devices`` (``hardware.py``). The app only shows what this returns.

1. Budget. Graphics card: the free memory llama-server reports, minus the 1 GiB it keeps free
   itself (``--fit``). Built-in graphics share system memory and count as no card. System
   memory: what the OS can use, minus room for the OS, other programs and AIOS. Installed
   memory is only for the 8 GB minimum. Unified memory (Apple silicon) is one budget, so nothing
   is counted twice: the whole model must fit the system memory budget. Of it, the graphics
   processor may use what the OS allows (the free memory the engine reports). What fits there
   runs on it, and the rest of the layers run on the processor.
2. Fit. Fully on the card; split (a mixture-of-experts model moves its experts to system
   memory first, any other model moves whole layers); only on the processor; or it does not
   fit. System memory is only needed for what is not on the card.
3. Speed. Writing reads the model's active weights once per word, so the time per token is
   bytes read on the card / card bandwidth + bytes read in system memory / memory bandwidth
   (the two parts run one after the other, so their times add up). After a speed test, the
   bandwidth it shows replaces the estimate for models that run the same way (fully on the
   card, or only on the processor); a test of a split model scales both by the same factor.
   The latest test on each engine build counts. Without a test, an unknown memory or card speed
   is a cautious guess, and few processor cores cap the speed too (an older computer is held
   back by its processor, not only its memory). Reading the prompt is limited by computing:
   the first word comes after the prompt is read.
4. Step size. On the graphics card the engine can read the prompt in bigger steps (2048 or
   4096 tokens instead of 512): much faster for a model partly in system memory, but the bigger
   working buffers take card memory and can push part of the model off the card. The biggest
   step the catalogue lists for the model whose estimated writing speed stays within
   ``STEP_WRITING_LOSS`` of the speed at 512 (``step_size``). With unified memory it stays at
   512 (see ``_estimate``).
5. Pick. The best model that writes at least ``MIN_TOKENS_PER_SECOND`` (the app's "Slow"
   limit), shows its first word within ``FIRST_WORD_LIMIT_S`` (AC-04) and meets its catalogue
   minimum (enough installed memory, or a large enough card). Better is the higher tier, then
   the model that does more work per word. If none is fast enough, the fastest one that fits
   and meets its minimum. A model below its minimum can still be chosen by hand.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from aios_backend.apps.models.catalogue import Entry
from aios_backend.engine.launcher import CONTEXT_TOKENS, DEFAULT_STEP

GIB = 1024**3
GB = 10**9

MIN_RAM_GB, MIN_FREE_DISK_GB = 8, 10  # below either, nothing is suggested
WORKING_SPACE_BYTES = 2 * GIB  # free disk kept on top of the model file
CARD_MARGIN_BYTES = GIB  # llama-server --fit leaves this free on each device
SYSTEM_RESERVE_BYTES = 4 * GIB  # Windows, other programs and AIOS itself
ENGINE_BUFFERS_BYTES = GIB // 2  # the engine's working buffers next to the weights
DEFAULT_CONTEXT_BYTES_PER_TOKEN = 32 * 1024  # an entry that does not say
# The catalogue gives the context size for a q8_0 cache (34 bytes per 32 values). The CPU build
# keeps an f16 cache (2 bytes a value, launcher.CACHE_TYPE), so on the processor it is bigger.
PROCESSOR_CACHE_FACTOR = 2 / (34 / 32)

MIN_TOKENS_PER_SECOND = 8.0  # the app shows "Slow" below this (about 6 words a second)
FIRST_WORD_LIMIT_S = 10.0  # AC-04
# A bigger step may cost at most this share of the writing speed. Measured on an 8 GB card at
# b12111: Sage lost nothing at 4096 and read 3.5 times faster; Standard, nearly filling the
# card, lost a third of its writing speed for a tenth more reading speed.
STEP_WRITING_LOSS = 0.1
# AC-04 times "a short answer": what the engine has not read yet when a question arrives. The
# system prompt with the chat template (about 50 tokens), a short question (about 20) and the
# earlier turns of a short conversation (about 80). The engine keeps what it already read, so
# later questions wait less; a long document excerpt waits longer, as the app already says.
TYPICAL_PROMPT_TOKENS = 150

# Share of the peak bandwidth the engine reaches when writing.
PROCESSOR_EFFICIENCY = 0.5
CARD_EFFICIENCY = 0.7
# When the hardware does not say (Linux cannot read the memory speed without administrator
# rights): DDR4-1600 with two channels, an older computer's memory. A speed test corrects it.
DEFAULT_MEMORY_GBS = 25.6
# Writing on the processor also needs computing: bytes of weights a physical core gets through
# a second. Set from a 2015 laptop (i7-6500U, 2 cores): MiniCPM 2B at about 8 tokens a second.
# With 8 or more cores the memory is the limit, as before.
WRITE_BYTES_PER_CORE = 6.4 * GB
# A card whose speed is not known (AIOS reads it only for NVIDIA cards on Windows): the slow
# end of cards with that much memory. 2 GB: Radeon R7 M340, GT 730 (14-40 GB/s). 4 GB: GTX 1050
# Ti, RX 560, MX450 (80-112). 6-8 GB: RX 6600, GTX 1060, RX 6500 XT 8 GB (144-256). Larger: RTX
# 3060 12 GB, RX 7600 XT, RX 6700 XT (288-384). (Under so many GiB, GB/s.)
UNKNOWN_CARD_GBS = ((3, 15.0), (5, 60.0), (10, 150.0))
UNKNOWN_LARGE_CARD_GBS = 250.0
# Reading the prompt: bytes of weights processed a second, per physical processor core (Light
# read about 44 tokens a second on 4 cores of an i9-12900H, llama-server, CPU only) and on a
# graphics card. Used until a speed test measures this computer's own reading speed.
PROCESSOR_READ_BYTES_PER_CORE = 17 * GB
CARD_READ_BYTES = 4000 * GB

RunsOn = Literal["card", "split", "processor"]
Problem = Literal["disk", "memory"]
TIER_RANK = {"small": 0, "medium": 1, "large": 2}


@dataclass(frozen=True)
class Machine:
    ram_gb: int  # installed: only for the minimum
    usable_ram_bytes: int
    free_disk_gb: int
    cores: int  # physical processor cores
    memory_gbs: float | None  # system memory peak bandwidth
    card_free_bytes: int  # free memory on the graphics card the engine uses; 0 = none
    card_gbs: float | None  # the card's peak bandwidth
    card_total_bytes: int = 0  # the card's memory; 0 if not known (then its free memory counts)
    # The graphics processor shares the system memory (Apple silicon): card and system memory
    # are one budget, not two.
    unified: bool = False

    @property
    def card_bytes(self) -> int:
        """The card's memory, for its minimum and its guessed speed; 0 without a card."""
        return (self.card_total_bytes or self.card_free_bytes) if self.card_free_bytes else 0


@dataclass(frozen=True)
class Measured:
    """A speed test: the model it ran and the engine build it ran on."""

    entry_id: str
    tokens_per_second: float
    build: str  # cpu | vulkan | metal
    prompt_tokens_per_second: float | None = None  # reading the prompt; None if not measured


@dataclass(frozen=True)
class Estimate:
    entry: Entry
    runs_on: RunsOn | None  # None: it does not fit
    problem: Problem | None  # why it does not fit
    tokens_per_second: float | None  # writing speed
    first_word_s: float | None  # wait for the first word, with the model loaded
    measured: bool  # tokens_per_second is this computer's speed test, not an estimate
    card_bytes: float  # bytes read per token on the card ...
    memory_bytes: float  # ... and in system memory
    below_minimum: bool = False  # less than the catalogue's minimum memory and card memory
    step: int = DEFAULT_STEP  # tokens the engine reads in one step on the card (-b/-ub)

    @property
    def fast_enough(self) -> bool:
        return (
            self.runs_on is not None
            and (self.tokens_per_second or 0) >= MIN_TOKENS_PER_SECOND
            and (self.first_word_s or 0) <= FIRST_WORD_LIMIT_S
        )


@dataclass(frozen=True)
class _Speeds:
    card: float  # effective bytes a second when writing
    memory: float
    card_read: float  # bytes of weights a second when reading the prompt
    memory_read: float


def _active(entry: Entry) -> tuple[int, float]:
    """(dense bytes, expert bytes read per token)."""
    expert = min(entry.expert_bytes, entry.size_bytes)
    return entry.size_bytes - expert, expert * entry.expert_share_per_token


def _placement(
    entry: Entry, m: Machine, installed: bool, step_bytes: int = 0
) -> tuple[RunsOn | None, Problem | None, float, float]:
    """Where the model runs, why it cannot, and bytes read per token on the card and in system
    memory. An installed model already has its space on the drive. ``step_bytes``: extra card
    memory for a step size bigger than the default."""
    if not installed and m.free_disk_gb * GIB < entry.size_bytes + WORKING_SPACE_BYTES:
        return None, "disk", 0.0, 0.0
    per_token = entry.context_bytes_per_token
    if per_token is None:
        per_token = DEFAULT_CONTEXT_BYTES_PER_TOKEN
    fixed = per_token * CONTEXT_TOKENS + ENGINE_BUFFERS_BYTES  # context and buffers
    card = max(0, m.card_free_bytes - CARD_MARGIN_BYTES - step_bytes)
    memory = max(0, m.usable_ram_bytes - SYSTEM_RESERVE_BYTES)
    dense, expert_read = _active(entry)
    expert = entry.size_bytes - dense
    share = entry.expert_share_per_token
    on_processor = per_token * PROCESSOR_CACHE_FACTOR * CONTEXT_TOKENS + ENGINE_BUFFERS_BYTES

    if m.unified:
        # One budget: the whole model and its context must fit the system memory. Of it, the
        # graphics processor may use what the OS allows (``card``); llama-server's --fit puts as
        # many layers there as fit and runs the rest on the processor, as on a card. The step size
        # is always the default here (``_estimate``), so there is no ``step_bytes`` to count.
        if entry.size_bytes + fixed > memory:
            return None, "memory", 0.0, 0.0
        if entry.size_bytes + fixed <= card:
            return "card", None, dense + expert_read, 0.0
        if card > fixed:
            layers = (card - fixed) / entry.size_bytes
            active = dense + expert_read
            return "split", None, layers * active, (1 - layers) * active
        if entry.size_bytes + on_processor > memory:  # the CPU build's bigger cache
            return None, "memory", 0.0, 0.0
        return "processor", None, 0.0, dense + expert_read
    if entry.size_bytes + fixed <= card:
        return "card", None, dense + expert_read, 0.0
    if card > fixed and expert and dense + fixed <= card:
        on_card = card - dense - fixed  # experts that still fit next to the rest
        in_memory = expert - on_card
        if in_memory > memory:
            return None, "memory", 0.0, 0.0
        return "split", None, dense + on_card * share, in_memory * share
    if card > fixed:
        layers = (card - fixed) / entry.size_bytes  # share of the layers on the card
        if (1 - layers) * entry.size_bytes > memory:
            return None, "memory", 0.0, 0.0
        active = dense + expert_read
        return "split", None, layers * active, (1 - layers) * active
    if entry.size_bytes + on_processor > memory:
        return None, "memory", 0.0, 0.0
    return "processor", None, 0.0, dense + expert_read


def unknown_card_gbs(card_bytes: int) -> float:
    """A cautious bandwidth for a card of this size whose speed is not known."""
    return next(
        (gbs for under, gbs in UNKNOWN_CARD_GBS if card_bytes < under * GIB),
        UNKNOWN_LARGE_CARD_GBS,
    )


def below_minimum(entry: Entry, m: Machine) -> bool:
    """The catalogue's minimum: enough installed memory, or a card with enough memory."""
    if m.ram_gb >= entry.min_ram_gb:
        return False
    return not (entry.min_vram_gb and round(m.card_bytes / GIB) >= entry.min_vram_gb)


def _speeds(m: Machine) -> _Speeds:
    memory = (m.memory_gbs or DEFAULT_MEMORY_GBS) * GB * PROCESSOR_EFFICIENCY
    return _Speeds(
        card=(m.card_gbs or unknown_card_gbs(m.card_bytes)) * GB * CARD_EFFICIENCY,
        memory=min(memory, WRITE_BYTES_PER_CORE * max(1, m.cores)),
        card_read=CARD_READ_BYTES,
        memory_read=PROCESSOR_READ_BYTES_PER_CORE * max(1, m.cores),
    )


def _estimate(entry: Entry, m: Machine, s: _Speeds, installed: frozenset[str]) -> Estimate:
    """At the biggest step size that keeps the model where it is and its writing speed within
    ``STEP_WRITING_LOSS`` of the speed at the default step. With unified memory (Metal) always at
    the default step: bigger ones were measured on Vulkan only, where they save copying the part
    of the model in system memory to the card. Shared memory needs no such copy, so they would
    likely only take memory. To be measured before macOS ships (ADR 0024, D8)."""
    base = _at_step(entry, m, s, installed, 0)
    if m.unified or base.runs_on not in ("card", "split") or not base.tokens_per_second:
        return base
    for step, step_bytes in sorted(entry.card_step_bytes, reverse=True):
        x = _at_step(entry, m, s, installed, step_bytes)
        speed = x.tokens_per_second or 0
        if x.runs_on == base.runs_on and speed >= base.tokens_per_second * (1 - STEP_WRITING_LOSS):
            return replace(x, step=step)
    return base


def _at_step(
    entry: Entry, m: Machine, s: _Speeds, installed: frozenset[str], step_bytes: int
) -> Estimate:
    runs_on, problem, card_bytes, memory_bytes = _placement(
        entry, m, entry.id in installed, step_bytes
    )
    if runs_on is None:
        return Estimate(entry, None, problem, None, None, False, 0.0, 0.0, below_minimum(entry, m))
    seconds = card_bytes / s.card + memory_bytes / s.memory
    reading = card_bytes / s.card_read + memory_bytes / s.memory_read
    return Estimate(
        entry,
        runs_on,
        None,
        1 / seconds if seconds > 0 else None,
        TYPICAL_PROMPT_TOKENS * reading,
        False,
        card_bytes,
        memory_bytes,
        below_minimum(entry, m),
    )


def _ran(entry: Entry, m: Machine, build: str) -> tuple[float, float] | None:
    """Bytes read per token on the card and in system memory when a speed test ran this model:
    the CPU build runs it all on the processor; the GPU build places it as estimated, at the
    step size it starts the model with."""
    if build == "cpu":
        dense, expert_read = _active(entry)
        return 0.0, dense + expert_read
    step_bytes = dict(entry.card_step_bytes).get(step_size(entry, m), 0)
    runs_on, _, card_bytes, memory_bytes = _placement(entry, m, True, step_bytes)
    return None if runs_on is None else (card_bytes, memory_bytes)


def _calibrated(s: _Speeds, card_bytes: float, memory_bytes: float, test: Measured) -> _Speeds:
    """The speeds that give the test's own result. A model fully on the card sets the card's
    speed, one on the processor the memory's; a split one scales both by the same factor."""
    tps, reads = test.tokens_per_second, test.prompt_tokens_per_second
    if not memory_bytes:
        s = replace(s, card=tps * card_bytes)
        return replace(s, card_read=reads * card_bytes) if reads else s
    if not card_bytes:
        s = replace(s, memory=tps * memory_bytes)
        return replace(s, memory_read=reads * memory_bytes) if reads else s
    factor = tps * (card_bytes / s.card + memory_bytes / s.memory)
    s = replace(s, card=s.card * factor, memory=s.memory * factor)
    if reads:
        factor = reads * (card_bytes / s.card_read + memory_bytes / s.memory_read)
        s = replace(s, card_read=s.card_read * factor, memory_read=s.memory_read * factor)
    return s


def estimate(
    machine: Machine,
    entries: Iterable[Entry],
    measured: Sequence[Measured] = (),
    installed: Iterable[str] = (),
) -> list[Estimate]:
    """Every entry on this machine. ``measured``: the latest speed test on each engine build,
    oldest first. Each calibrates the part it ran on (see ``_calibrated``): its writing speed,
    and its prompt reading speed when the test measured it. The tested model shows the test's
    own speed when it would run the same way now."""
    entries = list(entries)
    have = frozenset(installed)
    by_id = {e.id: e for e in entries}
    speeds = _speeds(machine)
    for test in measured:
        tested = by_id.get(test.entry_id)
        ran = _ran(tested, machine, test.build) if tested else None
        if ran is not None and any(ran):
            speeds = _calibrated(speeds, *ran, test)
    found = {e.id: _estimate(e, machine, speeds, have) for e in entries}
    for test in measured:  # the newer test wins
        x = found.get(test.entry_id)
        if x is None or x.runs_on is None:
            continue
        if test.build != "cpu" or x.runs_on == "processor":  # a GPU build: Vulkan or Metal
            found[x.entry.id] = replace(x, tokens_per_second=test.tokens_per_second, measured=True)
    return list(found.values())


def step_size(entry: Entry, machine: Machine) -> int:
    """Tokens the GPU build reads in one step for ``entry`` on this machine (launcher -b/-ub)."""
    return _estimate(entry, machine, _speeds(machine), frozenset({entry.id})).step


def _better(x: Estimate) -> tuple[int, float]:
    dense, expert_read = _active(x.entry)
    return TIER_RANK.get(x.entry.tier, 0), dense + expert_read


def pick(
    machine: Machine, estimates: Iterable[Estimate], installable: Callable[[Entry], bool]
) -> Estimate | None:
    """The one model to suggest, or None below the minimum or when nothing fits."""
    if machine.ram_gb < MIN_RAM_GB or machine.free_disk_gb < MIN_FREE_DISK_GB:
        return None
    runs = [
        x
        for x in estimates
        if x.runs_on is not None and not x.below_minimum and installable(x.entry)
    ]
    good = [x for x in runs if x.fast_enough]
    if good:
        return max(good, key=_better)
    if runs:
        return max(runs, key=lambda x: x.tokens_per_second or 0)
    return None
