#include "FaceOverlay.h"
#include "common.h"
#include <strsafe.h>
#include <cmath>
#include <mmsystem.h>
#include <shlwapi.h>
#include <dwmapi.h>

#pragma comment(lib, "gdiplus.lib")
#pragma comment(lib, "winmm.lib")
#pragma comment(lib, "shlwapi.lib")
#pragma comment(lib, "dwmapi.lib")

extern HINSTANCE g_hInst;

static void LogOverlay(const WCHAR* fmt, ...)
{
    WCHAR buf[1024];
    va_list va;
    va_start(va, fmt);
    StringCchVPrintfW(buf, ARRAYSIZE(buf), fmt, va);
    va_end(va);

    FILE* f = _wfopen(L"C:\\Users\\Public\\HazeUnlock.log", L"a, ccs=UTF-8");
    if (f)
    {
        SYSTEMTIME st;
        GetLocalTime(&st);
        fwprintf(f, L"[%02d:%02d:%02d.%03d] [OVERLAY] %s\n", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds, buf);
        fclose(f);
    }
}

struct SoundThreadParams
{
    WCHAR soundPath[MAX_PATH];
};

static UINT FindSystemSpeakerDevice()
{
    UINT numDevs = waveOutGetNumDevs();
    if (numDevs == 0) return WAVE_MAPPER;

    // Pass 1: Look explicitly for "speaker" in device friendly name
    for (UINT i = 0; i < numDevs; i++)
    {
        WAVEOUTCAPSW caps = {0};
        if (waveOutGetDevCapsW(i, &caps, sizeof(caps)) == MMSYSERR_NOERROR)
        {
            WCHAR nameLower[64] = {0};
            StringCchCopyW(nameLower, ARRAYSIZE(nameLower), caps.szPname);
            _wcslwr_s(nameLower, ARRAYSIZE(nameLower));
            if (wcsstr(nameLower, L"speaker") != NULL)
            {
                LogOverlay(L"FindSystemSpeakerDevice: matched internal speaker device ID %u ('%s')", i, caps.szPname);
                return i;
            }
        }
    }

    // Pass 2: Filter out headphones, headsets, and bluetooth devices
    for (UINT i = 0; i < numDevs; i++)
    {
        WAVEOUTCAPSW caps = {0};
        if (waveOutGetDevCapsW(i, &caps, sizeof(caps)) == MMSYSERR_NOERROR)
        {
            WCHAR nameLower[64] = {0};
            StringCchCopyW(nameLower, ARRAYSIZE(nameLower), caps.szPname);
            _wcslwr_s(nameLower, ARRAYSIZE(nameLower));
            if (wcsstr(nameLower, L"headphone") == NULL &&
                wcsstr(nameLower, L"headset") == NULL &&
                wcsstr(nameLower, L"ear") == NULL &&
                wcsstr(nameLower, L"buds") == NULL &&
                wcsstr(nameLower, L"bluetooth") == NULL)
            {
                LogOverlay(L"FindSystemSpeakerDevice: fallback to non-headphone device ID %u ('%s')", i, caps.szPname);
                return i;
            }
        }
    }

    LogOverlay(L"FindSystemSpeakerDevice: defaulting to device ID 0");
    return 0;
}

static DWORD WINAPI PlaySpeakerSoundThread(LPVOID lpParam)
{
    SoundThreadParams* pParams = reinterpret_cast<SoundThreadParams*>(lpParam);
    if (!pParams) return 0;

    WCHAR targetSound[MAX_PATH] = {0};
    StringCchCopyW(targetSound, ARRAYSIZE(targetSound), pParams->soundPath);
    delete pParams;

    HANDLE hFile = CreateFileW(targetSound, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hFile == INVALID_HANDLE_VALUE)
    {
        LogOverlay(L"PlaySpeakerSoundThread: failed to open sound file %s", targetSound);
        return 0;
    }

    DWORD dwFileSize = GetFileSize(hFile, NULL);
    if (dwFileSize < 44 || dwFileSize > 10 * 1024 * 1024)
    {
        CloseHandle(hFile);
        return 0;
    }

    BYTE* pBuffer = (BYTE*)malloc(dwFileSize);
    if (!pBuffer)
    {
        CloseHandle(hFile);
        return 0;
    }

    DWORD dwRead = 0;
    ReadFile(hFile, pBuffer, dwFileSize, &dwRead, NULL);
    CloseHandle(hFile);

    if (dwRead < 44 || memcmp(pBuffer, "RIFF", 4) != 0 || memcmp(pBuffer + 8, "WAVE", 4) != 0)
    {
        free(pBuffer);
        LogOverlay(L"PlaySpeakerSoundThread: invalid WAV header");
        return 0;
    }

    WAVEFORMATEX* pwfx = NULL;
    BYTE* pAudioData = NULL;
    DWORD dwAudioBytes = 0;

    DWORD offset = 12;
    while (offset + 8 <= dwRead)
    {
        char chunkId[5] = {0};
        memcpy(chunkId, pBuffer + offset, 4);
        DWORD chunkSize = *reinterpret_cast<DWORD*>(pBuffer + offset + 4);
        offset += 8;

        if (offset + chunkSize > dwRead) break;

        if (memcmp(chunkId, "fmt ", 4) == 0 && chunkSize >= sizeof(PCMWAVEFORMAT))
        {
            pwfx = reinterpret_cast<WAVEFORMATEX*>(pBuffer + offset);
        }
        else if (memcmp(chunkId, "data", 4) == 0)
        {
            pAudioData = pBuffer + offset;
            dwAudioBytes = chunkSize;
            break;
        }

        offset += (chunkSize + 1) & ~1;
    }

    if (!pwfx || !pAudioData || dwAudioBytes == 0)
    {
        free(pBuffer);
        LogOverlay(L"PlaySpeakerSoundThread: failed to find fmt/data chunks");
        return 0;
    }

    UINT speakerDevId = FindSystemSpeakerDevice();
    HWAVEOUT hWaveOut = NULL;
    MMRESULT mr = waveOutOpen(&hWaveOut, speakerDevId, pwfx, 0, 0, CALLBACK_NULL);
    if (mr != MMSYSERR_NOERROR)
    {
        LogOverlay(L"PlaySpeakerSoundThread: waveOutOpen failed on device %u (mr=%u), trying default mapper", speakerDevId, mr);
        mr = waveOutOpen(&hWaveOut, WAVE_MAPPER, pwfx, 0, 0, CALLBACK_NULL);
    }

    if (mr == MMSYSERR_NOERROR && hWaveOut)
    {
        WAVEHDR hdr = {0};
        hdr.lpData = reinterpret_cast<LPSTR>(pAudioData);
        hdr.dwBufferLength = dwAudioBytes;

        waveOutPrepareHeader(hWaveOut, &hdr, sizeof(WAVEHDR));
        waveOutWrite(hWaveOut, &hdr, sizeof(WAVEHDR));

        DWORD waitStart = GetTickCount();
        while (!(hdr.dwFlags & WHDR_DONE) && (GetTickCount() - waitStart < 3000))
        {
            Sleep(25);
        }

        waveOutUnprepareHeader(hWaveOut, &hdr, sizeof(WAVEHDR));
        waveOutClose(hWaveOut);
        LogOverlay(L"PlaySpeakerSoundThread: speaker playback completed successfully");
    }
    else
    {
        LogOverlay(L"PlaySpeakerSoundThread: waveOutOpen failed, fallback to MessageBeep");
        MessageBeep(MB_OK);
    }

    free(pBuffer);
    return 0;
}

static void PlayFeedbackSound(const WCHAR* soundOverride = NULL)
{
    if (soundOverride && _wcsicmp(soundOverride, L"none") == 0)
    {
        LogOverlay(L"PlayFeedbackSound: sound set to 'none' (silent).");
        return;
    }

    WCHAR assetPath[MAX_PATH] = {0};
    if (GetModuleFileNameW(g_hInst, assetPath, ARRAYSIZE(assetPath)))
    {
        PathRemoveFileSpecW(assetPath);
        PathRemoveFileSpecW(assetPath);
        PathAppendW(assetPath, L"assets\\hello_verified.wav");
    }

    LPCWSTR targetSound = NULL;
    if (soundOverride && wcslen(soundOverride) > 0 && _wcsicmp(soundOverride, L"default") != 0)
    {
        if (PathFileExistsW(soundOverride))
        {
            targetSound = soundOverride;
        }
    }

    if (!targetSound)
    {
        if (PathFileExistsW(assetPath))
        {
            targetSound = assetPath;
        }
        else if (PathFileExistsW(L"C:\\Windows\\Media\\Windows Notify.wav"))
        {
            targetSound = L"C:\\Windows\\Media\\Windows Notify.wav";
        }
        else if (PathFileExistsW(L"C:\\Windows\\Media\\Windows Unlock.wav"))
        {
            targetSound = L"C:\\Windows\\Media\\Windows Unlock.wav";
        }
    }

    if (targetSound)
    {
        LogOverlay(L"PlayFeedbackSound: playing %s exclusively through system speakers", targetSound);
        SoundThreadParams* pParams = new SoundThreadParams();
        StringCchCopyW(pParams->soundPath, ARRAYSIZE(pParams->soundPath), targetSound);
        HANDLE hThread = CreateThread(NULL, 0, PlaySpeakerSoundThread, pParams, 0, NULL);
        if (hThread)
        {
            CloseHandle(hThread);
        }
        else
        {
            delete pParams;
            MessageBeep(MB_OK);
        }
    }
    else
    {
        MessageBeep(MB_OK);
    }
}

