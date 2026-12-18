"""apps/models/fit.py: where a model fits, how fast it writes, and which one is suggested."""

import dataclasses
import math

import pytest

from aios_backend.apps.models import catalogue, fit, hardware
from aios_backend.apps.models.engine import GpuDevice
from aios_backend.apps.models.models import HardwareProfile

GIB = 1024**3
MIB = 1024**2
GB = 10**9
SMALL = "minicpm5-2b-q4_k_m-openbmb-gguf"
MEDIUM = "ornith-1.5-9b-q4_k_m-ornith-gguf"
SAGE = "sage-a1.5-q4_k_m-mradermacher-gguf"
QWEN27 = "qwen3.8-27b-ud-q4_k_m-unsloth-gguf"


def machine(**kw: object) -> fit.Machine:
    base: dict[str, object] = {
        "ram_gb": 16,
        "usable_ram_bytes": 15 * GIB,
        "free_disk_gb": 500,
        "cores": 8,
        "memory_gbs": 50.0,
        "card_free_bytes": 0,
        "card_gbs": 400.0,
    }
    return fit.Machine(**{**base, **kw})  # type: ignore[arg-type]


def entry(entry_id: str, **kw: object) -> catalogue.Entry:
    found = catalogue.find(entry_id)
    assert found is not None
    return dataclasses.replace(found, **kw)  # type: ignore[arg-type]


def one(m: fit.Machine, e: catalogue.Entry, *measured: fit.Measured) -> fit.Estimate:
    return next(x for x in fit.estimate(m, [e], measured) if x.entry.id == e.id)


def profile(**kw: object) -> HardwareProfile:
    base: dict[str, object] = {
        "cpu": "x", "cores": 8, "ram_gb": 32, "gpu_name": None, "vram_gb": None,
        "gpu_driver_ok": False, "free_disk_gb": 500, "os": "x", "usable_ram_bytes": 31 * GIB,
    }  # fmt: skip
    return HardwareProfile(**{**base, **kw})


# ------------------------------------------------------------------ budget and fit
def test_a_model_that_fits_the_card_runs_on_it_and_needs_no_system_memory() -> None:
    e = entry(MEDIUM)
    x = one(machine(card_free_bytes=8 * GIB, usable_ram_bytes=2 * GIB), e)
    assert x.runs_on == "card" and x.memory_bytes == 0


def test_the_card_keeps_the_1_gib_llama_server_keeps_free() -> None:
    e = entry(MEDIUM, context_bytes_per_token=0)
    need = e.size_bytes + fit.ENGINE_BUFFERS_BYTES
    assert one(machine(card_free_bytes=need + GIB), e).runs_on == "card"
    assert one(machine(card_free_bytes=need + GIB - 1), e).runs_on == "split"


def test_system_memory_is_what_windows_can_use_not_what_is_installed() -> None:
    e = entry(MEDIUM, context_bytes_per_token=0)
    need = e.size_bytes + fit.ENGINE_BUFFERS_BYTES + fit.SYSTEM_RESERVE_BYTES
    assert one(machine(ram_gb=64, usable_ram_bytes=need), e).runs_on == "processor"
    assert one(machine(ram_gb=64, usable_ram_bytes=need - 1), e).problem == "memory"


def test_built_in_graphics_count_as_system_memory() -> None:
    row = profile(card_free_bytes=8 * GIB, card_total_bytes=8 * GIB, card_integrated=True)
    assert hardware.machine(row).card_free_bytes == 0
    assert hardware.machine(row).card_bytes == 0


def test_a_device_not_known_to_be_a_separate_card_counts_as_built_in() -> None:
    """The 2015 laptop: the engine did not say which device was built in, so the Intel graphics
    (7 GB of the computer's own memory) were taken for the card, and Ornith was suggested."""
    row = profile(card_free_bytes=7 * GIB, card_total_bytes=8 * GIB, card_integrated=None)
    assert hardware.machine(row).card_free_bytes == 0
    unknown = GpuDevice(8889 * MIB, 7055 * MIB, integrated=None)
    assert hardware.card([unknown]) == (7055 * MIB, 8889 * MIB, True)


