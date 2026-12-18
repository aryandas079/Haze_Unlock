#pragma once

// Protocol v2 client helpers for the Haze Unlock face service (see service/secure_ipc.py).
//
// * requests carry a fresh 128-bit nonce from BCryptGenRandom and the SID being unlocked;
// * the pipe server's process token must belong to that user (or LocalSystem) before any
//   reply is trusted, which defeats pipe-name squatting by another account;
// * a final reply is accepted only when its nonce and SID match, its status is
//   "verified" and it is fresh (issued_tick within ttl_ms of GetTickCount64);
// * replies are parsed with a strict flat-object JSON reader (escapes handled, any
//   malformed input rejected) instead of substring searches.

#include <windows.h>

namespace HazeIpc
{
    const DWORD kMaxMessage = 4096;
    const ULONGLONG kMaxTtlMs = 3000;

    // 32 lowercase hex characters from the system RNG. Returns false on RNG failure.
    bool GenerateNonce(char (&nonce)[33]);

    // Builds {"v":2,"type":"verify","nonce":...,"sid":...,"scenario":...}. False if it does not fit.
    bool BuildVerifyRequest(const char* nonce, LPCWSTR sid, const char* scenario, char* out, size_t cchOut);

    // True only when the pipe server process runs as expectedSid or as LocalSystem.
    bool VerifyPipeServer(HANDLE hPipe, LPCWSTR expectedSid);

    // Flat JSON object lookups. Each returns false when the document is malformed, the key is
    // missing or the value has another type. Strings are decoded (escapes, \uXXXX) to UTF-16.
    bool JsonGetString(const char* json, const char* key, WCHAR* out, size_t cchOut);
    bool JsonGetAscii(const char* json, const char* key, char* out, size_t cchOut);
    bool JsonGetUInt64(const char* json, const char* key, ULONGLONG* out);
    bool JsonGetBool(const char* json, const char* key, bool* out);

    enum ReplyKind { REPLY_INVALID = 0, REPLY_PROGRESS, REPLY_RESULT };

    // Classifies one message: must be a v2 object bound to our nonce.
    ReplyKind Classify(const char* json, const char* nonce);

    // Full provider-side check of a final reply; mirrors service/secure_ipc.validate_result.
    bool ValidateVerifiedResult(const char* json, const char* nonce, LPCWSTR sid, ULONGLONG nowTick);

    // Admin-only opt-in (HKLM\SOFTWARE\HazeUnlock, DWORD AllowCredentialDialogs = 1).
    bool CredentialDialogsAllowed();

    void SecureZero(void* p, size_t cb);
}