static inline void PremultiplyAlpha(void* pBits, int totalPixels)
{
    if (!pBits) return;
    RGBQUAD* pPixel = reinterpret_cast<RGBQUAD*>(pBits);
    for (int i = 0; i < totalPixels; i++)
    {
        BYTE a = pPixel[i].rgbReserved;
        if (a == 0)
        {
            pPixel[i].rgbRed = 0;
            pPixel[i].rgbGreen = 0;
            pPixel[i].rgbBlue = 0;
        }
        else if (a < 255)
        {
            pPixel[i].rgbRed   = (BYTE)(((DWORD)pPixel[i].rgbRed * a + 127) / 255);
            pPixel[i].rgbGreen = (BYTE)(((DWORD)pPixel[i].rgbGreen * a + 127) / 255);
            pPixel[i].rgbBlue  = (BYTE)(((DWORD)pPixel[i].rgbBlue * a + 127) / 255);
        }
    }
}

static bool IsLockScreenDesktopOverlay()
{
    HDESK hInput = OpenInputDesktop(0, FALSE, DESKTOP_READOBJECTS);
    if (!hInput) return false;
    WCHAR deskName[64] = {0};
    DWORD needed = 0;
    BOOL ok = GetUserObjectInformationW(hInput, UOI_NAME, deskName, sizeof(deskName), &needed);
    CloseDesktop(hInput);
    return (ok && _wcsicmp(deskName, L"Winlogon") == 0);
}

FaceOverlay::FaceOverlay() :
    m_hwnd(NULL),
    m_hThread(NULL),
    m_bRunning(FALSE),
    m_state(OVERLAY_HIDDEN),
    m_startTime(0),
    m_verifiedTime(0),
    m_failedTime(0),
    m_bPlayedWinkSound(false),
    m_bLowLight(false),
    m_bHoldMessage(false),
    m_bFillLight(false),
    m_fillLightTick(0),
    m_lightAlpha(0.0f),
    m_scenario(1),
    m_spinProgress(0.0f),
    m_winkProgress(0.0f),
    m_fadeAlpha(1.0f)
{
    StringCchCopyW(m_soundChoice, ARRAYSIZE(m_soundChoice), L"default");
    EnsureGdiplus();
    InitializeCriticalSection(&m_cs);
    StringCchCopyW(m_username, ARRAYSIZE(m_username), L"Aryan");
    StringCchCopyW(m_statusText, ARRAYSIZE(m_statusText), L"Scanning face");
    m_promptText[0] = L'\0';
}

FaceOverlay::~FaceOverlay()
{
    Hide(true);
    DeleteCriticalSection(&m_cs);
    ReleaseGdiplus();
}

LRESULT CALLBACK FaceOverlay::WndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam)
{
    return DefWindowProcW(hwnd, msg, wParam, lParam);
}

void FaceOverlay::Show(const WCHAR* username, int scenario)
{
    EnterCriticalSection(&m_cs);
    m_scenario = scenario;
    if (username && wcslen(username) > 0)
    {
        StringCchCopyW(m_username, ARRAYSIZE(m_username), username);
    }
    m_state = OVERLAY_SCANNING;
    StringCchCopyW(m_statusText, ARRAYSIZE(m_statusText), L"Looking for you...");
    m_startTime = GetTickCount();
    m_verifiedTime = 0;
    m_failedTime = 0;
    m_bPlayedWinkSound = false;
    m_bLowLight = false;
    m_spinProgress = 0.0f;
    m_winkProgress = 0.0f;
    m_fadeAlpha = 1.0f;

    if (!m_bRunning)
    {
        m_bRunning = TRUE;
        LogOverlay(L"Spawning AnimationThread (scenario=%d)...", m_scenario);
        m_hThread = CreateThread(NULL, 0, AnimationThread, this, 0, NULL);
    }
    LeaveCriticalSection(&m_cs);
}

void FaceOverlay::SetState(OVERLAY_STATE state, const WCHAR* customText, bool hold)
{
    EnterCriticalSection(&m_cs);
    m_state = state;
    m_bHoldMessage = (state == OVERLAY_FAILED) && hold;
    if (state == OVERLAY_SCANNING)
    {
        // Back to the eye after a result faded out: the animation fades it in again (it used to
        // stay invisible for the rest of the lock after the first unsuccessful attempt).
        m_verifiedTime = 0;
        m_failedTime = 0;
    }
    else if (state == OVERLAY_VERIFIED)
    {
        m_fadeAlpha = 1.0f;  // a result shows at once, even right after an earlier one faded out
        m_verifiedTime = GetTickCount();
        // Play the chosen unlock sound now. It used to wait for the wink, 1 s into the animation, and
        // Windows often unlocked (and the overlay closed) before that, so the sound never played.
        m_bPlayedWinkSound = true;
        PlayFeedbackSound(m_soundChoice);
        WCHAR formattedUser[128] = {0};
        StringCchCopyW(formattedUser, ARRAYSIZE(formattedUser), m_username);
        if (formattedUser[0] >= L'a' && formattedUser[0] <= L'z')
        {
            formattedUser[0] = formattedUser[0] - L'a' + L'A';
        }
        if (customText)
        {
            StringCchCopyW(m_statusText, ARRAYSIZE(m_statusText), customText);
        }
        else
        {
            // Windows has not confirmed the sign-in at this point, so never say "Welcome".
            StringCchCopyW(m_statusText, ARRAYSIZE(m_statusText), L"Face verified");
        }
        LogOverlay(L"State changed to OVERLAY_VERIFIED (%s)", m_statusText);
    }
    else if (state == OVERLAY_FAILED)
    {
        m_fadeAlpha = 1.0f;
        m_failedTime = GetTickCount();
        StringCchCopyW(m_statusText, ARRAYSIZE(m_statusText), customText ? customText : L"Couldn't recognize face. Use PIN.");
        LogOverlay(L"State changed to OVERLAY_FAILED (%s)", m_statusText);
    }
    LeaveCriticalSection(&m_cs);
}

void FaceOverlay::ResumeScanning()
{
    EnterCriticalSection(&m_cs);
    if (m_state == OVERLAY_FAILED)
    {
        m_state = OVERLAY_SCANNING;
        m_bHoldMessage = false;
        m_failedTime = 0;
        LogOverlay(L"Scanning again; the eye returns.");
    }
    LeaveCriticalSection(&m_cs);
}

void FaceOverlay::SetPrompt(const WCHAR* prompt)
{
    EnterCriticalSection(&m_cs);
    if (prompt && prompt[0])
        StringCchCopyW(m_promptText, ARRAYSIZE(m_promptText), prompt);
    else
        m_promptText[0] = L'\0';
    LeaveCriticalSection(&m_cs);
}

void FaceOverlay::SetLowLight(bool bLowLight)
{
    EnterCriticalSection(&m_cs);
    if (m_bLowLight != bLowLight)
    {
        m_bLowLight = bLowLight;
        LogOverlay(L"SetLowLight changed to: %d", bLowLight);
    }
    LeaveCriticalSection(&m_cs);
}

void FaceOverlay::SetFillLight(bool bOn)
{
    EnterCriticalSection(&m_cs);
    if (m_bFillLight != bOn)
    {
        m_bFillLight = bOn;
        LogOverlay(L"SetFillLight changed to: %d", bOn);
    }
    if (bOn) m_fillLightTick = GetTickCount();
    LeaveCriticalSection(&m_cs);
}