def test_the_card_is_the_separate_one_with_most_free_memory() -> None:
    built_in = GpuDevice(16 * GIB, 15 * GIB, integrated=True)
    small, big = GpuDevice(4 * GIB, 3 * GIB, False), GpuDevice(8 * GIB, 7 * GIB, False)
    assert hardware.card([built_in, small, big]) == (7 * GIB, 8 * GIB, False)
    assert hardware.card([built_in]) == (15 * GIB, 16 * GIB, True)
    assert hardware.card([]) == (0, 0, True)
    row = profile(card_free_bytes=7 * GIB, card_total_bytes=8 * GIB, card_integrated=False)
    assert hardware.machine(row).card_bytes == 8 * GIB


def test_a_mixture_of_experts_model_moves_its_experts_to_system_memory_first() -> None:
    e = entry(SAGE)
    x = one(machine(card_free_bytes=8 * GIB, usable_ram_bytes=31 * GIB), e)
    dense = e.size_bytes - e.expert_bytes
    assert x.runs_on == "split"
    assert x.card_bytes > dense  # the rest of the model and some experts on the card
    assert x.memory_bytes < e.expert_bytes * e.expert_share_per_token


def test_a_model_without_room_on_the_drive_does_not_fit() -> None:
    e = entry(SMALL)
    disk_gb = (e.size_bytes + fit.WORKING_SPACE_BYTES) // GIB
    assert one(machine(free_disk_gb=disk_gb), e).problem == "disk"


def test_on_the_processor_the_bigger_f16_cache_is_counted() -> None:
    """The catalogue gives the context size at q8_0; the CPU build keeps an f16 cache, which
    reads long conversations about 2.7 times faster and takes 1.88 times the memory."""
    e = entry(SMALL)
    per_token = e.context_bytes_per_token
    assert per_token
    base = e.size_bytes + fit.ENGINE_BUFFERS_BYTES + fit.SYSTEM_RESERVE_BYTES
    f16 = base + per_token * fit.PROCESSOR_CACHE_FACTOR * fit.CONTEXT_TOKENS
    assert one(machine(usable_ram_bytes=math.ceil(f16)), e).runs_on == "processor"
    assert one(machine(usable_ram_bytes=math.floor(f16) - 1), e).problem == "memory"
    q8 = base + per_token * fit.CONTEXT_TOKENS  # enough for q8_0, not for f16
    assert one(machine(usable_ram_bytes=q8), e).problem == "memory"


# ------------------------------------------------------------------ step size
def _room_for(e: catalogue.Entry, step_bytes: int = 0) -> int:
    """Free card memory that just holds the whole model with the given extra buffers."""
    assert e.context_bytes_per_token
    return (
        e.size_bytes
        + e.context_bytes_per_token * fit.CONTEXT_TOKENS
        + fit.ENGINE_BUFFERS_BYTES
        + fit.CARD_MARGIN_BYTES
        + step_bytes
    )


def test_a_model_with_room_on_the_card_reads_in_the_biggest_step() -> None:
    e = entry(MEDIUM)
    x = one(machine(card_free_bytes=12 * GIB, usable_ram_bytes=30 * GIB), e)
    assert x.runs_on == "card" and x.step == 4096


def test_a_bigger_step_is_used_only_while_the_model_stays_on_the_card() -> None:
    e = entry(MEDIUM)
    steps = dict(e.card_step_bytes)
    at = lambda free: one(machine(card_free_bytes=free, usable_ram_bytes=30 * GIB), e)  # noqa: E731
    assert at(_room_for(e, steps[4096])).step == 4096
    assert at(_room_for(e, steps[4096]) - 1).step == 2048
    assert at(_room_for(e, steps[2048]) - 1).step == 512
    assert at(_room_for(e) - 1).runs_on == "split"


def test_a_dense_model_split_over_the_card_keeps_the_default_step() -> None:
    """Measured on an 8 GB card with 6.1 GiB free: Standard wrote 31.6 tokens a second at 512,
    23.9 at 2048 and 20.4 at 4096, as the bigger buffers pushed layers off the card."""
    e = entry(MEDIUM)
    x = one(machine(card_free_bytes=int(6.1 * GIB), usable_ram_bytes=30 * GIB), e)
    assert x.runs_on == "split" and x.step == 512


