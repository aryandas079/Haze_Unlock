#include "SecureIpc.h"

#include <bcrypt.h>
#include <sddl.h>
#include <strsafe.h>
#include <string.h>

#pragma comment(lib, "bcrypt.lib")
#pragma comment(lib, "advapi32.lib")

namespace HazeIpc
{

void SecureZero(void* p, size_t cb)
{
    if (p && cb) SecureZeroMemory(p, cb);
}

bool GenerateNonce(char (&nonce)[33])
{
    BYTE bytes[16] = {0};
    if (!BCRYPT_SUCCESS(BCryptGenRandom(NULL, bytes, sizeof(bytes), BCRYPT_USE_SYSTEM_PREFERRED_RNG)))
        return false;
    static const char hex[] = "0123456789abcdef";
    for (int i = 0; i < 16; i++)
    {
        nonce[2 * i] = hex[bytes[i] >> 4];
        nonce[2 * i + 1] = hex[bytes[i] & 0xF];
    }
    nonce[32] = '\0';
    SecureZero(bytes, sizeof(bytes));
    return true;
}

static bool SidIsValidText(LPCWSTR sid)
{
    if (!sid || sid[0] != L'S' || sid[1] != L'-') return false;
    size_t n = wcslen(sid);
    if (n < 5 || n > 184) return false;
    for (size_t i = 2; i < n; i++)
    {
        if (!((sid[i] >= L'0' && sid[i] <= L'9') || sid[i] == L'-')) return false;
    }
    return true;
}

bool BuildVerifyRequest(const char* nonce, LPCWSTR sid, const char* scenario, char* out, size_t cchOut)
{
    if (!nonce || !sid || !scenario || !out || !SidIsValidText(sid)) return false;
    char sidA[192] = {0};
    if (!WideCharToMultiByte(CP_UTF8, 0, sid, -1, sidA, sizeof(sidA), NULL, NULL)) return false;
    return SUCCEEDED(StringCchPrintfA(out, cchOut,
        "{\"v\":2,\"type\":\"verify\",\"nonce\":\"%s\",\"sid\":\"%s\",\"scenario\":\"%s\"}",
        nonce, sidA, scenario));
}

static bool TokenUserSid(HANDLE hToken, WCHAR* out, size_t cchOut)
{
    BYTE buffer[256] = {0};
    DWORD needed = 0;
    if (!GetTokenInformation(hToken, TokenUser, buffer, sizeof(buffer), &needed)) return false;
    LPWSTR text = NULL;
    if (!ConvertSidToStringSidW(reinterpret_cast<TOKEN_USER*>(buffer)->User.Sid, &text)) return false;
    HRESULT hr = StringCchCopyW(out, cchOut, text);
    LocalFree(text);
    return SUCCEEDED(hr);
}

bool VerifyPipeServer(HANDLE hPipe, LPCWSTR expectedSid)
{
    ULONG pid = 0;
    if (!GetNamedPipeServerProcessId(hPipe, &pid) || pid == 0) return false;
    HANDLE hProcess = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
    if (!hProcess) return false;
    HANDLE hToken = NULL;
    bool ok = false;
    if (OpenProcessToken(hProcess, TOKEN_QUERY, &hToken))
    {
        WCHAR sid[192] = {0};
        if (TokenUserSid(hToken, sid, ARRAYSIZE(sid)))
        {
            ok = (expectedSid && _wcsicmp(sid, expectedSid) == 0) || _wcsicmp(sid, L"S-1-5-18") == 0;
        }
        CloseHandle(hToken);
    }
    CloseHandle(hProcess);
    return ok;
}

// ---------------------------------------------------------------------------------------
// Strict reader for one flat JSON object (nested values are skipped, never interpreted).
// ---------------------------------------------------------------------------------------

namespace
{
    struct Reader
    {
        const char* p;
        const char* end;