void FaceOverlay::SetSound(const WCHAR* soundChoice)
{
    EnterCriticalSection(&m_cs);
    if (soundChoice && wcslen(soundChoice) > 0)
    {
        StringCchCopyW(m_soundChoice, ARRAYSIZE(m_soundChoice), soundChoice);
        LogOverlay(L"SetSound changed to: %s", m_soundChoice);
    }
    LeaveCriticalSection(&m_cs);
}

void FaceOverlay::Hide(bool bForce)
{
    EnterCriticalSection(&m_cs);
    bool bLockScenario = (m_scenario == CPUS_LOGON || m_scenario == CPUS_UNLOCK_WORKSTATION || (int)m_scenario <= 1);
    if (!bForce && (bLockScenario || IsLockScreenDesktopOverlay()) && m_state != OVERLAY_VERIFIED)
    {
        LogOverlay(L"Hide requested but lock screen is still active; keeping overlay alive and scanning!");
        m_state = OVERLAY_SCANNING;
        m_fadeAlpha = 1.0f;
        LeaveCriticalSection(&m_cs);
        return;
    }
    m_bRunning = FALSE;
    LeaveCriticalSection(&m_cs);

    if (m_hwnd)
    {
        ShowWindow(m_hwnd, SW_HIDE);
        DestroyWindow(m_hwnd);
        m_hwnd = NULL;
    }

    if (m_hThread)
    {
        WaitForSingleObject(m_hThread, 500);
        CloseHandle(m_hThread);
        m_hThread = NULL;
    }
}

// ---------------------------------------------------------------------------------------------
// Auto-brighten fill light
// ---------------------------------------------------------------------------------------------
// In a dark room the display is the only light on your face, and the lock screen is mostly dark.
// While the face service asks for it, a steady warm-white glow fades in along the left, right and
// bottom edges of the screen. The top stays clear for the eye, the centre for the PIN box. It
// never flashes: it fades in and out over 0.6 s and is click-through.

static const DWORD kFillLightTimeoutMs = 20000;  // no word from the service for this long: fade out
static const float kFillLightFadeMs = 600.0f;

// Builds the glow once and hands it to a layered window, which keeps its own copy.
static bool PaintFillLight(HWND hwnd, int x, int y, int w, int h)
{
    HDC hdcScreen = GetDC(NULL);
    if (!hdcScreen) return false;
    HDC hdcMem = CreateCompatibleDC(hdcScreen);
    BITMAPINFO bmi = {0};
    bmi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    bmi.bmiHeader.biWidth = w;
    bmi.bmiHeader.biHeight = -h;  // top-down
    bmi.bmiHeader.biPlanes = 1;
    bmi.bmiHeader.biBitCount = 32;
    bmi.bmiHeader.biCompression = BI_RGB;
    void* pBits = NULL;
    HBITMAP hBitmap = hdcMem ? CreateDIBSection(hdcScreen, &bmi, DIB_RGB_COLORS, &pBits, NULL, 0) : NULL;
    bool ok = false;
    if (hBitmap && pBits)
    {
        // Strength 0..1 -> premultiplied warm white, softened toward the inside edge.
        DWORD lut[1025];
        for (int i = 0; i <= 1024; i++)
        {
            float f = (float)i / 1024.0f;
            DWORD a = (DWORD)(std::pow(f, 1.6f) * 255.0f + 0.5f);
            lut[i] = (a << 24) | (((255 * a) / 255) << 16) | (((246 * a) / 255) << 8) | ((228 * a) / 255);
        }
        const float side = w * 0.20f;    // left and right bands
        const float bottom = h * 0.20f;  // bottom band
        DWORD* px = static_cast<DWORD*>(pBits);
        for (int row = 0; row < h; row++)
        {
            float fb = 1.0f - (float)(h - 1 - row) / bottom;
            for (int col = 0; col < w; col++)
            {
                float fl = 1.0f - (float)col / side;
                float fr = 1.0f - (float)(w - 1 - col) / side;
                float f = fl > fr ? fl : fr;
                if (fb > f) f = fb;
                px[(size_t)row * w + col] = f <= 0.0f ? 0 : lut[(int)((f >= 1.0f ? 1.0f : f) * 1024.0f)];
            }
        }
        HBITMAP hOld = (HBITMAP)SelectObject(hdcMem, hBitmap);
        POINT ptSrc = {0, 0};
        POINT ptDst = {x, y};
        SIZE sz = {w, h};
        BLENDFUNCTION blend = { AC_SRC_OVER, 0, 0, AC_SRC_ALPHA };  // starts invisible
        ok = UpdateLayeredWindow(hwnd, hdcScreen, &ptDst, &sz, hdcMem, &ptSrc, 0, &blend, ULW_ALPHA) != FALSE;
        SelectObject(hdcMem, hOld);
    }
    if (hBitmap) DeleteObject(hBitmap);
    if (hdcMem) DeleteDC(hdcMem);
    ReleaseDC(NULL, hdcScreen);
    return ok;
}

DWORD WINAPI FaceOverlay::AnimationThread(LPVOID lpParam)
{
    FaceOverlay* pThis = reinterpret_cast<FaceOverlay*>(lpParam);

    bool bLockScenario = (pThis->m_scenario == CPUS_LOGON || pThis->m_scenario == CPUS_UNLOCK_WORKSTATION || (int)pThis->m_scenario <= 1);

    HDESK hTargetDesk = NULL;
    if (bLockScenario)
    {
        // On lock screen, attach directly to Winlogon desktop where the lock screen and LogonUI live!
        hTargetDesk = OpenDesktopW(L"Winlogon", 0, FALSE, MAXIMUM_ALLOWED);
        if (!hTargetDesk)
        {
            hTargetDesk = OpenInputDesktop(0, FALSE, MAXIMUM_ALLOWED);
        }
    }
    else
    {
        // On CredUI / in-session prompt, attach to active input desktop
        hTargetDesk = OpenInputDesktop(0, FALSE, MAXIMUM_ALLOWED);
        if (!hTargetDesk)
        {
            hTargetDesk = OpenDesktopW(L"Winlogon", 0, FALSE, MAXIMUM_ALLOWED);
        }
    }

    if (hTargetDesk)
    {
        BOOL bSet = SetThreadDesktop(hTargetDesk);
        LogOverlay(L"AnimationThread: SetThreadDesktop result=%d, err=%lu, hDesk=%p (scenario=%d)",
                   bSet, GetLastError(), hTargetDesk, pThis->m_scenario);
    }
    else
    {
        LogOverlay(L"AnimationThread: OpenDesktop failed, err=%lu", GetLastError());
    }

    pThis->RunAnimation();

    if (hTargetDesk)
    {
        CloseDesktop(hTargetDesk);
    }
    return 0;
}

