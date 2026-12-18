#pragma once
#include "windows.h"
#include <random>
#define BCRYPT_USE_SYSTEM_PREFERRED_RNG 0x00000002
#define BCRYPT_SUCCESS(s) (((NTSTATUS)(s)) >= 0)
inline NTSTATUS BCryptGenRandom(void*, BYTE* buf, ULONG cb, ULONG)
{
    if (!shim_state.rng_ok) return (NTSTATUS)0xC0000001u;
    std::random_device rd;
    for (ULONG i = 0; i < cb; i++) buf[i] = (BYTE)rd();
    return 0;
}
