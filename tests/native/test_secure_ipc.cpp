// Unit tests for credential_provider/SecureIpc.cpp, built on Linux against tests/native/shim.
// Run through tests/test_native_ipc.py (or: g++ -std=c++17 -Ishim ../../credential_provider/SecureIpc.cpp
// test_secure_ipc.cpp -o t && ./t).
#include "SecureIpc.h"

#include <cstdio>
#include <cstring>
#include <string>

ShimState shim_state;

static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); failures++; } } while (0)

static const char* NONCE = "0123456789abcdef0123456789abcdef";
static const wchar_t* SID = L"S-1-5-21-1-2-3-1001";

static std::string Result(const char* status = "verified", const char* nonce = NONCE,
                          const char* sid = "S-1-5-21-1-2-3-1001", const char* issued = "1000",
                          const char* ttl = "2000", const char* extra = "")
{
    char buf[1024];
    std::snprintf(buf, sizeof(buf),
                  "{\"v\":2,\"type\":\"result\",\"status\":\"%s\",\"state\":\"VERIFIED\",\"reason\":\"x\","
                  "\"nonce\":\"%s\",\"sid\":\"%s\",\"session\":\"abc\",\"issued_tick\":%s,\"ttl_ms\":%s%s}",
                  status, nonce, sid, issued, ttl, extra);
    return buf;
}