void FaceOverlay::RunAnimation()
{
    LogOverlay(L"RunAnimation started (scenario=%d)", m_scenario);

    HINSTANCE hInst = g_hInst ? g_hInst : GetModuleHandleW(NULL);
    const WCHAR* className = L"HazeUnlockNativeOverlay";

    WNDCLASSEXW wc = {0};
    wc.cbSize = sizeof(wc);
    wc.style = CS_HREDRAW | CS_VREDRAW;
    wc.lpfnWndProc = WndProc;
    wc.hInstance = hInst;
    wc.lpszClassName = className;
    RegisterClassExW(&wc);

    bool bLockScenario = (m_scenario == CPUS_LOGON || m_scenario == CPUS_UNLOCK_WORKSTATION || (int)m_scenario <= 1);
    HWND hwndSec = NULL;

    // Only search for CredUI window if NOT in lock screen scenario
    if (!bLockScenario || m_scenario == CPUS_CREDUI || (int)m_scenario >= 3)
    {
        for (int i = 0; i < 20; i++)
        {
            hwndSec = FindWindowW(L"Credential Dialog Xaml Host", L"Windows Security");
            if (!hwndSec) hwndSec = FindWindowW(NULL, L"Windows Security");
            if (!hwndSec) hwndSec = FindWindowW(L"Credential Dialog Xaml Host", NULL);
            if (hwndSec && IsWindowVisible(hwndSec))
            {
                RECT rc = {0};
                GetWindowRect(hwndSec, &rc);
                int w = rc.right - rc.left;
                int h = rc.bottom - rc.top;
                if (w < 1000 && h < 800 && w > 100 && h > 100)
                {
                    break;
                }
                hwndSec = NULL;
            }
            Sleep(25);
        }
    }

    bool bIsCredUI = (hwndSec != NULL && IsWindowVisible(hwndSec)) && !bLockScenario;
    bool bIsLockScreen = bLockScenario || !bIsCredUI;

    // On interactive desktop with NO CredUI prompt and NOT lock screen, skip creation
    if (!bLockScenario && !bIsCredUI)
    {
        LogOverlay(L"Interactive desktop without CredUI prompt: skipping overlay creation.");
        m_bRunning = FALSE;
        return;
    }

    HMONITOR hMon = MonitorFromWindow(hwndSec ? hwndSec : GetDesktopWindow(), MONITOR_DEFAULTTOPRIMARY);
    MONITORINFO mi = { sizeof(mi) };
    GetMonitorInfoW(hMon, &mi);

    int monW = mi.rcMonitor.right - mi.rcMonitor.left;
    int monH = mi.rcMonitor.bottom - mi.rcMonitor.top;

    // Text is drawn in points, so it grows with the display's scaling (125% here makes 11.5 pt
    // about 19 px tall). Size the lock-screen window for that, with room for the eye, a prompt
    // and the low-light line, so no line is cut off at the bottom.
    float uiScale = 1.0f;
    {
        HDC hdcDpi = GetDC(NULL);
        int dpiY = hdcDpi ? GetDeviceCaps(hdcDpi, LOGPIXELSY) : 96;
        if (hdcDpi) ReleaseDC(NULL, hdcDpi);
        if (dpiY > 96) uiScale = dpiY / 96.0f;
    }
    int winW = (int)(440 * uiScale);
    int winH = (int)(62 + 3 * 28 * uiScale + 12);
    int posX = mi.rcMonitor.left + (monW - winW) / 2;
    // Exactly at the top, just below the webcam as requested
    int posY = mi.rcMonitor.top + 24;

    if (bIsCredUI)
    {
        RECT rc = {0};
        if (FAILED(DwmGetWindowAttribute(hwndSec, DWMWA_EXTENDED_FRAME_BOUNDS, &rc, sizeof(rc))))
        {
            GetWindowRect(hwndSec, &rc);
        }
        int dlgW = rc.right - rc.left;
        int dlgH = rc.bottom - rc.top;

        // Position the overlay to completely cover the horizontal separating line
        // and the PIN logo / title band, while leaving the native app title and description visible.
        // The line is located right at ~0.215 of dlgH. Raising posY by 8px and expanding winH by 10px
        // cleanly and completely covers the separation line in both light and dark themes.
        posX = rc.left;
        posY = rc.top + (int)(dlgH * 0.215) - 8;
        winW = dlgW;
        winH = (int)(dlgH * 0.320) + 10;
        LogOverlay(L"CredUI dialog scenario: attached replacement overlay (%d,%d %dx%d)", posX, posY, winW, winH);
    }
    else
    {
        LogOverlay(L"Lock screen scenario: top-of-screen webcam position (%d,%d %dx%d)", posX, posY, winW, winH);
    }

    typedef HWND (WINAPI *pfnCreateWindowInBand)(
        DWORD dwExStyle,
        LPCWSTR lpClassName,
        LPCWSTR lpWindowName,
        DWORD dwStyle,
        int X,
        int Y,
        int nWidth,
        int nHeight,
        HWND hWndParent,
        HMENU hMenu,
        HINSTANCE hInstance,
        LPVOID lpParam,
        DWORD dwBand
    );

    HMODULE hUser32 = GetModuleHandleW(L"user32.dll");
    pfnCreateWindowInBand pCreateWindowInBand = hUser32 ? (pfnCreateWindowInBand)GetProcAddress(hUser32, "CreateWindowInBand") : NULL;

    DWORD dwExStyle = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT;
    if (!bIsCredUI)
    {
        dwExStyle |= WS_EX_TOPMOST;
    }
    DWORD dwStyle = WS_POPUP;

    HWND hwndCreated = NULL;
    if (pCreateWindowInBand && bIsLockScreen)
    {
        DWORD bands[] = { 16, 15, 14, 7, 6, 0 };
        for (DWORD band : bands)
        {
            hwndCreated = pCreateWindowInBand(
                dwExStyle,
                className,
                L"Haze Unlock Overlay",
                dwStyle,
                posX, posY, winW, winH,
                NULL, NULL, hInst, NULL,
                band
            );
            if (hwndCreated)
            {
                LogOverlay(L"CreateWindowInBand (band=%lu) succeeded! HWND=%p at (%d,%d %dx%d)", band, hwndCreated, posX, posY, winW, winH);
                break;
            }
        }
    }

    if (!hwndCreated)
    {
        hwndCreated = CreateWindowExW(
            dwExStyle,
            className,
            L"Haze Unlock Overlay",
            dwStyle,
            posX, posY, winW, winH,
            bIsCredUI ? hwndSec : NULL, // ATTACH AS OWNED WINDOW OF CREDUI LOGIN PROMPT!
            NULL, hInst, NULL
        );
    }

    m_hwnd = hwndCreated;
    if (!m_hwnd)
    {
        LogOverlay(L"Overlay window creation failed: %lu", GetLastError());
        m_bRunning = FALSE;
        return;
    }
    // The Auto-brighten fill light uses a second, full-screen layered window in the same band,
    // made only when it is first needed.
    HWND hwndLight = NULL;
    bool lightFailed = false;
    BYTE lightShown = 0;
    auto createLayered = [&](int x, int y, int w, int h) -> HWND
    {
        HWND created = NULL;
        if (pCreateWindowInBand && bIsLockScreen)
        {
            DWORD lightBands[] = { 16, 15, 14, 7, 6, 0 };
            for (DWORD band : lightBands)
            {
                created = pCreateWindowInBand(dwExStyle, className, L"Haze Unlock Light", dwStyle,
                                              x, y, w, h, NULL, NULL, hInst, NULL, band);
                if (created) break;
            }
        }
        if (!created)
        {
            created = CreateWindowExW(dwExStyle, className, L"Haze Unlock Light", dwStyle, x, y, w, h,
                                      NULL, NULL, hInst, NULL);
        }
        return created;
    };
    LogOverlay(L"Overlay window created successfully! HWND=%p at (%d,%d %dx%d)", m_hwnd, posX, posY, winW, winH);

    HDC hdcScreen = GetDC(NULL);
    HDC hdcMem = CreateCompatibleDC(hdcScreen);

    BITMAPINFO bmi = {0};
    bmi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    bmi.bmiHeader.biWidth = winW;
    bmi.bmiHeader.biHeight = -winH; // top-down
    bmi.bmiHeader.biPlanes = 1;
    bmi.bmiHeader.biBitCount = 32;
    bmi.bmiHeader.biCompression = BI_RGB;

    void* pBits = NULL;
    HBITMAP hBitmap = CreateDIBSection(hdcScreen, &bmi, DIB_RGB_COLORS, &pBits, NULL, 0);
    HBITMAP hOldBitmap = (HBITMAP)SelectObject(hdcMem, hBitmap);

    POINT ptSrc = {0, 0};
    POINT ptDst = {posX, posY};
    SIZE sz = {winW, winH};
    BLENDFUNCTION blend = {0};
    blend.BlendOp = AC_SRC_OVER;
    blend.BlendFlags = 0;
    blend.SourceConstantAlpha = 255;
    blend.AlphaFormat = AC_SRC_ALPHA;

    // Initial render
    {
        Gdiplus::Graphics g(hdcMem);
        g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        g.SetTextRenderingHint(Gdiplus::TextRenderingHintAntiAliasGridFit);
        g.Clear(Gdiplus::Color(0, 0, 0, 0));
        RenderFrame(g, winW, winH);
    }
    PremultiplyAlpha(pBits, winW * winH);
    UpdateLayeredWindow(m_hwnd, hdcScreen, &ptDst, &sz, hdcMem, &ptSrc, 0, &blend, ULW_ALPHA);

    if (bIsCredUI)
    {
        SetWindowPos(m_hwnd, NULL, posX, posY, winW, winH, SWP_SHOWWINDOW | SWP_NOACTIVATE | SWP_NOZORDER);
    }
    else
    {
        SetWindowPos(m_hwnd, HWND_TOPMOST, posX, posY, winW, winH, SWP_SHOWWINDOW | SWP_NOACTIVATE);
    }
    ShowWindow(m_hwnd, SW_SHOWNOACTIVATE);

    while (m_bRunning)
    {
        MSG msg;
        while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE))
        {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }

        if (bIsCredUI)
        {
            // For CredUI dialog, ensure overlay follows dialog position and exits IMMEDIATELY when dialog is hidden or closed
            if (!hwndSec || !IsWindow(hwndSec) || !IsWindowVisible(hwndSec))
            {
                LogOverlay(L"CredUI dialog closed or hidden. Exiting overlay immediately.");
                ShowWindow(m_hwnd, SW_HIDE);
                DestroyWindow(m_hwnd);
                m_hwnd = NULL;
                m_bRunning = FALSE;
                break;
            }

            RECT rcSec = {0};
            bool bGotRect = SUCCEEDED(DwmGetWindowAttribute(hwndSec, DWMWA_EXTENDED_FRAME_BOUNDS, &rcSec, sizeof(rcSec)));
            if (!bGotRect)
            {
                bGotRect = (GetWindowRect(hwndSec, &rcSec) != FALSE);
            }
            if (bGotRect)
            {
                int dlgW = rcSec.right - rcSec.left;
                int dlgH = rcSec.bottom - rcSec.top;
                int targetX = rcSec.left;
                int targetY = rcSec.top + (int)(dlgH * 0.215) - 8;
                int targetW = dlgW;
                int targetH = (int)(dlgH * 0.320) + 10;

                if (targetX != posX || targetY != posY || targetW != winW || targetH != winH)
                {
                    posX = targetX;
                    posY = targetY;
                    if (targetW != winW || targetH != winH)
                    {
                        winW = targetW;
                        winH = targetH;
                        sz.cx = winW;
                        sz.cy = winH;

                        // Recreate DIB section dynamically for resizing
                        SelectObject(hdcMem, hOldBitmap);
                        DeleteObject(hBitmap);

                        bmi.bmiHeader.biWidth = winW;
                        bmi.bmiHeader.biHeight = -winH;
                        hBitmap = CreateDIBSection(hdcScreen, &bmi, DIB_RGB_COLORS, &pBits, NULL, 0);
                        hOldBitmap = (HBITMAP)SelectObject(hdcMem, hBitmap);
                    }
                    ptDst.x = posX;
                    ptDst.y = posY;
                    SetWindowPos(m_hwnd, NULL, posX, posY, winW, winH, SWP_NOACTIVATE | SWP_NOZORDER | SWP_NOREDRAW);
                }
            }
        }
        else
        {
            // Auto-brighten fill light, kept just below the eye.
            EnterCriticalSection(&m_cs);
            float lightTarget = (m_bFillLight && GetTickCount() - m_fillLightTick < kFillLightTimeoutMs) ? 1.0f : 0.0f;
            LeaveCriticalSection(&m_cs);
            float step = 16.0f / kFillLightFadeMs;
            if (m_lightAlpha < lightTarget) m_lightAlpha = (m_lightAlpha + step < lightTarget) ? m_lightAlpha + step : lightTarget;
            else if (m_lightAlpha > lightTarget) m_lightAlpha = (m_lightAlpha - step > lightTarget) ? m_lightAlpha - step : lightTarget;
            BYTE wantAlpha = (BYTE)(m_lightAlpha * 255.0f + 0.5f);

            if (wantAlpha && !hwndLight && !lightFailed)
            {
                int lx = mi.rcMonitor.left, ly = mi.rcMonitor.top;
                hwndLight = createLayered(lx, ly, monW, monH);
                if (hwndLight && PaintFillLight(hwndLight, lx, ly, monW, monH))
                {
                    LogOverlay(L"Fill light window ready (%dx%d).", monW, monH);
                }
                else
                {
                    LogOverlay(L"Fill light unavailable (err=%lu); panel brightness only.", GetLastError());
                    if (hwndLight) DestroyWindow(hwndLight);
                    hwndLight = NULL;
                    lightFailed = true;
                }
            }
            if (hwndLight && wantAlpha != lightShown)
            {
                BLENDFUNCTION lightBlend = { AC_SRC_OVER, 0, wantAlpha, AC_SRC_ALPHA };
                UpdateLayeredWindow(hwndLight, NULL, NULL, NULL, NULL, NULL, 0, &lightBlend, ULW_ALPHA);
                if (!wantAlpha) ShowWindow(hwndLight, SW_HIDE);
                else if (!lightShown) ShowWindow(hwndLight, SW_SHOWNOACTIVATE);
                lightShown = wantAlpha;
            }
            if (hwndLight && lightShown)
            {
                SetWindowPos(hwndLight, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOREDRAW);
            }
            SetWindowPos(m_hwnd, HWND_TOPMOST, posX, posY, winW, winH, SWP_NOACTIVATE | SWP_NOREDRAW);
        }

        EnterCriticalSection(&m_cs);
        OVERLAY_STATE curState = m_state;
        DWORD now = GetTickCount();

        // Update animation parameters
        if (curState == OVERLAY_VERIFIED && m_verifiedTime > 0)
        {
            DWORD elapsed = now - m_verifiedTime;
            // 1. Spin into smiley face (0 to 500ms)
            if (elapsed < 500)
            {
                float t = (float)elapsed / 500.0f;
                m_spinProgress = (t < 0.5f) ? (4.0f * t * t * t) : (1.0f - std::pow(-2.0f * t + 2.0f, 3.0f) / 2.0f);
            }
            else
            {
                m_spinProgress = 1.0f;
            }

            // 2. Wink right eye from 1050ms to 1350ms
            if (elapsed >= 1050 && elapsed < 1350)
            {
                float wt = (float)(elapsed - 1050) / 300.0f;
                m_winkProgress = std::sin(wt * 3.14159265f);

                if (!m_bPlayedWinkSound)
                {
                    m_bPlayedWinkSound = true;
                    PlayFeedbackSound(m_soundChoice);
                }
            }
            else
            {
                m_winkProgress = 0.0f;
            }

            // 3. Fade out after 2.5s (only if desktop unlocked)
            if (elapsed > 2500)
            {
                float ft = (float)(elapsed - 2500) / 400.0f;
                if (ft >= 1.0f)
                {
                    m_fadeAlpha = 0.0f;
                    if (!bIsLockScreen)
                    {
                        m_bRunning = FALSE;
                    }
                }
                else
                {
                    m_fadeAlpha = 1.0f - ft;
                }
            }
        }
        else if (curState == OVERLAY_SCANNING && m_fadeAlpha < 1.0f)
        {
            // Fade the eye back in over 0.3 s.
            m_fadeAlpha += 16.0f / 300.0f;
            if (m_fadeAlpha > 1.0f) m_fadeAlpha = 1.0f;
        }
        else if (curState == OVERLAY_FAILED && m_bHoldMessage)
        {
            m_fadeAlpha = 1.0f;  // a message that must stay readable (face unlock paused, use your PIN)
        }
        else if (curState == OVERLAY_FAILED && m_failedTime > 0)
        {
            DWORD elapsed = now - m_failedTime;
            if (elapsed > 2000)
            {
                float ft = (float)(elapsed - 2000) / 400.0f;
                if (ft >= 1.0f)
                {
                    m_fadeAlpha = 0.0f;
                    if (!bIsLockScreen)
                    {
                        m_bRunning = FALSE;
                    }
                }
                else
                {
                    m_fadeAlpha = 1.0f - ft;
                }
            }
        }
        LeaveCriticalSection(&m_cs);

        // Render with GDI+
        {
            Gdiplus::Graphics g(hdcMem);
            g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
            g.SetTextRenderingHint(Gdiplus::TextRenderingHintAntiAliasGridFit);
            g.Clear(Gdiplus::Color(0, 0, 0, 0));

            RenderFrame(g, winW, winH);
        }
        PremultiplyAlpha(pBits, winW * winH);

        // Commit to screen with UpdateLayeredWindow
        blend.SourceConstantAlpha = (BYTE)(m_fadeAlpha * 255.0f);
        UpdateLayeredWindow(m_hwnd, hdcScreen, &ptDst, &sz, hdcMem, &ptSrc, 0, &blend, ULW_ALPHA);

        Sleep(16); // ~60 FPS
    }

    LogOverlay(L"RunAnimation loop exited. Cleaning up.");
    if (hwndLight)
    {
        ShowWindow(hwndLight, SW_HIDE);
        DestroyWindow(hwndLight);
        hwndLight = NULL;
    }
    SelectObject(hdcMem, hOldBitmap);
    DeleteObject(hBitmap);
    DeleteDC(hdcMem);
    ReleaseDC(NULL, hdcScreen);

    if (m_hwnd)
    {
        DestroyWindow(m_hwnd);
        m_hwnd = NULL;
    }
}