def test_a_mixture_of_experts_model_on_a_small_card_reads_in_the_biggest_step() -> None:
    """Sage on the same card: reading 235 -> 823 tokens a second at 4096, writing unchanged.
    The bigger buffers only move a few experts, a small share of what each word reads."""
    e = entry(SAGE)
    m = machine(ram_gb=32, card_free_bytes=int(6.1 * GIB), usable_ram_bytes=30 * GIB)
    x = one(m, e)
    default = one(m, dataclasses.replace(e, card_step_bytes=()))
    assert x.runs_on == default.runs_on == "split" and x.step == 4096 and default.step == 512
    assert x.tokens_per_second and default.tokens_per_second
    assert x.tokens_per_second >= default.tokens_per_second * (1 - fit.STEP_WRITING_LOSS)
    assert fit.step_size(e, m) == 4096


@pytest.mark.parametrize(
    ("entry_id", "card"), [(QWEN27, 40 * GIB), (SMALL, 0)], ids=["not-measured", "processor"]
)
def test_the_default_step_without_measured_buffers_or_without_a_card(
    entry_id: str, card: int
) -> None:
    e = entry(entry_id)
    m = machine(ram_gb=64, card_free_bytes=card, usable_ram_bytes=60 * GIB)
    assert one(m, e).step == 512 and fit.step_size(e, m) == 512


# ------------------------------------------------------------------ speed
def test_writing_speed_is_bandwidth_over_bytes_read_per_word() -> None:
    e = entry(SMALL)
    x = one(machine(memory_gbs=100.0), e)
    assert x.tokens_per_second == pytest.approx(100 * GB * fit.PROCESSOR_EFFICIENCY / e.size_bytes)


def test_a_mixture_of_experts_model_reads_only_its_active_part() -> None:
    e = entry(SAGE)
    dense = e.size_bytes - e.expert_bytes
    x = one(machine(usable_ram_bytes=31 * GIB), e)
    assert x.memory_bytes == pytest.approx(dense + e.expert_bytes * e.expert_share_per_token)


def test_a_split_model_adds_the_time_on_the_card_and_in_system_memory() -> None:
    e = entry(MEDIUM)
    x = one(machine(card_free_bytes=4 * GIB), e)
    card = 400 * GB * fit.CARD_EFFICIENCY
    memory = 50 * GB * fit.PROCESSOR_EFFICIENCY
    assert x.runs_on == "split"
    assert 1 / x.tokens_per_second == pytest.approx(x.card_bytes / card + x.memory_bytes / memory)  # type: ignore[operator]


def test_an_unknown_memory_speed_is_an_older_computers() -> None:
    """Linux cannot read the memory speed without administrator rights: guess low, not 51 GB/s."""
    e = entry(SMALL)
    x = one(machine(memory_gbs=None), e)
    assert x.tokens_per_second == pytest.approx(25.6 * GB * fit.PROCESSOR_EFFICIENCY / e.size_bytes)


def test_few_processor_cores_hold_the_speed_back() -> None:
    e = entry(SMALL)
    two, eight = one(machine(cores=2), e), one(machine(cores=8), e)
    assert two.tokens_per_second == pytest.approx(2 * fit.WRITE_BYTES_PER_CORE / e.size_bytes)
    assert eight.tokens_per_second == pytest.approx(
        50 * GB * fit.PROCESSOR_EFFICIENCY / e.size_bytes
    )


@pytest.mark.parametrize(
    ("card_gib", "gbs"), [(2, 15.0), (4, 60.0), (6, 150.0), (8, 150.0), (12, 250.0), (24, 250.0)]
)
def test_an_unknown_cards_speed_is_the_slow_end_of_cards_its_size(
    card_gib: int, gbs: float
) -> None:
    """Arbaz: 200 GB/s for any card was far too high (a 2 GB Radeon R7 M340 does about 15)."""
    e = entry(SMALL)
    m = machine(
        card_free_bytes=card_gib * GIB - 200 * MIB, card_total_bytes=card_gib * GIB, card_gbs=None
    )
    x = one(m, e)
    if x.runs_on == "card":
        assert x.tokens_per_second == pytest.approx(gbs * GB * fit.CARD_EFFICIENCY / x.card_bytes)
    assert fit.unknown_card_gbs(card_gib * GIB) == gbs


def test_a_card_whose_speed_is_known_keeps_it() -> None:
    e = entry(SMALL)
    x = one(machine(card_free_bytes=8 * GIB, card_total_bytes=8 * GIB, card_gbs=448.0), e)
    assert x.tokens_per_second == pytest.approx(448 * GB * fit.CARD_EFFICIENCY / x.card_bytes)