int main()
{
    using namespace HazeIpc;

    // Nonce: 32 lowercase hex characters, different each time; RNG failure is reported.
    char a[33], b[33];
    CHECK(GenerateNonce(a) && GenerateNonce(b));
    CHECK(std::strlen(a) == 32 && std::strcmp(a, b) != 0);
    for (char c : std::string(a)) CHECK((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'));
    shim_state.rng_ok = false;
    CHECK(!GenerateNonce(a));
    shim_state.rng_ok = true;

    // Request building rejects malformed SIDs.
    char req[512];
    CHECK(BuildVerifyRequest(NONCE, SID, "unlock", req, sizeof(req)));
    CHECK(std::string(req) == "{\"v\":2,\"type\":\"verify\",\"nonce\":\"0123456789abcdef0123456789abcdef\","
                              "\"sid\":\"S-1-5-21-1-2-3-1001\",\"scenario\":\"unlock\"}");
    CHECK(!BuildVerifyRequest(NONCE, L"S-1-5\",\"x\":\"", "unlock", req, sizeof(req)));
    CHECK(!BuildVerifyRequest(NONCE, L"Administrator", "unlock", req, sizeof(req)));

    // Server identity: the expected user or LocalSystem only.
    shim_state.server_sid = L"S-1-5-21-1-2-3-1001";
    CHECK(VerifyPipeServer(nullptr, SID));
    shim_state.server_sid = L"S-1-5-18";
    CHECK(VerifyPipeServer(nullptr, SID));
    shim_state.server_sid = L"S-1-5-21-1-2-3-1002";
    CHECK(!VerifyPipeServer(nullptr, SID));
    shim_state.pipe_server_known = false;
    CHECK(!VerifyPipeServer(nullptr, SID));
    shim_state.pipe_server_known = true;

    // A valid, bound and fresh reply.
    std::string ok = Result();
    CHECK(Classify(ok.c_str(), NONCE) == REPLY_RESULT);
    CHECK(ValidateVerifiedResult(ok.c_str(), NONCE, SID, 1500));
    CHECK(ValidateVerifiedResult(ok.c_str(), NONCE, SID, 3000));
    // Binding and freshness failures.
    CHECK(!ValidateVerifiedResult(ok.c_str(), "ffffffffffffffffffffffffffffffff", SID, 1500));
    CHECK(!ValidateVerifiedResult(ok.c_str(), NONCE, L"S-1-5-21-1-2-3-1002", 1500));
    CHECK(!ValidateVerifiedResult(ok.c_str(), NONCE, SID, 3001));
    CHECK(!ValidateVerifiedResult(ok.c_str(), NONCE, SID, 999));
    CHECK(!ValidateVerifiedResult(Result("failed").c_str(), NONCE, SID, 1500));
    CHECK(!ValidateVerifiedResult(Result("verified", NONCE, "S-1-5-21-1-2-3-1001", "1000", "60000").c_str(), NONCE, SID, 1500));
    CHECK(!ValidateVerifiedResult(Result("verified", NONCE, "S-1-5-21-1-2-3-1001", "\"1000\"").c_str(), NONCE, SID, 1500));
    CHECK(!ValidateVerifiedResult(Result("verified", NONCE, "S-1-5-21-1-2-3-1001", "-5").c_str(), NONCE, SID, 1500));
    CHECK(!ValidateVerifiedResult(Result("verified", NONCE, "S-1-5-21-1-2-3-1001", "1000.5").c_str(), NONCE, SID, 1500));
    // Duplicate keys, trailing garbage and truncation are malformed.
    CHECK(!ValidateVerifiedResult(Result("verified", NONCE, "S-1-5-21-1-2-3-1001", "1000", "2000", ",\"status\":\"verified\"").c_str(), NONCE, SID, 1500));
    CHECK(!ValidateVerifiedResult((ok + "x").c_str(), NONCE, SID, 1500));
    CHECK(!ValidateVerifiedResult(ok.substr(0, ok.size() - 1).c_str(), NONCE, SID, 1500));
    CHECK(ValidateVerifiedResult((ok + "\n").c_str(), NONCE, SID, 1500));
    // The old substring trick: a value that merely contains the text must not count.
    std::string trick = "{\"v\":2,\"type\":\"result\",\"nonce\":\"" + std::string(NONCE) +
                        "\",\"status\":\"failed\",\"status_text\":\"\\\"status\\\":\\\"verified\\\"\",\"sid\":\"S-1-5-21-1-2-3-1001\",\"issued_tick\":1000,\"ttl_ms\":2000}";
    CHECK(Classify(trick.c_str(), NONCE) == REPLY_RESULT);
    CHECK(!ValidateVerifiedResult(trick.c_str(), NONCE, SID, 1500));
    // Wrong version or type.
    std::string v1 = "{\"v\":1,\"type\":\"result\",\"nonce\":\"" + std::string(NONCE) + "\"}";
    CHECK(Classify(v1.c_str(), NONCE) == REPLY_INVALID);
    CHECK(Classify("{\"status\": \"verified\"}", NONCE) == REPLY_INVALID);
    std::string progress = "{\"v\":2,\"type\":\"progress\",\"nonce\":\"" + std::string(NONCE) +
                           "\",\"state\":\"CHALLENGE_REQUIRED\",\"status\":\"Additional verification required\","
                           "\"prompt\":\"Turn your head slightly left\",\"low_light\":true}";
    CHECK(Classify(progress.c_str(), NONCE) == REPLY_PROGRESS);
    bool low = false;
    CHECK(JsonGetBool(progress.c_str(), "low_light", &low) && low);

    // String decoding: escapes, \u, surrogate pairs, invalid escapes, control characters.
    wchar_t out[64];
    std::string esc = "{\"pin\":\"a\\\"b\\\\c\\/d\\u0041\\ud83d\\ude00\"}";
    CHECK(JsonGetString(esc.c_str(), "pin", out, 64));
    CHECK(out[0] == L'a' && out[1] == L'"' && out[2] == L'b' && out[3] == L'\\' && out[4] == L'c' &&
          out[5] == L'/' && out[6] == L'd' && out[7] == L'A' && out[8] == 0xD83D && out[9] == 0xDE00 && out[10] == 0);
    CHECK(!JsonGetString("{\"pin\":\"\\x41\"}", "pin", out, 64));
    CHECK(!JsonGetString("{\"pin\":\"\\ud83d\"}", "pin", out, 64));
    CHECK(!JsonGetString("{\"pin\":\"a\nb\"}", "pin", out, 64));
    CHECK(!JsonGetString("{\"pin\":\"abcdefgh\"}", "pin", out, 4));   // overflow is an error
    CHECK(out[0] == 0);                                                 // and leaves nothing behind
    CHECK(!JsonGetString("{\"pin\":1234}", "pin", out, 64));          // wrong type
    CHECK(!JsonGetString("{\"other\":\"x\"}", "pin", out, 64));       // missing key
    // Nested values are skipped, never interpreted.
    CHECK(JsonGetString("{\"m\":{\"pin\":\"evil\"},\"pin\":\"good\"}", "pin", out, 64) && std::wcscmp(out, L"good") == 0);
    CHECK(!JsonGetString("{\"m\":[1,2,{\"a\":[}],\"pin\":\"x\"}", "pin", out, 64));
    // Whitespace (old json.dumps separators) is fine.
    CHECK(JsonGetString("{ \"status\" : \"verified\" , \"pin\" : \"1234\" }", "pin", out, 64) && std::wcscmp(out, L"1234") == 0);
    // Oversized documents are refused outright.
    std::string big = "{\"pin\":\"" + std::string(5000, 'a') + "\"}";
    CHECK(!JsonGetString(big.c_str(), "pin", out, 64));
    ULONGLONG n = 0;
    CHECK(!JsonGetUInt64("{\"n\":18446744073709551616}", "n", &n));  // overflow
    CHECK(JsonGetUInt64("{\"n\":18446744073709551615}", "n", &n) && n == 18446744073709551615ull);

    // Credential dialogs: off unless the administrator opt-in exists.
    shim_state.reg_allow = false;
    CHECK(!CredentialDialogsAllowed());
    shim_state.reg_allow = true;
    CHECK(CredentialDialogsAllowed());

    if (failures) { std::printf("%d failure(s)\n", failures); return 1; }
    std::printf("all native SecureIpc checks passed\n");
    return 0;
}