// Height of one text row for this font on this display, never less than the layout's own row:
// with display scaling above 100% a fixed row is too short and the line gets cut.
static float LineHeight(Gdiplus::Graphics& g, const Gdiplus::Font& font, float minimum)
{
    float h = font.GetHeight(&g) + 4.0f;
    return h > minimum ? h : minimum;
}

// ---------------------------------------------------------------------------------------------
// Lock-screen text
// ---------------------------------------------------------------------------------------------
// Windows 11's own type (Segoe UI Variable), drawn as smooth outlines with a soft dark halo so
// white text reads on any wallpaper. Layered windows can't use ClearType, and outlines give
// cleaner grayscale edges than hinted text at these sizes. GDI shortens long family names to
// 31 characters, hence "Semib".

static const WCHAR* const kHeadlineFonts[] = { L"Segoe UI Variable Display Semib", L"Segoe UI Semibold", L"Segoe UI" };
static const WCHAR* const kBodyFonts[] = { L"Segoe UI Variable Text Semibold", L"Segoe UI Semibold", L"Segoe UI" };
static const WCHAR* const kIconFonts[] = { L"Segoe Fluent Icons", L"Segoe MDL2 Assets" };

static const WCHAR* PickFont(const WCHAR* const* names, int count)
{
    for (int i = 0; i < count; i++)
    {
        Gdiplus::FontFamily family(names[i]);
        if (family.GetLastStatus() == Gdiplus::Ok && family.IsStyleAvailable(Gdiplus::FontStyleRegular))
            return names[i];
    }
    return nullptr;
}