def test_a_speed_test_on_the_processor_predicts_the_other_processor_models() -> None:
    m = machine(usable_ram_bytes=31 * GIB)
    small, medium = entry(SMALL), entry(MEDIUM)
    found = fit.estimate(m, [small, medium], [fit.Measured(SMALL, 27.0, "cpu")])
    tested, other = found
    assert tested.measured and tested.tokens_per_second == 27.0
    assert not other.measured
    assert other.tokens_per_second == pytest.approx(27.0 * small.size_bytes / medium.size_bytes)


def test_a_split_models_speed_test_scales_the_card_and_the_memory() -> None:
    """The 2015 laptop's 2 GB card holds only part of MiniCPM: its test still corrects."""
    m = machine(card_free_bytes=4 * GIB, card_total_bytes=4 * GIB)
    small, medium = entry(SMALL), entry(MEDIUM)  # Light on the card, Standard split
    before = fit.estimate(m, [small, medium])
    assert before[1].runs_on == "split"
    after = fit.estimate(m, [small, medium], [fit.Measured(MEDIUM, 3.0, "vulkan")])
    assert after[1].tokens_per_second == 3.0 and after[1].measured
    factor = 3.0 / before[1].tokens_per_second  # type: ignore[operator]
    assert after[0].tokens_per_second == pytest.approx(before[0].tokens_per_second * factor)  # type: ignore[operator]


def test_a_test_on_the_cpu_build_corrects_the_memory_for_the_gpu_build_too() -> None:
    m = machine(card_free_bytes=4 * GIB, card_total_bytes=4 * GIB)
    small, medium = entry(SMALL), entry(MEDIUM)  # Light on the card, Standard split
    before = fit.estimate(m, [small, medium])
    after = fit.estimate(m, [small, medium], [fit.Measured(SMALL, 5.0, "cpu")])
    assert after[0] == before[0]  # Light ran on the processor, but would run on the card
    assert after[1].tokens_per_second < before[1].tokens_per_second  # type: ignore[operator]  # its memory part is slower


def test_the_latest_test_on_each_build_counts() -> None:
    m = machine(card_free_bytes=4 * GIB, card_total_bytes=4 * GIB, usable_ram_bytes=31 * GIB)
    small, medium = entry(SMALL), entry(MEDIUM)
    tests = [fit.Measured(SMALL, 5.0, "cpu"), fit.Measured(SMALL, 90.0, "vulkan")]
    found = fit.estimate(m, [small, medium], tests)
    assert found[0].tokens_per_second == 90.0 and found[0].measured  # on the card, as tested
    only_gpu = fit.estimate(m, [small, medium], tests[1:])
    assert found[1].tokens_per_second < only_gpu[1].tokens_per_second  # type: ignore[operator]


def test_a_speed_test_that_read_a_prompt_sets_the_first_word_wait() -> None:
    m = machine(usable_ram_bytes=31 * GIB)
    small, medium = entry(SMALL), entry(MEDIUM)
    guessed = fit.estimate(m, [small, medium])
    found = fit.estimate(m, [small, medium], [fit.Measured(SMALL, 27.0, "cpu", 200.0)])
    tested, other = found
    assert tested.first_word_s == pytest.approx(fit.TYPICAL_PROMPT_TOKENS / 200.0)
    assert other.first_word_s == pytest.approx(  # reads more bytes per token, so slower
        fit.TYPICAL_PROMPT_TOKENS / (200.0 * small.size_bytes / medium.size_bytes)
    )
    assert other.first_word_s != guessed[1].first_word_s


def test_the_first_word_counts_physical_cores() -> None:
    row = HardwareProfile(
        cpu="x", cores=4, ram_gb=8, gpu_name=None, vram_gb=None, gpu_driver_ok=False,
        free_disk_gb=50, os="x", usable_ram_bytes=7 * GIB, physical_cores=4,
    )  # fmt: skip
    assert hardware.machine(row).cores == 4  # a VM: one thread per core
    row.physical_cores = None
    assert hardware.machine(row).cores == 2  # not known: two threads a core


