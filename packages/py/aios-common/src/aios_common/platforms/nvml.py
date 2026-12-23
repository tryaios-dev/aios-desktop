"""NVIDIA's management library (NVML), which ships with the NVIDIA driver: the memory bandwidth of
the fastest NVIDIA card. Shared by the platforms that have one; each loads the library its own way
(Windows: nvml.dll by full path in System32).
"""

import ctypes

NVML_CLOCK_MEM = 2


def max_memory_bandwidth_gbs(nvml: ctypes.CDLL) -> float | None:
    """The fastest card's memory bandwidth in GB/s, None if NVML cannot say.

    Bus width (bits) / 8 x memory clock (MHz) x 2: GDDR moves data twice per reported clock.
    """
    if nvml.nvmlInit_v2() != 0:
        return None
    best = None
    try:
        count = ctypes.c_uint(0)
        if nvml.nvmlDeviceGetCount_v2(ctypes.byref(count)) != 0:
            return None
        for i in range(count.value):
            handle = ctypes.c_void_p()
            width, clock = ctypes.c_uint(0), ctypes.c_uint(0)
            if (
                nvml.nvmlDeviceGetHandleByIndex_v2(i, ctypes.byref(handle)) == 0
                and nvml.nvmlDeviceGetMemoryBusWidth(handle, ctypes.byref(width)) == 0
                and nvml.nvmlDeviceGetMaxClockInfo(handle, NVML_CLOCK_MEM, ctypes.byref(clock)) == 0
            ):
                gbs = width.value / 8 * clock.value * 2 / 1000
                best = max(best or 0.0, gbs) or None
    finally:
        nvml.nvmlShutdown()
    return best