        void Ws()
        {
            while (p < end && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')) p++;
        }

        static int Hex(char c)
        {
            if (c >= '0' && c <= '9') return c - '0';
            if (c >= 'a' && c <= 'f') return c - 'a' + 10;
            if (c >= 'A' && c <= 'F') return c - 'A' + 10;
            return -1;
        }

        bool Hex4(unsigned* value)
        {
            if (end - p < 4) return false;
            unsigned v = 0;
            for (int i = 0; i < 4; i++)
            {
                int h = Hex(p[i]);
                if (h < 0) return false;
                v = (v << 4) | (unsigned)h;
            }
            p += 4;
            *value = v;
            return true;
        }

        // Decodes a JSON string into UTF-16 (out may be NULL to skip). Rejects control
        // characters, bad escapes, lone surrogates and overflow.
        bool String(WCHAR* out, size_t cchOut)
        {
            if (p >= end || *p != '"') return false;
            p++;
            size_t n = 0;
            auto put = [&](WCHAR ch) -> bool {
                if (!out) return true;
                if (n + 1 >= cchOut) return false;
                out[n++] = ch;
                return true;
            };
            while (p < end)
            {
                unsigned char c = (unsigned char)*p++;
                if (c == '"')
                {
                    if (out) out[n] = L'\0';
                    return true;
                }
                if (c < 0x20) return false;
                if (c == '\\')
                {
                    if (p >= end) return false;
                    char e = *p++;
                    WCHAR ch = 0;
                    switch (e)
                    {
                    case '"': ch = L'"'; break;
                    case '\\': ch = L'\\'; break;
                    case '/': ch = L'/'; break;
                    case 'b': ch = L'\b'; break;
                    case 'f': ch = L'\f'; break;
                    case 'n': ch = L'\n'; break;
                    case 'r': ch = L'\r'; break;
                    case 't': ch = L'\t'; break;
                    case 'u':
                    {
                        unsigned u = 0;
                        if (!Hex4(&u)) return false;
                        if (u >= 0xD800 && u <= 0xDBFF)
                        {
                            unsigned low = 0;
                            if (end - p < 6 || p[0] != '\\' || p[1] != 'u') return false;
                            p += 2;
                            if (!Hex4(&low) || low < 0xDC00 || low > 0xDFFF) return false;
                            if (!put((WCHAR)u)) return false;
                            ch = (WCHAR)low;
                        }
                        else if (u >= 0xDC00 && u <= 0xDFFF)
                        {
                            return false;
                        }
                        else
                        {
                            ch = (WCHAR)u;
                        }
                        break;
                    }
                    default:
                        return false;
                    }
                    if (!put(ch)) return false;
                    continue;
                }
                if (c < 0x80)
                {
                    if (!put((WCHAR)c)) return false;
                    continue;
                }
                // UTF-8 multi-byte sequence (the service sends ASCII, but accept valid UTF-8).
                int extra = (c & 0xE0) == 0xC0 ? 1 : (c & 0xF0) == 0xE0 ? 2 : (c & 0xF8) == 0xF0 ? 3 : -1;
                if (extra < 0 || end - p < extra) return false;
                unsigned cp = c & (0x3F >> extra);
                for (int i = 0; i < extra; i++)
                {
                    unsigned char cc = (unsigned char)*p++;
                    if ((cc & 0xC0) != 0x80) return false;
                    cp = (cp << 6) | (cc & 0x3F);
                }
                if (cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF)) return false;
                if (cp >= 0x10000)
                {
                    cp -= 0x10000;
                    if (!put((WCHAR)(0xD800 + (cp >> 10))) || !put((WCHAR)(0xDC00 + (cp & 0x3FF)))) return false;
                }
                else if (!put((WCHAR)cp))
                {
                    return false;
                }
            }
            return false;
        }

        bool Literal(const char* word)
        {
            size_t n = strlen(word);
            if ((size_t)(end - p) < n || strncmp(p, word, n) != 0) return false;
            p += n;
            return true;
        }