def test_ac_04_the_first_word_waits_for_the_prompt_to_be_read() -> None:
    e = entry(MEDIUM)
    few, many = one(machine(cores=4), e), one(machine(cores=16), e)
    assert few.first_word_s > many.first_word_s  # type: ignore[operator]
    assert few.first_word_s > fit.FIRST_WORD_LIMIT_S and not few.fast_enough  # type: ignore[operator]


# ------------------------------------------------------------------ pick
def test_the_best_model_that_is_fast_enough_is_suggested() -> None:
    m = machine(card_free_bytes=23 * GIB, card_total_bytes=24 * GIB, card_gbs=900.0)
    found = fit.pick(m, fit.estimate(m, catalogue.entries()), lambda e: True)
    assert found is not None and found.entry.id == QWEN27


def test_standard_is_not_suggested_on_the_processor_when_it_writes_too_slowly() -> None:
    m = machine(memory_gbs=50.0)  # DDR4-3200, two channels
    found = fit.estimate(m, [entry(SMALL), entry(MEDIUM)])
    assert found[1].tokens_per_second < fit.MIN_TOKENS_PER_SECOND  # type: ignore[operator]
    assert fit.pick(m, found, lambda e: True).entry.id == SMALL  # type: ignore[union-attr]


def test_when_nothing_is_fast_enough_the_fastest_that_fits_is_suggested() -> None:
    m = machine(memory_gbs=5.0, cores=2)
    found = fit.estimate(m, [entry(SMALL), entry(MEDIUM)])
    assert not any(x.fast_enough for x in found)
    assert fit.pick(m, found, lambda e: True).entry.id == SMALL  # type: ignore[union-attr]


def test_a_model_is_not_suggested_below_its_catalogue_minimum() -> None:
    """Ornith asks for 16 GB of memory or an 8 GB card. A fast enough estimate is not enough."""
    m = machine(ram_gb=12, usable_ram_bytes=12 * GIB, memory_gbs=200.0, cores=16)
    small, medium = fit.estimate(m, [entry(SMALL), entry(MEDIUM)])
    assert medium.fast_enough and medium.below_minimum and not small.below_minimum
    assert fit.pick(m, [small, medium], lambda e: True).entry.id == SMALL  # type: ignore[union-attr]
    with_card = machine(ram_gb=12, card_free_bytes=7 * GIB, card_total_bytes=8 * GIB)
    assert not one(with_card, entry(MEDIUM)).below_minimum  # or a large enough card


def test_a_24_gb_card_meets_the_large_models_minimum() -> None:
    m = machine(
        ram_gb=32,
        usable_ram_bytes=31 * GIB,
        card_free_bytes=23 * GIB,
        card_total_bytes=24 * GIB,
        card_gbs=None,
    )
    found = fit.estimate(m, catalogue.entries())
    assert not any(x.below_minimum for x in found)
    assert fit.pick(m, found, lambda e: True).entry.id == QWEN27  # type: ignore[union-attr]


def test_the_2015_laptop_is_suggested_minicpm_at_about_its_real_speed() -> None:
    """i7-6500U (2 cores), 12 GB, Intel HD 520 built in and a 2 GB Radeon R7 M340, Linux (no
    memory speed). Suggested Ornith before; MiniCPM picked by hand wrote 5-6 words a second."""
    free, total, built_in = hardware.card(
        [GpuDevice(8889 * MIB, 7055 * MIB, True), GpuDevice(2048 * MIB, 2045 * MIB, False)]
    )
    assert (free, built_in) == (2045 * MIB, False)
    m = fit.Machine(12, 11 * GIB, 100, 2, None, free, None, total)
    found = fit.estimate(m, catalogue.entries())
    suggested = fit.pick(m, found, catalogue.installable)
    assert suggested is not None and suggested.entry.id == SMALL
    assert 6 <= suggested.tokens_per_second <= 10  # type: ignore[operator]  # 5-6 words a second
    assert all(x.below_minimum for x in found if x.entry.id != SMALL)


def test_nothing_is_suggested_below_the_minimum() -> None:
    m = machine(ram_gb=7, usable_ram_bytes=7 * GIB)
    assert fit.pick(m, fit.estimate(m, catalogue.entries()), lambda e: True) is None


def test_an_installed_model_already_has_its_space_on_the_drive() -> None:
    e = entry(SMALL)
    m = machine(free_disk_gb=1)
    assert one(m, e).problem == "disk"
    assert fit.estimate(m, [e], installed=[SMALL])[0].runs_on == "processor"
