// Minimal Win32 stand-ins so credential_provider/SecureIpc.cpp can be unit-tested on Linux.
// Only what SecureIpc.cpp uses; behaviour is controlled by the test through shim_state.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <cwchar>
#include <cwctype>
#include <cstdarg>
#include <cstdio>
#include <string>

typedef unsigned char BYTE;
typedef uint32_t DWORD;
typedef uint32_t ULONG;
typedef unsigned long long ULONGLONG;
typedef int BOOL;
typedef int32_t HRESULT;
typedef int32_t LSTATUS;
typedef int32_t NTSTATUS;
typedef void* HANDLE;
typedef void* HKEY;
typedef void* PSID;
typedef wchar_t WCHAR;
typedef const wchar_t* LPCWSTR;
typedef wchar_t* LPWSTR;
typedef void* LPVOID;

#define TRUE 1
#define FALSE 0
#define S_OK 0L
#define E_FAIL ((HRESULT)0x80004005u)
#define STRSAFE_E_INSUFFICIENT_BUFFER ((HRESULT)0x8007007Au)
#define SUCCEEDED(hr) (((HRESULT)(hr)) >= 0)
#define ERROR_SUCCESS 0L
#define ERROR_FILE_NOT_FOUND 2L
#define CP_UTF8 65001
#define ARRAYSIZE(a) (sizeof(a) / sizeof((a)[0]))
#define PROCESS_QUERY_LIMITED_INFORMATION 0x1000
#define TOKEN_QUERY 0x0008
#define RRF_RT_REG_DWORD 0x00000010
#define HKEY_LOCAL_MACHINE ((HKEY)(uintptr_t)0x80000002)

enum TOKEN_INFORMATION_CLASS { TokenUser = 1 };
struct SID_AND_ATTRIBUTES { PSID Sid; DWORD Attributes; };
struct TOKEN_USER { SID_AND_ATTRIBUTES User; };

struct ShimState
{
    bool pipe_server_known = true;
    std::wstring server_sid = L"S-1-5-21-1-2-3-1001";
    bool reg_allow = false;
    bool rng_ok = true;
};
extern ShimState shim_state;

inline void SecureZeroMemory(void* p, size_t n) { volatile unsigned char* c = (volatile unsigned char*)p; while (n--) *c++ = 0; }

inline int WideCharToMultiByte(unsigned, DWORD, LPCWSTR src, int, char* dst, int cb, const char*, BOOL*)
{
    std::string out;
    for (const wchar_t* p = src; *p; ++p)
    {
        unsigned c = (unsigned)*p;
        if (c < 0x80) out += (char)c;
        else if (c < 0x800) { out += (char)(0xC0 | (c >> 6)); out += (char)(0x80 | (c & 0x3F)); }
        else { out += (char)(0xE0 | (c >> 12)); out += (char)(0x80 | ((c >> 6) & 0x3F)); out += (char)(0x80 | (c & 0x3F)); }
    }
    if ((int)out.size() + 1 > cb) return 0;
    memcpy(dst, out.c_str(), out.size() + 1);
    return (int)out.size() + 1;
}

inline HRESULT StringCchPrintfA(char* dst, size_t cch, const char* fmt, ...)
{
    va_list va; va_start(va, fmt);
    int n = vsnprintf(dst, cch, fmt, va);
    va_end(va);
    return (n < 0 || (size_t)n >= cch) ? STRSAFE_E_INSUFFICIENT_BUFFER : S_OK;
}

inline HRESULT StringCchCopyW(wchar_t* dst, size_t cch, const wchar_t* src)
{
    size_t n = wcslen(src);
    if (n + 1 > cch) { if (cch) dst[0] = 0; return STRSAFE_E_INSUFFICIENT_BUFFER; }
    wmemcpy(dst, src, n + 1);
    return S_OK;
}

inline int _wcsicmp(const wchar_t* a, const wchar_t* b)
{
    for (;; ++a, ++b)
    {
        wint_t x = towlower(*a), y = towlower(*b);
        if (x != y) return x < y ? -1 : 1;
        if (!x) return 0;
    }
}

inline BOOL GetNamedPipeServerProcessId(HANDLE, ULONG* pid) { if (!shim_state.pipe_server_known) return FALSE; *pid = 4242; return TRUE; }
inline HANDLE OpenProcess(DWORD, BOOL, DWORD) { return (HANDLE)1; }
inline BOOL OpenProcessToken(HANDLE, DWORD, HANDLE* token) { *token = (HANDLE)2; return TRUE; }
inline BOOL CloseHandle(HANDLE) { return TRUE; }
inline BOOL GetTokenInformation(HANDLE, TOKEN_INFORMATION_CLASS, void* buf, DWORD cb, DWORD* needed)
{
    if (cb < sizeof(TOKEN_USER)) return FALSE;
    ((TOKEN_USER*)buf)->User.Sid = (PSID)shim_state.server_sid.c_str();
    *needed = sizeof(TOKEN_USER);
    return TRUE;
}
inline BOOL ConvertSidToStringSidW(PSID sid, LPWSTR* out) { *out = wcsdup((const wchar_t*)sid); return TRUE; }
inline void* LocalFree(void* p) { free(p); return nullptr; }
inline LSTATUS RegGetValueW(HKEY, LPCWSTR, LPCWSTR, DWORD, DWORD*, void* data, DWORD*)
{
    if (!shim_state.reg_allow) return ERROR_FILE_NOT_FOUND;
    *(DWORD*)data = 1;
    return ERROR_SUCCESS;
}