        bool Number(ULONGLONG* value, bool* isUnsignedInteger)
        {
            const char* start = p;
            bool negative = false;
            if (p < end && *p == '-') { negative = true; p++; }
            if (p >= end || *p < '0' || *p > '9') return false;
            ULONGLONG v = 0;
            bool overflow = false;
            if (*p == '0') p++;
            else
            {
                while (p < end && *p >= '0' && *p <= '9')
                {
                    ULONGLONG d = (ULONGLONG)(*p - '0');
                    if (v > (0xFFFFFFFFFFFFFFFFull - d) / 10) overflow = true;
                    v = v * 10 + d;
                    p++;
                }
            }
            bool integer = true;
            if (p < end && *p == '.')
            {
                integer = false;
                p++;
                if (p >= end || *p < '0' || *p > '9') return false;
                while (p < end && *p >= '0' && *p <= '9') p++;
            }
            if (p < end && (*p == 'e' || *p == 'E'))
            {
                integer = false;
                p++;
                if (p < end && (*p == '+' || *p == '-')) p++;
                if (p >= end || *p < '0' || *p > '9') return false;
                while (p < end && *p >= '0' && *p <= '9') p++;
            }
            *isUnsignedInteger = integer && !negative && !overflow && p > start;
            *value = v;
            return true;
        }

        bool SkipValue(int depth)
        {
            Ws();
            if (p >= end || depth > 8) return false;
            if (*p == '"') return String(NULL, 0);
            if (*p == '{' || *p == '[')
            {
                char close = *p == '{' ? '}' : ']';
                bool object = *p == '{';
                p++;
                Ws();
                if (p < end && *p == close) { p++; return true; }
                while (p < end)
                {
                    if (object)
                    {
                        Ws();
                        if (!String(NULL, 0)) return false;
                        Ws();
                        if (p >= end || *p != ':') return false;
                        p++;
                    }
                    if (!SkipValue(depth + 1)) return false;
                    Ws();
                    if (p < end && *p == ',') { p++; continue; }
                    if (p < end && *p == close) { p++; return true; }
                    return false;
                }
                return false;
            }
            if (*p == 't') return Literal("true");
            if (*p == 'f') return Literal("false");
            if (*p == 'n') return Literal("null");
            ULONGLONG v; bool u;
            return Number(&v, &u);
        }
    };

    enum ValueType { V_NONE, V_STRING, V_UINT, V_BOOL };