static const WCHAR* HeadlineFont()
{
    static const WCHAR* name = PickFont(kHeadlineFonts, ARRAYSIZE(kHeadlineFonts));
    return name ? name : L"Segoe UI";
}

static const WCHAR* BodyFont()
{
    static const WCHAR* name = PickFont(kBodyFonts, ARRAYSIZE(kBodyFonts));
    return name ? name : L"Segoe UI";
}

static const WCHAR* IconFont()
{
    static const WCHAR* name = PickFont(kIconFonts, ARRAYSIZE(kIconFonts));
    return name;  // none: the badge goes without its icon
}

static void AddRoundRect(Gdiplus::GraphicsPath& path, float x, float y, float w, float h, float r)
{
    float d = r * 2.0f;
    path.AddArc(x, y, d, d, 180.0f, 90.0f);
    path.AddArc(x + w - d, y, d, d, 270.0f, 90.0f);
    path.AddArc(x + w - d, y + h - d, d, d, 0.0f, 90.0f);
    path.AddArc(x, y + h - d, d, d, 90.0f, 90.0f);
    path.CloseFigure();
}

// A soft dark halo (a few widening translucent outlines) and a slight drop shadow.
static void SoftShadow(Gdiplus::Graphics& g, const Gdiplus::GraphicsPath& path, float scale)
{
    const struct { float width; BYTE alpha; } rings[] = { { 8.0f, 10 }, { 5.0f, 18 }, { 2.6f, 30 } };
    for (const auto& ring : rings)
    {
        Gdiplus::Pen pen(Gdiplus::Color(ring.alpha, 0, 0, 0), ring.width * scale);
        pen.SetLineJoin(Gdiplus::LineJoinRound);
        g.DrawPath(&pen, &path);
    }
    Gdiplus::GraphicsPath* drop = path.Clone();
    if (drop)
    {
        Gdiplus::Matrix down;
        down.Translate(0.0f, 1.3f * scale);
        drop->Transform(&down);
        Gdiplus::SolidBrush dropBrush(Gdiplus::Color(80, 0, 0, 0));
        g.FillPath(&dropBrush, drop);
        delete drop;
    }
}

// One line of text in the given font, centred on cx, its line box starting at top. A line wider
// than maxWidth is drawn smaller rather than cut. Returns the line's height.
static float DrawLockLine(Gdiplus::Graphics& g, const WCHAR* text, const WCHAR* family, float pt,
                          float cx, float top, float maxWidth, Gdiplus::Color fill)
{
    if (!text || !text[0]) return 0.0f;
    Gdiplus::FontFamily ff(family);
    if (ff.GetLastStatus() != Gdiplus::Ok) return 0.0f;
    const INT style = Gdiplus::FontStyleRegular;
    const float dpi = g.GetDpiY();
    float px = pt * dpi / 72.0f;
    Gdiplus::StringFormat fmt(Gdiplus::StringFormat::GenericTypographic());
    fmt.SetFormatFlags(fmt.GetFormatFlags() | Gdiplus::StringFormatFlagsNoWrap);
    Gdiplus::GraphicsPath path;
    path.AddString(text, -1, &ff, style, px, Gdiplus::PointF(0.0f, 0.0f), &fmt);
    Gdiplus::RectF bounds;
    path.GetBounds(&bounds);
    if (bounds.Width > maxWidth && maxWidth > 0.0f)
    {
        px *= maxWidth / bounds.Width;
        path.Reset();
        path.AddString(text, -1, &ff, style, px, Gdiplus::PointF(0.0f, 0.0f), &fmt);
        path.GetBounds(&bounds);
    }
    const float em = (float)ff.GetEmHeight(style);
    const float ascent = px * ff.GetCellAscent(style) / em;
    const float descent = px * ff.GetCellDescent(style) / em;
    const float lineH = px * ff.GetLineSpacing(style) / em;
    Gdiplus::Matrix place;
    place.Translate(cx - (bounds.X + bounds.Width / 2.0f), top + (lineH - ascent - descent) / 2.0f);
    path.Transform(&place);

    Gdiplus::PixelOffsetMode oldOffset = g.GetPixelOffsetMode();
    g.SetPixelOffsetMode(Gdiplus::PixelOffsetModeHalf);
    SoftShadow(g, path, dpi / 96.0f);
    Gdiplus::SolidBrush brush(fill);
    g.FillPath(&brush, &path);
    g.SetPixelOffsetMode(oldOffset);
    return lineH;
}

// "Low lighting detected" as an amber pill with a sun icon: easy to spot, clearly a hint.
static float DrawLowLightBadge(Gdiplus::Graphics& g, const WCHAR* text, float cx, float top)
{
    Gdiplus::FontFamily ff(BodyFont());
    if (ff.GetLastStatus() != Gdiplus::Ok) return 0.0f;
    const INT style = Gdiplus::FontStyleRegular;
    const float dpi = g.GetDpiY();
    const float scale = dpi / 96.0f;
    const float px = 10.5f * dpi / 72.0f;
    const float em = (float)ff.GetEmHeight(style);
    const float textH = px * (ff.GetCellAscent(style) + ff.GetCellDescent(style)) / em;

    Gdiplus::StringFormat fmt(Gdiplus::StringFormat::GenericTypographic());
    fmt.SetFormatFlags(fmt.GetFormatFlags() | Gdiplus::StringFormatFlagsNoWrap);
    Gdiplus::GraphicsPath label;
    label.AddString(text, -1, &ff, style, px, Gdiplus::PointF(0.0f, 0.0f), &fmt);
    Gdiplus::RectF lb;
    label.GetBounds(&lb);

    Gdiplus::GraphicsPath icon;
    Gdiplus::RectF ib(0.0f, 0.0f, 0.0f, 0.0f);
    const WCHAR* iconFont = IconFont();
    if (iconFont)
    {
        Gdiplus::FontFamily icons(iconFont);
        const WCHAR sun[] = { 0xE706, 0 };  // Brightness
        icon.AddString(sun, 1, &icons, style, px * 1.15f, Gdiplus::PointF(0.0f, 0.0f), &fmt);
        icon.GetBounds(&ib);
    }

    const float padX = 11.0f * scale, padY = 5.0f * scale, gap = 6.0f * scale;
    const float h = textH + 2.0f * padY;
    const float w = padX + (ib.Width > 0.0f ? ib.Width + gap : 0.0f) + lb.Width + padX;
    const float left = cx - w / 2.0f;

    Gdiplus::PixelOffsetMode oldOffset = g.GetPixelOffsetMode();
    g.SetPixelOffsetMode(Gdiplus::PixelOffsetModeHalf);

    Gdiplus::GraphicsPath pill;
    AddRoundRect(pill, left, top, w, h, h / 2.0f);
    Gdiplus::GraphicsPath* drop = pill.Clone();
    if (drop)
    {
        Gdiplus::Matrix down;
        down.Translate(0.0f, 2.0f * scale);
        drop->Transform(&down);
        Gdiplus::Pen blur(Gdiplus::Color(22, 0, 0, 0), 4.0f * scale);
        blur.SetLineJoin(Gdiplus::LineJoinRound);
        g.DrawPath(&blur, drop);
        Gdiplus::SolidBrush dropBrush(Gdiplus::Color(60, 0, 0, 0));
        g.FillPath(&dropBrush, drop);
        delete drop;
    }
    Gdiplus::SolidBrush amber(Gdiplus::Color(245, 255, 196, 58));
    g.FillPath(&amber, &pill);

    Gdiplus::SolidBrush ink(Gdiplus::Color(255, 40, 30, 6));
    float x = left + padX;
    if (ib.Width > 0.0f)
    {
        Gdiplus::Matrix placeIcon;
        placeIcon.Translate(x - ib.X, top + h / 2.0f - (ib.Y + ib.Height / 2.0f));
        icon.Transform(&placeIcon);
        g.FillPath(&ink, &icon);
        x += ib.Width + gap;
    }
    Gdiplus::Matrix placeLabel;
    placeLabel.Translate(x - lb.X, top + padY);
    label.Transform(&placeLabel);
    g.FillPath(&ink, &label);

    g.SetPixelOffsetMode(oldOffset);
    return h;
}