    // Walks the whole object; succeeds only if it is well formed, the key occurs exactly
    // once and its value has the wanted type.
    bool Find(const char* json, const char* key, ValueType want, WCHAR* outStr, size_t cchOut,
              ULONGLONG* outNum, bool* outBool)
    {
        if (!json || !key) return false;
        size_t len = strnlen(json, kMaxMessage + 1);
        if (len == 0 || len > kMaxMessage) return false;
        Reader r{json, json + len};
        r.Ws();
        if (r.p >= r.end || *r.p != '{') return false;
        r.p++;
        r.Ws();
        int found = 0;
        if (r.p < r.end && *r.p == '}') { r.p++; }
        else
        {
            while (true)
            {
                r.Ws();
                WCHAR name[64] = {0};
                if (!r.String(name, ARRAYSIZE(name))) return false;
                r.Ws();
                if (r.p >= r.end || *r.p != ':') return false;
                r.p++;
                r.Ws();
                char nameA[64] = {0};
                bool match = WideCharToMultiByte(CP_UTF8, 0, name, -1, nameA, sizeof(nameA), NULL, NULL) &&
                             strcmp(nameA, key) == 0;
                if (match)
                {
                    if (++found > 1) return false;
                    if (want == V_STRING)
                    {
                        if (!r.String(outStr, cchOut)) return false;
                    }
                    else if (want == V_UINT)
                    {
                        bool u = false;
                        if (!r.Number(outNum, &u) || !u) return false;
                    }
                    else if (want == V_BOOL)
                    {
                        if (r.Literal("true")) *outBool = true;
                        else if (r.Literal("false")) *outBool = false;
                        else return false;
                    }
                }
                else if (!r.SkipValue(0))
                {
                    return false;
                }
                r.Ws();
                if (r.p < r.end && *r.p == ',') { r.p++; continue; }
                if (r.p < r.end && *r.p == '}') { r.p++; break; }
                return false;
            }
        }
        r.Ws();
        if (r.p < r.end && (*r.p == '\n' || *r.p == '\0')) r.Ws();
        return found == 1 && r.p == r.end;
    }
}

bool JsonGetString(const char* json, const char* key, WCHAR* out, size_t cchOut)
{
    if (!out || cchOut == 0) return false;
    out[0] = L'\0';
    if (Find(json, key, V_STRING, out, cchOut, NULL, NULL)) return true;
    SecureZero(out, cchOut * sizeof(WCHAR));
    return false;
}

bool JsonGetAscii(const char* json, const char* key, char* out, size_t cchOut)
{
    if (!out || cchOut == 0) return false;
    WCHAR wide[256] = {0};
    out[0] = '\0';
    if (!JsonGetString(json, key, wide, ARRAYSIZE(wide))) return false;
    size_t n = wcslen(wide);
    if (n + 1 > cchOut) return false;
    for (size_t i = 0; i < n; i++)
    {
        if (wide[i] < 0x20 || wide[i] > 0x7E) { out[0] = '\0'; return false; }
        out[i] = (char)wide[i];
    }
    out[n] = '\0';
    return true;
}

bool JsonGetUInt64(const char* json, const char* key, ULONGLONG* out)
{
    return out && Find(json, key, V_UINT, NULL, 0, out, NULL);
}

bool JsonGetBool(const char* json, const char* key, bool* out)
{
    return out && Find(json, key, V_BOOL, NULL, 0, NULL, out);
}

ReplyKind Classify(const char* json, const char* nonce)
{
    ULONGLONG version = 0;
    char type[16] = {0};
    char got[72] = {0};
    if (!JsonGetUInt64(json, "v", &version) || version != 2) return REPLY_INVALID;
    if (!JsonGetAscii(json, "type", type, sizeof(type))) return REPLY_INVALID;
    if (!JsonGetAscii(json, "nonce", got, sizeof(got)) || strcmp(got, nonce) != 0) return REPLY_INVALID;
    if (strcmp(type, "progress") == 0) return REPLY_PROGRESS;
    if (strcmp(type, "result") == 0) return REPLY_RESULT;
    return REPLY_INVALID;
}

bool ValidateVerifiedResult(const char* json, const char* nonce, LPCWSTR sid, ULONGLONG nowTick)
{
    if (Classify(json, nonce) != REPLY_RESULT || !sid) return false;
    char status[16] = {0};
    if (!JsonGetAscii(json, "status", status, sizeof(status)) || strcmp(status, "verified") != 0) return false;
    WCHAR gotSid[192] = {0};
    if (!JsonGetString(json, "sid", gotSid, ARRAYSIZE(gotSid)) || _wcsicmp(gotSid, sid) != 0) return false;
    ULONGLONG issued = 0, ttl = 0;
    if (!JsonGetUInt64(json, "issued_tick", &issued) || !JsonGetUInt64(json, "ttl_ms", &ttl)) return false;
    if (ttl == 0 || ttl > kMaxTtlMs) return false;
    if (nowTick < issued) return false;
    return nowTick - issued <= ttl;
}

bool CredentialDialogsAllowed()
{
    DWORD value = 0, size = sizeof(value), type = 0;
    LSTATUS status = RegGetValueW(HKEY_LOCAL_MACHINE, L"SOFTWARE\\HazeUnlock", L"AllowCredentialDialogs",
                                  RRF_RT_REG_DWORD, &type, &value, &size);
    return status == ERROR_SUCCESS && value == 1;
}

} // namespace HazeIpc