void FaceOverlay::RenderFrame(Gdiplus::Graphics& g, int width, int height)
{
    HWND hwndSecDlg = NULL;
    if (m_scenario == CPUS_CREDUI || (int)m_scenario >= 3)
    {
        hwndSecDlg = FindWindowW(L"Credential Dialog Xaml Host", L"Windows Security");
        if (!hwndSecDlg) hwndSecDlg = FindWindowW(NULL, L"Windows Security");
        if (!hwndSecDlg) hwndSecDlg = FindWindowW(L"Credential Dialog Xaml Host", NULL);
    }
    bool bLockScenario = (m_scenario == CPUS_LOGON || m_scenario == CPUS_UNLOCK_WORKSTATION || (int)m_scenario <= 1);
    bool bIsCredUI = (hwndSecDlg != NULL && IsWindowVisible(hwndSecDlg)) && !bLockScenario;
    bool bIsLockScreen = bLockScenario || !bIsCredUI;
    bool bLightTheme = false;

    float cx = width / 2.0f;
    float cy = bIsCredUI ? 46.0f : 34.0f;

    if (bIsCredUI)
    {
        DWORD val = 1;
        DWORD cb = sizeof(val);
        if (RegGetValueW(HKEY_CURRENT_USER,
                         L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
                         L"AppsUseLightTheme",
                         RRF_RT_REG_DWORD, NULL, &val, &cb) == ERROR_SUCCESS)
        {
            bLightTheme = (val != 0);
        }
        else
        {
            bLightTheme = true;
        }

        // Fill the entire overlay rectangle with solid background to hide ONLY
        // the 9-dot blue PIN logo and "Enter your PIN" text completely
        Gdiplus::SolidBrush bgBrush(bLightTheme ? Gdiplus::Color(255, 255, 255, 255) : Gdiplus::Color(255, 32, 32, 32));
        g.FillRectangle(&bgBrush, 0.0f, 0.0f, (float)width, (float)height);
    }

    Gdiplus::Color accentColor;
    Gdiplus::Color textColor;
    Gdiplus::Color shadowColor;

    if (bIsCredUI && bLightTheme)
    {
        accentColor = Gdiplus::Color(255, 0, 103, 192); // Windows 11 Fluent Blue #0067C0
        textColor   = Gdiplus::Color(255, 25, 25, 25);   // Dark Charcoal #191919
        shadowColor = Gdiplus::Color(25, 0, 0, 0);       // Soft subtle shadow
    }
    else
    {
        accentColor = Gdiplus::Color(255, 255, 255, 255); // Pure white
        textColor   = Gdiplus::Color(255, 255, 255, 255);
        shadowColor = Gdiplus::Color(110, 0, 0, 0);       // Drop shadow
    }

    Gdiplus::SolidBrush accentBrush(accentColor);
    Gdiplus::SolidBrush textBrush(textColor);
    Gdiplus::Pen accentPen(accentColor, bIsCredUI ? 4.5f : 4.5f);
    accentPen.SetStartCap(Gdiplus::LineCapRound);
    accentPen.SetEndCap(Gdiplus::LineCapRound);

    Gdiplus::Pen shadowPen(shadowColor, bIsCredUI ? 4.5f : 4.5f);
    shadowPen.SetStartCap(Gdiplus::LineCapRound);
    shadowPen.SetEndCap(Gdiplus::LineCapRound);
    Gdiplus::SolidBrush shadowBrush(shadowColor);

    float arcR = 22.0f;
    float eyeOffset = 14.0f;
    float eyeYOffset = 8.0f;

    if (m_state == OVERLAY_SCANNING)
    {
        // ── SCANNING PHASE (Dynamic gaze & natural eyelid blinking) ──
        DWORD now = GetTickCount();
        DWORD elapsed = now - m_startTime;
        float gazeX = std::sin(elapsed * 0.0035f) * (bIsCredUI ? 5.0f : 6.0f);

        // Periodic eyelid blink every 2200ms lasting 240ms
        DWORD blinkCycle = elapsed % 2200;
        float blinkScale = 1.0f;
        if (blinkCycle < 240)
        {
            float bt = (float)blinkCycle / 240.0f;
            blinkScale = 1.0f - std::sin(bt * 3.14159265f) * 0.88f;
        }

        // Top arc (shadow + accent)
        float scaledArcH = arcR * 2.0f * blinkScale;
        if (!bLightTheme)
        {
            Gdiplus::RectF arcShadow(cx - arcR, cy - (scaledArcH / 2.0f) + 1.5f, arcR * 2.0f, scaledArcH);
            g.DrawArc(&shadowPen, arcShadow, 200.0f, 140.0f);
        }

        Gdiplus::RectF arcRect(cx - arcR, cy - (scaledArcH / 2.0f), arcR * 2.0f, scaledArcH);
        g.DrawArc(&accentPen, arcRect, 200.0f, 140.0f);

        // Center animated scanning eye / pupil
        float rScan = bIsCredUI ? 11.0f : 12.0f;
        float pupilH = rScan * 2.0f * blinkScale;
        if (!bLightTheme)
        {
            g.FillEllipse(&shadowBrush, cx + gazeX - rScan, cy + 2.0f - (pupilH / 2.0f) + 1.5f, rScan * 2.0f, pupilH);
        }
        g.FillEllipse(&accentBrush, cx + gazeX - rScan, cy + 2.0f - (pupilH / 2.0f), rScan * 2.0f, pupilH);

        // Status and Low Light subtitles below the looking for you eye animation:
        Gdiplus::FontFamily ff(L"Segoe UI");
        Gdiplus::StringFormat sf;
        sf.SetAlignment(Gdiplus::StringAlignmentCenter);
        sf.SetLineAlignment(Gdiplus::StringAlignmentCenter);

        // Status or challenge prompt from the face service ("Checking liveness", "Turn your head
        // slightly left"), shown under the eye; the low-light line moves below it.
        if (!bIsCredUI)
        {
            // Lock screen: a clear white headline under the eye and, in low light, an amber badge.
            float top = 62.0f;
            if (m_promptText[0])
            {
                top += DrawLockLine(g, m_promptText, HeadlineFont(), 14.0f, cx, top, (float)width - 24.0f,
                                    Gdiplus::Color(255, 255, 255, 255));
            }
            if (m_bLowLight)
            {
                DrawLowLightBadge(g, L"Low lighting detected", cx, top + 6.0f);
            }
            return;
        }

        float promptShift = 0.0f;
        if (m_promptText[0])
        {
            Gdiplus::Font fontPrompt(&ff, bIsCredUI ? 11.0f : 11.5f, Gdiplus::FontStyleBold, Gdiplus::UnitPoint);
            float promptY = bIsCredUI ? 92.0f : 62.0f;
            float promptH = LineHeight(g, fontPrompt, 24.0f);
            if (!bLightTheme || !bIsCredUI)
            {
                Gdiplus::RectF ts(0.0f, promptY + 1.5f, (float)width, promptH);
                g.DrawString(m_promptText, -1, &fontPrompt, ts, &sf, &shadowBrush);
            }
            Gdiplus::SolidBrush promptBrush(bIsCredUI && bLightTheme ? Gdiplus::Color(255, 60, 60, 60)
                                                                     : Gdiplus::Color(255, 255, 255, 255));
            Gdiplus::RectF tr(0.0f, promptY, (float)width, promptH);
            g.DrawString(m_promptText, -1, &fontPrompt, tr, &sf, &promptBrush);
            promptShift = promptH;
        }

        if (bIsCredUI)
        {
            if (m_bLowLight)
            {
                Gdiplus::Font fontLowLight(&ff, 11.0f, Gdiplus::FontStyleBold, Gdiplus::UnitPoint);
                float subY = 92.0f + promptShift;
                float textH = LineHeight(g, fontLowLight, 24.0f);

                if (!bLightTheme)
                {
                    Gdiplus::RectF tsSub(0.0f, subY + 1.5f, (float)width, textH);
                    g.DrawString(L"Low lighting detected", -1, &fontLowLight, tsSub, &sf, &shadowBrush);
                }

                Gdiplus::Color subColor = bLightTheme ? Gdiplus::Color(255, 60, 60, 60) : Gdiplus::Color(255, 255, 255, 255);
                Gdiplus::SolidBrush subBrush(subColor);
                Gdiplus::RectF trSub(0.0f, subY, (float)width, textH);
                g.DrawString(L"Low lighting detected", -1, &fontLowLight, trSub, &sf, &subBrush);
            }
        }
        else
        {
            // On Lock Screen: Keep clean look normally;
            // When low light is detected, display bold "Low lighting detected" directly below the eye animation
            if (m_bLowLight)
            {
                Gdiplus::Font fontLowLight(&ff, 11.5f, Gdiplus::FontStyleBold, Gdiplus::UnitPoint);
                float subY = 62.0f + promptShift;
                float textH = LineHeight(g, fontLowLight, 24.0f);

                if (!bLightTheme)
                {
                    Gdiplus::RectF tsSub(0.0f, subY + 1.5f, (float)width, textH);
                    g.DrawString(L"Low lighting detected", -1, &fontLowLight, tsSub, &sf, &shadowBrush);
                }

                Gdiplus::Color subColor = Gdiplus::Color(255, 255, 255, 255);
                Gdiplus::SolidBrush subBrush(subColor);
                Gdiplus::RectF trSub(0.0f, subY, (float)width, textH);
                g.DrawString(L"Low lighting detected", -1, &fontLowLight, trSub, &sf, &subBrush);
            }
        }
    }
    else if (m_state == OVERLAY_VERIFIED)
    {
        // ── VERIFIED PHASE (Smile spin + happy eyes + wink) ──
        float angle = 180.0f + m_spinProgress * 900.0f;

        Gdiplus::Matrix mat;
        mat.RotateAt(angle, Gdiplus::PointF(cx, cy));
        g.SetTransform(&mat);

        Gdiplus::RectF arcRect(cx - arcR, cy - arcR, arcR * 2.0f, arcR * 2.0f);
        if (!bLightTheme)
        {
            g.DrawArc(&shadowPen, cx - arcR, cy - arcR + 1.5f, arcR * 2.0f, arcR * 2.0f, 20.0f, 140.0f);
        }
        g.DrawArc(&accentPen, arcRect, 20.0f, 140.0f);

        g.ResetTransform();

        // Big scanning eye fades out as spin starts
        if (m_spinProgress < 0.4f)
        {
            float eyeAlpha = (1.0f - m_spinProgress / 0.4f) * (bLightTheme ? 200.0f : 255.0f);
            BYTE r = accentColor.GetR();
            BYTE gCol = accentColor.GetG();
            BYTE b = accentColor.GetB();
            Gdiplus::SolidBrush fadeEyeBrush(Gdiplus::Color((BYTE)eyeAlpha, r, gCol, b));
            float rScan = (bIsCredUI ? 11.0f : 12.0f) * (1.0f - m_spinProgress / 0.4f);
            g.FillEllipse(&fadeEyeBrush, cx - rScan, cy + 2.0f - rScan, rScan * 2.0f, rScan * 2.0f);
        }

        // Two happy eyes pop in as spin completes
        if (m_spinProgress > 0.6f)
        {
            float pop = (m_spinProgress - 0.6f) / 0.4f;
            float eyeR = 4.5f * pop;

            // Left eye
            if (!bLightTheme)
            {
                g.FillEllipse(&shadowBrush, cx - eyeOffset - eyeR, cy - eyeYOffset - eyeR + 1.5f, eyeR * 2.0f, eyeR * 2.0f);
            }
            g.FillEllipse(&accentBrush, cx - eyeOffset - eyeR, cy - eyeYOffset - eyeR, eyeR * 2.0f, eyeR * 2.0f);

            // Right eye (winks)
            if (m_winkProgress > 0.01f)
            {
                float winkHeight = eyeR * 2.0f * (1.0f - m_winkProgress * 0.90f);
                if (winkHeight < 2.0f) winkHeight = 2.0f;
                if (!bLightTheme)
                {
                    g.FillEllipse(&shadowBrush, cx + eyeOffset - eyeR, cy - eyeYOffset - winkHeight / 2.0f + 1.5f, eyeR * 2.0f, winkHeight);
                }
                g.FillEllipse(&accentBrush, cx + eyeOffset - eyeR, cy - eyeYOffset - winkHeight / 2.0f, eyeR * 2.0f, winkHeight);
            }
            else
            {
                if (!bLightTheme)
                {
                    g.FillEllipse(&shadowBrush, cx + eyeOffset - eyeR, cy - eyeYOffset - eyeR + 1.5f, eyeR * 2.0f, eyeR * 2.0f);
                }
                g.FillEllipse(&accentBrush, cx + eyeOffset - eyeR, cy - eyeYOffset - eyeR, eyeR * 2.0f, eyeR * 2.0f);
            }
        }

        // Status text below the face
        if (!bIsCredUI)
        {
            DrawLockLine(g, m_statusText, HeadlineFont(), 16.0f, cx, 64.0f, (float)width - 24.0f,
                         Gdiplus::Color(255, 255, 255, 255));
            return;
        }
        Gdiplus::FontFamily fontFamily(L"Segoe UI");
        Gdiplus::Font font(&fontFamily, bIsCredUI ? 13.0f : 15.0f, Gdiplus::FontStyleBold, Gdiplus::UnitPoint);
        Gdiplus::StringFormat format;
        format.SetAlignment(Gdiplus::StringAlignmentCenter);
        format.SetLineAlignment(Gdiplus::StringAlignmentCenter);

        float textH = LineHeight(g, font, 30.0f);
        float textY = (bIsCredUI ? 86.0f : 66.0f) + 15.0f - textH / 2.0f;  // same centre, taller row

        if (!bLightTheme)
        {
            Gdiplus::RectF textShadowRect(0.0f, textY + 2.0f, (float)width, textH);
            g.DrawString(m_statusText, -1, &font, textShadowRect, &format, &shadowBrush);
        }

        Gdiplus::RectF textRect(0.0f, textY, (float)width, textH);
        g.DrawString(m_statusText, -1, &font, textRect, &format, &textBrush);
    }
    else if (m_state == OVERLAY_FAILED)
    {
        Gdiplus::Color dim = bLightTheme ? Gdiplus::Color(180, 100, 100, 100) : Gdiplus::Color(180, 210, 210, 210);
        Gdiplus::Pen dimPen(dim, bIsCredUI ? 3.5f : 4.0f);
        dimPen.SetStartCap(Gdiplus::LineCapRound);
        dimPen.SetEndCap(Gdiplus::LineCapRound);
        Gdiplus::SolidBrush dimBrush(dim);

        // Neutral mouth line
        g.DrawLine(&dimPen, cx - 15.0f, cy + 14.0f, cx + 15.0f, cy + 14.0f);
        // Neutral eyes
        g.FillEllipse(&dimBrush, cx - 13.0f - 3.5f, cy - 7.0f - 3.5f, 7.0f, 7.0f);
        g.FillEllipse(&dimBrush, cx + 13.0f - 3.5f, cy - 7.0f - 3.5f, 7.0f, 7.0f);

        // Status text
        if (!bIsCredUI)
        {
            DrawLockLine(g, m_statusText, BodyFont(), 12.5f, cx, 62.0f, (float)width - 24.0f,
                         Gdiplus::Color(255, 244, 244, 244));
            return;
        }
        Gdiplus::FontFamily fontFamily(L"Segoe UI");
        Gdiplus::Font font(&fontFamily, bIsCredUI ? 11.5f : 11.0f, Gdiplus::FontStyleRegular, Gdiplus::UnitPoint);
        Gdiplus::StringFormat format;
        format.SetAlignment(Gdiplus::StringAlignmentCenter);
        format.SetLineAlignment(Gdiplus::StringAlignmentCenter);

        float textH = LineHeight(g, font, 30.0f);
        float textY = (bIsCredUI ? 86.0f : 78.0f) + 15.0f - textH / 2.0f;  // same centre, taller row

        if (!bLightTheme)
        {
            Gdiplus::RectF textShadowRect(0.0f, textY + 1.5f, (float)width, textH);
            g.DrawString(m_statusText, -1, &font, textShadowRect, &format, &shadowBrush);
        }
        Gdiplus::RectF textRect(0.0f, textY, (float)width, textH);
        g.DrawString(m_statusText, -1, &font, textRect, &format, &textBrush);
    }
}
