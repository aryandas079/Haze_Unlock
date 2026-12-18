#define SECURITY_WIN32
#include "FaceCredential.h"
#include "FaceCredentialProvider.h"
#include "SecureIpc.h"
#include <security.h>
#include <wincred.h>
#include <shlwapi.h>
#include <wtsapi32.h>
#include <sddl.h>
#include <ntsecapi.h>
#include <powrprof.h>

#pragma comment(lib, "powrprof.lib")
#pragma comment(lib, "shlwapi.lib")
#pragma comment(lib, "wtsapi32.lib")
#pragma comment(lib, "secur32.lib")
#pragma comment(lib, "credui.lib")

extern HINSTANCE g_hInst;

static void LogMsg(const WCHAR* fmt, ...)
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
        fwprintf(f, L"[%02d:%02d:%02d.%03d] %s\n", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds, buf);
        fclose(f);
    }
}

static bool IsCredUIDialogOpen();
static bool IsLockScreenDesktop();
static void SimulatePinInput(LPCWSTR pszPin, bool bIsCredUI = false);
static void FastSendKey(WORD vk, bool bExtended = false);

// ---------------------------------------------------------------------------------------------
// Lock-screen state shared by every credential in this LogonUI process
// ---------------------------------------------------------------------------------------------
// LogonUI starts at lock and exits after unlock, so these reset with every lock.

static volatile LONG g_scanGeneration = 0;     // the newest face-check loop wins; older ones end
static volatile LONG g_pinEntryFailed = 0;     // a typed PIN did not unlock: never type it again
static volatile LONG g_displayWatch = 0;
static volatile LONG g_displayState = -1;      // GUID_CONSOLE_DISPLAY_STATE: 0 off, 1 on, 2 dimmed
static volatile LONG g_displayWakes = 0;       // off -> on transitions

static ULONG CALLBACK DisplayStateChanged(PVOID, ULONG type, PVOID setting)
{
    if (type != PBT_POWERSETTINGCHANGE || !setting) return 0;
    const POWERBROADCAST_SETTING* change = static_cast<const POWERBROADCAST_SETTING*>(setting);
    if (change->PowerSetting != GUID_CONSOLE_DISPLAY_STATE || change->DataLength < sizeof(DWORD)) return 0;
    LONG state = (LONG)*reinterpret_cast<const DWORD*>(change->Data);
    LONG previous = InterlockedExchange(&g_displayState, state);
    if (state == 1 && previous == 0) InterlockedIncrement(&g_displayWakes);
    return 0;
}

// Follows the display for the rest of this LogonUI: the face check rests the camera while the
// screen is off, and a wake brings the PIN page back.
static void EnsureDisplayWatch()
{
    if (InterlockedCompareExchange(&g_displayWatch, 1, 0) != 0) return;
    HMODULE pinned = nullptr;  // the callback lives in this DLL, so keep it loaded until LogonUI exits
    GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                       reinterpret_cast<LPCWSTR>(&DisplayStateChanged), &pinned);
    static DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS subscribe = { DisplayStateChanged, nullptr };
    HPOWERNOTIFY handle = nullptr;
    if (PowerSettingRegisterNotification(&GUID_CONSOLE_DISPLAY_STATE, DEVICE_NOTIFY_CALLBACK, &subscribe,
                                         reinterpret_cast<PHPOWERNOTIFY>(&handle)) != ERROR_SUCCESS)
    {
        LogMsg(L"Display notifications unavailable; the face check runs whether or not the screen is on.");
    }
}

// True while Windows reports this session locked, whichever desktop is showing: the clock page
// and the PIN page can sit on different desktops.
static bool SessionLocked()
{
    DWORD session = 0;
    if (!ProcessIdToSessionId(GetCurrentProcessId(), &session)) return false;
    LPWSTR buffer = nullptr;
    DWORD bytes = 0;
    if (!WTSQuerySessionInformationW(WTS_CURRENT_SERVER_HANDLE, session, WTSSessionInfoEx, &buffer, &bytes))
        return false;
    bool locked = false;
    if (buffer && bytes >= sizeof(WTSINFOEXW))
    {
        const WTSINFOEXW* info = reinterpret_cast<const WTSINFOEXW*>(buffer);
        locked = info->Level == 1 && info->Data.WTSInfoExLevel1.SessionFlags == WTS_SESSIONSTATE_LOCK;
    }
    WTSFreeMemory(buffer);
    return locked;
}

static bool OnLockScreen()
{
    // Polled often by waiting loops: ask Windows at most every 300 ms.
    static volatile LONGLONG checkedAt = 0;
    static volatile LONG cached = 0;
    ULONGLONG now = GetTickCount64();
    if (checkedAt && now - (ULONGLONG)checkedAt < 300) return cached != 0;
    // Windows' own session state only. The Winlogon desktop also hosts User Account Control prompts, so
    // being on it proves nothing: a face check that outlives the lock must never type into one.
    bool value = SessionLocked();
    cached = value ? 1 : 0;
    checkedAt = (LONGLONG)now;
    return value;
}

static DWORD LastInputTick()
{
    LASTINPUTINFO info = { sizeof(info) };
    return GetLastInputInfo(&info) ? info.dwTime : 0;
}

static DWORD WINAPI InputDesktopKeyThread(LPVOID lpParam)
{
    WORD vk = (WORD)(ULONG_PTR)lpParam;
    // A fresh thread can join whichever desktop is taking input right now.
    HDESK hDesk = OpenInputDesktop(0, FALSE, GENERIC_ALL);
    if (!hDesk) hDesk = OpenInputDesktop(0, FALSE, DESKTOP_READOBJECTS | DESKTOP_WRITEOBJECTS | DESKTOP_SWITCHDESKTOP);
    if (hDesk) SetThreadDesktop(hDesk);
    FastSendKey(vk, vk == VK_UP);
    if (hDesk) CloseDesktop(hDesk);
    return 0;
}

static void SendKeyToInputDesktop(WORD vk)
{
    HANDLE hThread = CreateThread(NULL, 0, InputDesktopKeyThread, (LPVOID)(ULONG_PTR)vk, 0, NULL);
    if (hThread)
    {
        WaitForSingleObject(hThread, 1000);
        CloseHandle(hThread);
    }
}

// Lifts the clock page if it is showing and waits for the PIN page. Up arrow never types a
// character, so it is safe wherever it lands.
static bool BringUpPinPage(DWORD waitMs)
{
    // Never on an unlocked session: the Winlogon desktop also shows UAC prompts.
    if (!SessionLocked()) return false;
    if (IsLockScreenDesktop()) return true;
    SendKeyToInputDesktop(VK_UP);
    ULONGLONG start = GetTickCount64();
    while (GetTickCount64() - start < waitMs)
    {
        Sleep(50);
        if (SessionLocked() && IsLockScreenDesktop())
        {
            Sleep(250);  // let the PIN box take focus
            return true;
        }
    }
    return false;
}

static LPWSTR QueryActiveSessionUserSid()
{
    DWORD sessionId = WTSGetActiveConsoleSessionId();
    if (sessionId == 0xFFFFFFFF) return nullptr;

    HANDLE hToken = NULL;
    if (WTSQueryUserToken(sessionId, &hToken))
    {
        DWORD dwSize = 0;
        GetTokenInformation(hToken, TokenUser, NULL, 0, &dwSize);
        if (dwSize > 0)
        {
            PTOKEN_USER pTokenUser = (PTOKEN_USER)malloc(dwSize);
            if (pTokenUser && GetTokenInformation(hToken, TokenUser, pTokenUser, dwSize, &dwSize))
            {
                LPWSTR pszSid = NULL;
                if (ConvertSidToStringSidW(pTokenUser->User.Sid, &pszSid))
                {
                    LPWSTR result = NULL;
                    SHStrDupW(pszSid, &result);
                    LocalFree(pszSid);
                    free(pTokenUser);
                    CloseHandle(hToken);
                    return result;
                }
            }
            if (pTokenUser) free(pTokenUser);
        }
        CloseHandle(hToken);
    }
    return nullptr;
}

static HRESULT PackLogonCredentials(
    LPCWSTR pszDomain,
    LPCWSTR pszUsername,
    LPCWSTR pszPassword,
    ULONG* pulAuthPackage,
    BYTE** ppbSerialization,
    DWORD* pcbSerialization)
{
    if (!pulAuthPackage || !ppbSerialization || !pcbSerialization)
        return E_POINTER;

    *pulAuthPackage = 0;
    *ppbSerialization = NULL;
    *pcbSerialization = 0;

    HANDLE hLsa = NULL;
    NTSTATUS status = LsaConnectUntrusted(&hLsa);
    if (status != 0)
    {
        LogMsg(L"LsaConnectUntrusted failed: 0x%08X", status);
        return E_FAIL;
    }

    LSA_STRING pkgName;
    pkgName.Buffer = (PCHAR)NEGOSSP_NAME_A;
    pkgName.Length = (USHORT)strlen(NEGOSSP_NAME_A);
    pkgName.MaximumLength = pkgName.Length + 1;

    status = LsaLookupAuthenticationPackage(hLsa, &pkgName, pulAuthPackage);
    LsaDeregisterLogonProcess(hLsa);
    if (status != 0)
    {
        LogMsg(L"LsaLookupAuthenticationPackage (Negotiate) failed: 0x%08X", status);
        return E_FAIL;
    }

    WCHAR szFullUser[512] = {0};
    WCHAR computerName[MAX_COMPUTERNAME_LENGTH + 1] = {0};
    DWORD cchComp = ARRAYSIZE(computerName);
    GetComputerNameW(computerName, &cchComp);

    if (wcsstr(pszUsername, L"@") != NULL)
    {
        // Email / Microsoft Account format (e.g. aryandas079@outlook.com)
        StringCchCopyW(szFullUser, ARRAYSIZE(szFullUser), pszUsername);
    }
    else if (pszDomain && wcslen(pszDomain) > 0 &&
             _wcsicmp(pszDomain, L".") != 0 &&
             _wcsicmp(pszDomain, computerName) != 0)
    {
        // Actual domain (not local computer name)
        StringCchPrintfW(szFullUser, ARRAYSIZE(szFullUser), L"%s\\%s", pszDomain, pszUsername);
    }
    else
    {
        // Local username without domain prefix
        StringCchCopyW(szFullUser, ARRAYSIZE(szFullUser), pszUsername);
    }

    DWORD cbBuffer = 0;
    CredPackAuthenticationBufferW(0, szFullUser, (LPWSTR)pszPassword, NULL, &cbBuffer);
    if (cbBuffer == 0)
    {
        DWORD err = GetLastError();
        LogMsg(L"CredPackAuthenticationBufferW query size failed: %d", err);
        return HRESULT_FROM_WIN32(err);
    }

    BYTE* pBuffer = (BYTE*)CoTaskMemAlloc(cbBuffer);
    if (!pBuffer)
    {
        return E_OUTOFMEMORY;
    }

    if (!CredPackAuthenticationBufferW(0, szFullUser, (LPWSTR)pszPassword, pBuffer, &cbBuffer))
    {
        DWORD err = GetLastError();
        LogMsg(L"CredPackAuthenticationBufferW pack failed: %d", err);
        CoTaskMemFree(pBuffer);
        return HRESULT_FROM_WIN32(err);
    }

    *ppbSerialization = pBuffer;
    *pcbSerialization = cbBuffer;
    LogMsg(L"Credentials packed successfully with CredPackAuthenticationBufferW for %s (pkg: %d, size: %d)", szFullUser, *pulAuthPackage, cbBuffer);
    return S_OK;
}

FaceCredential::FaceCredential() :
    m_cRef(1),
    m_cpus(CPUS_INVALID),
    m_pProvider(nullptr),
    m_pEvents(nullptr),
    m_pszUserSid(nullptr),
    m_bVerified(FALSE),
    m_hasPassword(FALSE),
    m_hThread(nullptr),
    m_bStopThread(FALSE),
    m_clockWatchStarted(FALSE)
{
    InitializeCriticalSection(&m_cs);
    StringCchCopyW(m_username, ARRAYSIZE(m_username), L"Aryan");
    StringCchCopyW(m_domain, ARRAYSIZE(m_domain), L"");
    StringCchCopyW(m_password, ARRAYSIZE(m_password), L"");
    StringCchCopyW(m_pin, ARRAYSIZE(m_pin), L"");
    StringCchCopyW(m_statusText, ARRAYSIZE(m_statusText), L"Scanning face");
    LogMsg(L"FaceCredential constructor called");
}

FaceCredential::~FaceCredential()
{
    LogMsg(L"FaceCredential destructor called");
    m_bStopThread = TRUE;
    m_overlay.Hide();
    // The face-check thread holds a reference, so it has already finished by now.
    if (m_hThread)
    {
        if (GetThreadId(m_hThread) != GetCurrentThreadId()) WaitForSingleObject(m_hThread, 1000);
        CloseHandle(m_hThread);
        m_hThread = nullptr;
    }
    if (m_pszUserSid)
    {
        CoTaskMemFree(m_pszUserSid);
        m_pszUserSid = nullptr;
    }
    if (m_pEvents)
    {
        m_pEvents->Release();
        m_pEvents = nullptr;
    }
    DeleteCriticalSection(&m_cs);
}

void FaceCredential::Initialize(CREDENTIAL_PROVIDER_USAGE_SCENARIO cpus, FaceCredentialProvider* pProvider, LPCWSTR pszUserSid)
{
    m_cpus = cpus;
    m_pProvider = pProvider;
    // Unlock: the account is the one that owns the locked console session, not merely the first
    // tile in the user array. Other screens fall back to the tile LogonUI gave us.
    if (cpus == CPUS_UNLOCK_WORKSTATION || cpus == CPUS_CREDUI)
    {
        m_pszUserSid = QueryActiveSessionUserSid();
    }
    if (!m_pszUserSid && pszUserSid)
    {
        SHStrDupW(pszUserSid, &m_pszUserSid);
    }
    if (!m_pszUserSid)
    {
        m_pszUserSid = QueryActiveSessionUserSid();
    }
    LogMsg(L"Initialize: scenario=%d, user SID %s", cpus, m_pszUserSid ? L"resolved" : L"unavailable");

    LogMsg(L"Initialize: starting Windows Hello verification and animation from the very beginning!");
    StartVerification();
}

HRESULT FaceCredential::QueryInterface(REFIID riid, void** ppv)
{
    if (!ppv) return E_POINTER;

    if (riid == IID_IUnknown || riid == IID_ICredentialProviderCredential)
    {
        *ppv = static_cast<ICredentialProviderCredential*>(this);
    }
    else if (riid == IID_ICredentialProviderCredential2)
    {
        *ppv = static_cast<ICredentialProviderCredential2*>(this);
    }
    else if (riid == IID_ICredentialProviderCredential3)
    {
        *ppv = static_cast<ICredentialProviderCredential3*>(this);
    }
    else
    {
        *ppv = nullptr;
        return E_NOINTERFACE;
    }

    AddRef();
    return S_OK;
}

ULONG FaceCredential::AddRef()
{
    return InterlockedIncrement(&m_cRef);
}

ULONG FaceCredential::Release()
{
    long cRef = InterlockedDecrement(&m_cRef);
    if (cRef == 0)
    {
        delete this;
    }
    return cRef;
}

HRESULT FaceCredential::Advise(ICredentialProviderCredentialEvents* pcpce)
{
    LogMsg(L"FaceCredential::Advise called");
    EnterCriticalSection(&m_cs);
    if (m_pEvents)
    {
        m_pEvents->Release();
    }
    m_pEvents = pcpce;
    if (m_pEvents)
    {
        m_pEvents->AddRef();
    }
    LeaveCriticalSection(&m_cs);

    StartVerification();
    return S_OK;
}

HRESULT FaceCredential::UnAdvise()
{
    LogMsg(L"FaceCredential::UnAdvise called");
    EnterCriticalSection(&m_cs);
    // On the lock screen the face check carries on while the PC stays locked (LogonUI releases
    // its sign-in providers whenever it returns to the clock page). Credential dialogs stop here.
    m_bStopThread = TRUE;
    m_bVerified = FALSE;
    m_overlay.Hide();
    if (m_pEvents)
    {
        m_pEvents->Release();
        m_pEvents = nullptr;
    }
    LeaveCriticalSection(&m_cs);
    return S_OK;
}

void FaceCredential::StartVerification()
{
    EnterCriticalSection(&m_cs);
    m_bVerified = FALSE;
    m_bStopThread = FALSE;

    if (m_hThread)
    {
        DWORD exitCode = 0;
        if (GetExitCodeThread(m_hThread, &exitCode) && exitCode != STILL_ACTIVE)
        {
            CloseHandle(m_hThread);
            m_hThread = nullptr;
        }
    }

    if (m_cpus != CPUS_CREDUI) EnsureDisplayWatch();

    if (!m_hThread)
    {
        LogMsg(L"Starting verification thread (scenario=%d)...", m_cpus);
        m_overlay.Show(m_username, (int)m_cpus);
        // The thread keeps this credential and the DLL alive until it returns, so it can outlive
        // LogonUI's own references while the PC stays locked.
        HMODULE self = nullptr;
        GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
                           reinterpret_cast<LPCWSTR>(&FaceCredential::VerificationThread), &self);
        AddRef();
        LONG generation = InterlockedIncrement(&g_scanGeneration);
        void** params = new void*[3]{ this, self, (void*)(LONG_PTR)generation };
        m_hThread = CreateThread(NULL, 0, VerificationThread, params, 0, NULL);
        if (!m_hThread)
        {
            delete[] params;
            if (self) FreeLibrary(self);
            Release();
        }
    }
    else
    {
        LogMsg(L"StartVerification: thread already active, re-arming overlay...");
        m_overlay.Show(m_username, (int)m_cpus);
    }

    // Lock and sign-in screens only: credential dialogs have no clock page.
    if (m_cpus != CPUS_CREDUI && m_pszUserSid && !m_clockWatchStarted)
    {
        // The watcher holds a reference to this credential and to the DLL until it returns.
        HMODULE self = nullptr;
        GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
                           reinterpret_cast<LPCWSTR>(&FaceCredential::ClockPageThread), &self);
        AddRef();
        void** params = new void*[2]{ this, self };
        HANDLE hWatch = CreateThread(NULL, 0, ClockPageThread, params, 0, NULL);
        if (hWatch)
        {
            m_clockWatchStarted = TRUE;
            CloseHandle(hWatch);
        }
        else
        {
            delete[] params;
            if (self) FreeLibrary(self);
            Release();
        }
    }
    LeaveCriticalSection(&m_cs);
}

DWORD WINAPI FaceCredential::VerificationThread(LPVOID lpParam)
{
    void** params = static_cast<void**>(lpParam);
    FaceCredential* pThis = static_cast<FaceCredential*>(params[0]);
    HMODULE self = static_cast<HMODULE>(params[1]);
    LONG generation = (LONG)(LONG_PTR)params[2];
    delete[] params;
    HDESK hInputDesk = OpenInputDesktop(0, FALSE, GENERIC_ALL);
    if (!hInputDesk)
    {
        hInputDesk = OpenInputDesktop(0, FALSE, DESKTOP_READOBJECTS | DESKTOP_WRITEOBJECTS | DESKTOP_SWITCHDESKTOP);
    }
    if (hInputDesk)
    {
        SetThreadDesktop(hInputDesk);
    }
    pThis->DoVerification(generation);
    if (hInputDesk)
    {
        CloseDesktop(hInputDesk);
    }
    EnterCriticalSection(&pThis->m_cs);
    if (pThis->m_hThread && GetThreadId(pThis->m_hThread) == GetCurrentThreadId())
    {
        CloseHandle(pThis->m_hThread);
        pThis->m_hThread = nullptr;
    }
    LeaveCriticalSection(&pThis->m_cs);
    pThis->Release();
    if (self) FreeLibraryAndExitThread(self, 0);
    return 0;
}

// Whether this face-check loop should keep going.
bool FaceCredential::KeepScanning(LONG generation, bool credUI)
{
    if (generation != g_scanGeneration) return false;  // a newer sign-in screen took over
    if (m_bStopThread) return !credUI && OnLockScreen();
    return true;
}

void FaceCredential::DetachProvider()
{
    EnterCriticalSection(&m_cs);
    m_pProvider = nullptr;
    LeaveCriticalSection(&m_cs);
}

static HBITMAP CreatePARGBDIB(int width, int height, void** ppvBits)
{
    BITMAPV5HEADER bi = {0};
    bi.bV5Size = sizeof(BITMAPV5HEADER);
    bi.bV5Width = width;
    bi.bV5Height = height; // Bottom-up standard DIB (positive height)
    bi.bV5Planes = 1;
    bi.bV5BitCount = 32;
    bi.bV5Compression = BI_BITFIELDS;
    bi.bV5RedMask   = 0x00FF0000;
    bi.bV5GreenMask = 0x0000FF00;
    bi.bV5BlueMask  = 0x000000FF;
    bi.bV5AlphaMask = 0xFF000000;

    HDC hdc = GetDC(NULL);
    HBITMAP hBitmap = CreateDIBSection(hdc, (BITMAPINFO*)&bi, DIB_RGB_COLORS, ppvBits, NULL, 0);
    ReleaseDC(NULL, hdc);
    return hBitmap;
}

static HRESULT GetAssetBitmapBuffer(LPCWSTR filename, DWORD* pImageBufferSize, BYTE** ppImageBuffer)
{
    if (!pImageBufferSize || !ppImageBuffer) return E_POINTER;
    *pImageBufferSize = 0;
    *ppImageBuffer = nullptr;

    const int iconSize = 96;
    WCHAR pngName[64];
    StringCchCopyW(pngName, ARRAYSIZE(pngName), filename);
    WCHAR* dot = wcsrchr(pngName, L'.');
    if (dot) StringCchCopyW(dot, 5, L".png");

    WCHAR assetPath[MAX_PATH] = {0};
    GetModuleFileNameW(g_hInst, assetPath, ARRAYSIZE(assetPath));
    PathRemoveFileSpecW(assetPath);
    PathAppendW(assetPath, L"..\\assets");
    PathAppendW(assetPath, pngName);

    LogMsg(L"GetAssetBitmapBuffer: loading %s", assetPath);

    Gdiplus::Bitmap* pBmp = Gdiplus::Bitmap::FromFile(assetPath);
    if (!pBmp || pBmp->GetLastStatus() != Gdiplus::Ok)
    {
        if (pBmp) delete pBmp;
        PathRemoveFileSpecW(assetPath);
        PathAppendW(assetPath, filename);
        pBmp = Gdiplus::Bitmap::FromFile(assetPath);
    }

    int w = iconSize;
    int h = iconSize;
    Gdiplus::Bitmap* pTargetBmp = nullptr;

    if (pBmp && pBmp->GetLastStatus() == Gdiplus::Ok)
    {
        w = pBmp->GetWidth();
        h = pBmp->GetHeight();
        pTargetBmp = pBmp;
    }
    else
    {
        pTargetBmp = new Gdiplus::Bitmap(w, h, PixelFormat32bppPARGB);
        Gdiplus::Graphics g(pTargetBmp);
        g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        g.Clear(Gdiplus::Color(0, 0, 0, 0));

        Gdiplus::Color white(255, 255, 255, 255);
        Gdiplus::SolidBrush whiteBrush(white);
        Gdiplus::Pen whitePen(white, 6.0f);
        whitePen.SetStartCap(Gdiplus::LineCapRound);
        whitePen.SetEndCap(Gdiplus::LineCapRound);

        g.DrawArc(&whitePen, 18.0f, 16.0f, 60.0f, 60.0f, 25.0f, 130.0f);
        g.FillEllipse(&whiteBrush, 32.0f, 34.0f, 10.0f, 10.0f);
        if (wcsstr(filename, L"wink"))
            g.DrawLine(&whitePen, 54.0f, 39.0f, 68.0f, 39.0f);
        else
            g.FillEllipse(&whiteBrush, 54.0f, 34.0f, 10.0f, 10.0f);
    }

    DWORD dwBmpSize = w * h * 4;
    DWORD dwcbFullSize = sizeof(BITMAPV5HEADER) + dwBmpSize;
    BYTE* pBuffer = (BYTE*)CoTaskMemAlloc(dwcbFullSize);
    if (!pBuffer)
    {
        if (pTargetBmp) delete pTargetBmp;
        return E_OUTOFMEMORY;
    }

    ZeroMemory(pBuffer, dwcbFullSize);
    BITMAPV5HEADER* pBmi = (BITMAPV5HEADER*)pBuffer;
    pBmi->bV5Size = sizeof(BITMAPV5HEADER);
    pBmi->bV5Width = w;
    pBmi->bV5Height = h; // Bottom-up standard DIB
    pBmi->bV5Planes = 1;
    pBmi->bV5BitCount = 32;
    pBmi->bV5Compression = BI_BITFIELDS;
    pBmi->bV5RedMask   = 0x00FF0000;
    pBmi->bV5GreenMask = 0x0000FF00;
    pBmi->bV5BlueMask  = 0x000000FF;
    pBmi->bV5AlphaMask = 0xFF000000;

    BYTE* pDstPixels = pBuffer + sizeof(BITMAPV5HEADER);
    Gdiplus::BitmapData bmpData;
    Gdiplus::Rect rect(0, 0, w, h);

    if (pTargetBmp->LockBits(&rect, Gdiplus::ImageLockModeRead, PixelFormat32bppPARGB, &bmpData) == Gdiplus::Ok)
    {
        for (int y = 0; y < h; y++)
        {
            BYTE* pSrcRow = (BYTE*)bmpData.Scan0 + (y * bmpData.Stride);
            BYTE* pDstRow = pDstPixels + ((h - 1 - y) * (w * 4));
            memcpy(pDstRow, pSrcRow, w * 4);
        }
        pTargetBmp->UnlockBits(&bmpData);
    }

    delete pTargetBmp;

    *pImageBufferSize = dwcbFullSize;
    *ppImageBuffer = pBuffer;
    LogMsg(L"GetAssetBitmapBuffer: successfully created %dx%d PARGB buffer (%d bytes)", w, h, dwcbFullSize);
    return S_OK;
}

static HBITMAP LoadAssetBitmap(LPCWSTR filename)
{
    const int iconSize = 128;
    WCHAR pngName[64];
    StringCchCopyW(pngName, ARRAYSIZE(pngName), filename);
    WCHAR* dot = wcsrchr(pngName, L'.');
    if (dot) StringCchCopyW(dot, 5, L".png");

    WCHAR assetPath[MAX_PATH] = {0};
    GetModuleFileNameW(g_hInst, assetPath, ARRAYSIZE(assetPath));
    PathRemoveFileSpecW(assetPath);
    PathAppendW(assetPath, L"..\\assets");
    PathAppendW(assetPath, pngName);

    LogMsg(L"LoadAssetBitmap: attempting to load %s", assetPath);

    Gdiplus::Bitmap* pBmp = Gdiplus::Bitmap::FromFile(assetPath);
    if (!pBmp || pBmp->GetLastStatus() != Gdiplus::Ok)
    {
        if (pBmp) delete pBmp;
        PathRemoveFileSpecW(assetPath);
        PathAppendW(assetPath, filename);
        pBmp = Gdiplus::Bitmap::FromFile(assetPath);
    }

    if (pBmp && pBmp->GetLastStatus() == Gdiplus::Ok)
    {
        int w = pBmp->GetWidth();
        int h = pBmp->GetHeight();
        void* pBits = NULL;
        HBITMAP hDIB = CreatePARGBDIB(w, h, &pBits);
        if (hDIB && pBits)
        {
            Gdiplus::BitmapData bmpData;
            Gdiplus::Rect rect(0, 0, w, h);
            if (pBmp->LockBits(&rect, Gdiplus::ImageLockModeRead, PixelFormat32bppPARGB, &bmpData) == Gdiplus::Ok)
            {
                // Bottom-up DIB row copy
                for (int y = 0; y < h; y++)
                {
                    BYTE* pSrcRow = (BYTE*)bmpData.Scan0 + (y * bmpData.Stride);
                    BYTE* pDstRow = (BYTE*)pBits + ((h - 1 - y) * (w * 4));
                    memcpy(pDstRow, pSrcRow, w * 4);
                }
                pBmp->UnlockBits(&bmpData);
                delete pBmp;
                LogMsg(L"LoadAssetBitmap: successfully loaded 32-bit PARGB transparent bitmap: %s", pngName);
                return hDIB;
            }
            DeleteObject(hDIB);
        }
        delete pBmp;
    }

    // Fallback: draw pixel-perfect 100% transparent Windows Hello face in memory
    LogMsg(L"LoadAssetBitmap: drawing vector transparent icon in memory as fallback...");
    Gdiplus::Bitmap memBmp(iconSize, iconSize, PixelFormat32bppPARGB);
    {
        Gdiplus::Graphics g(&memBmp);
        g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        g.Clear(Gdiplus::Color(0, 0, 0, 0)); // 100% transparent background

        Gdiplus::Color white(255, 255, 255, 255);
        Gdiplus::SolidBrush whiteBrush(white);
        Gdiplus::Pen whitePen(white, 7.5f);
        whitePen.SetStartCap(Gdiplus::LineCapRound);
        whitePen.SetEndCap(Gdiplus::LineCapRound);

        // Smile arc
        g.DrawArc(&whitePen, 22.0f, 20.0f, 84.0f, 84.0f, 25.0f, 130.0f);

        // Left eye
        g.FillEllipse(&whiteBrush, 40.0f, 44.0f, 14.0f, 14.0f);

        // Right eye: wink line or open eye
        if (wcsstr(filename, L"wink"))
        {
            g.DrawLine(&whitePen, 72.0f, 51.0f, 90.0f, 51.0f);
        }
        else
        {
            g.FillEllipse(&whiteBrush, 74.0f, 44.0f, 14.0f, 14.0f);
        }
    }

    void* pBits = NULL;
    HBITMAP hDIB = CreatePARGBDIB(iconSize, iconSize, &pBits);
    if (hDIB && pBits)
    {
        Gdiplus::BitmapData bmpData;
        Gdiplus::Rect rect(0, 0, iconSize, iconSize);
        if (memBmp.LockBits(&rect, Gdiplus::ImageLockModeRead, PixelFormat32bppPARGB, &bmpData) == Gdiplus::Ok)
        {
            for (int y = 0; y < iconSize; y++)
            {
                BYTE* pSrcRow = (BYTE*)bmpData.Scan0 + (y * bmpData.Stride);
                BYTE* pDstRow = (BYTE*)pBits + ((iconSize - 1 - y) * (iconSize * 4));
                memcpy(pDstRow, pSrcRow, iconSize * 4);
            }
            memBmp.UnlockBits(&bmpData);
            LogMsg(L"LoadAssetBitmap: in-memory transparent vector bitmap ready.");
            return hDIB;
        }
        DeleteObject(hDIB);
    }

    return NULL;
}

static void FastSendKey(WORD vk, bool bExtended)
{
    BYTE scan = (BYTE)MapVirtualKeyW(vk, MAPVK_VK_TO_VSC);
    DWORD flags = bExtended ? KEYEVENTF_EXTENDEDKEY : 0;
    keybd_event((BYTE)vk, scan, flags, 0);
    Sleep(2);
    keybd_event((BYTE)vk, scan, flags | KEYEVENTF_KEYUP, 0);
    Sleep(2);
}

static void FastSendChar(WCHAR ch)
{
    SHORT vkState = VkKeyScanW(ch);
    if (vkState != -1)
    {
        BYTE vk = LOBYTE(vkState);
        BYTE shiftState = HIBYTE(vkState);
        bool bShift = (shiftState & 1) != 0;
        BYTE scan = (BYTE)MapVirtualKeyW(vk, MAPVK_VK_TO_VSC);

        if (bShift)
        {
            keybd_event(VK_SHIFT, (BYTE)MapVirtualKeyW(VK_SHIFT, MAPVK_VK_TO_VSC), 0, 0);
        }
        keybd_event(vk, scan, 0, 0);
        keybd_event(vk, scan, KEYEVENTF_KEYUP, 0);
        if (bShift)
        {
            keybd_event(VK_SHIFT, (BYTE)MapVirtualKeyW(VK_SHIFT, MAPVK_VK_TO_VSC), KEYEVENTF_KEYUP, 0);
        }
    }
    else
    {
        keybd_event(0, (BYTE)(ch & 0xFF), KEYEVENTF_UNICODE, 0);
        keybd_event(0, (BYTE)(ch & 0xFF), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0);
    }
}

static void ClearPinField()
{
    BYTE controlScan = (BYTE)MapVirtualKeyW(VK_CONTROL, MAPVK_VK_TO_VSC);
    keybd_event(VK_CONTROL, controlScan, 0, 0);
    FastSendKey('A');
    keybd_event(VK_CONTROL, controlScan, KEYEVENTF_KEYUP, 0);
    FastSendKey(VK_BACK);

    for (int i = 0; i < 10; i++)
    {
        FastSendKey(VK_BACK);
    }
}

static bool SendPinAtomically(LPCWSTR pin)
{
    if (!pin) return false;

    size_t length = wcslen(pin);
    if (length == 0 || length > 120) return false;

    INPUT inputs[243] = {};
    UINT count = 0;
    for (size_t i = 0; i < length; i++)
    {
        inputs[count].type = INPUT_KEYBOARD;
        inputs[count].ki.wVk = 0;
        inputs[count].ki.wScan = pin[i];
        inputs[count].ki.dwFlags = KEYEVENTF_UNICODE;
        count++;

        inputs[count].type = INPUT_KEYBOARD;
        inputs[count].ki.wVk = 0;
        inputs[count].ki.wScan = pin[i];
        inputs[count].ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP;
        count++;
    }

    inputs[count].type = INPUT_KEYBOARD;
    inputs[count].ki.wVk = VK_RETURN;
    inputs[count].ki.wScan = (WORD)MapVirtualKeyW(VK_RETURN, MAPVK_VK_TO_VSC);
    count++;

    UINT sent = SendInput(count, inputs, sizeof(INPUT));
    if (sent != count)
    {
        LogMsg(L"SendPinAtomically: only sent %u of %u input events (err=%lu)", sent, count, GetLastError());
        return false;
    }

    return true;
}

static bool IsLockScreenDesktop()
{
    HDESK hInput = OpenInputDesktop(0, FALSE, DESKTOP_READOBJECTS);
    if (!hInput) return false;
    WCHAR deskName[64] = {0};
    DWORD needed = 0;
    BOOL ok = GetUserObjectInformationW(hInput, UOI_NAME, deskName, sizeof(deskName), &needed);
    CloseDesktop(hInput);
    if (ok && _wcsicmp(deskName, L"Winlogon") == 0)
    {
        return true;
    }
    return false;
}

static bool IsCredUIDialogOpen()
{
    HWND hwndDlg = FindWindowW(L"Credential Dialog Xaml Host", L"Windows Security");
    if (!hwndDlg) hwndDlg = FindWindowW(NULL, L"Windows Security");
    if (!hwndDlg) hwndDlg = FindWindowW(L"Credential Dialog Xaml Host", NULL);
    if (hwndDlg && IsWindowVisible(hwndDlg))
    {
        RECT rc = {0};
        GetWindowRect(hwndDlg, &rc);
        int w = rc.right - rc.left;
        int h = rc.bottom - rc.top;
        if (w < 1000 && h < 800 && w > 100 && h > 100)
        {
            return true;
        }
    }
    return false;
}

struct PinSimParams
{
    WCHAR pin[128];
    bool bIsCredUI;
};

static DWORD WINAPI PinSimulationThread(LPVOID lpParam)
{
    PinSimParams* params = (PinSimParams*)lpParam;
    if (!params) return 0;

    LogMsg(L"PinSimulationThread: started for %d characters (bIsCredUI=%d)...", (int)wcslen(params->pin), params->bIsCredUI);

    HDESK hInputDesk = NULL;
    if (!params->bIsCredUI)
    {
        // On a pristine thread with no message queue or windows, attach to the active input desktop
        hInputDesk = OpenInputDesktop(0, FALSE, GENERIC_ALL);
        if (!hInputDesk)
        {
            hInputDesk = OpenInputDesktop(0, FALSE, DESKTOP_READOBJECTS | DESKTOP_WRITEOBJECTS | DESKTOP_SWITCHDESKTOP | DESKTOP_HOOKCONTROL);
        }
        if (!hInputDesk)
        {
            hInputDesk = OpenDesktopW(L"Winlogon", 0, FALSE, GENERIC_ALL);
        }
        if (hInputDesk)
        {
            BOOL bSet = SetThreadDesktop(hInputDesk);
            LogMsg(L"PinSimulationThread: SetThreadDesktop result=%d, err=%lu, hDesk=%p", bSet, GetLastError(), hInputDesk);
        }
        else
        {
            LogMsg(L"PinSimulationThread: OpenInputDesktop failed, err=%lu", GetLastError());
        }
    }

    if (params->bIsCredUI)
    {
        // CredUI scenario: short smooth delay so the welcome smile renders before typing PIN (<0.5s total unlock)
        LogMsg(L"PinSimulationThread: swift CredUI PIN submission...");
        Sleep(120);

        // Ensure CredUI dialog window has focus
        HWND hwndDlg = FindWindowW(L"Credential Dialog Xaml Host", L"Windows Security");
        if (!hwndDlg) hwndDlg = FindWindowW(NULL, L"Windows Security");
        if (!hwndDlg) hwndDlg = FindWindowW(L"Credential Dialog Xaml Host", NULL);
        if (!hwndDlg || !IsWindowVisible(hwndDlg))
        {
            LogMsg(L"PinSimulationThread: CredUI dialog closed before typing.");
            delete params;
            return 0;
        }

        SetForegroundWindow(hwndDlg);
        Sleep(20);
    }
    else
    {
        // Lock screen scenario: the lock screen curtain is lifted cleanly by the service with VK_UP,
        // so NO space or dot was typed into the PIN box. The field is clean and focused.
        LogMsg(L"PinSimulationThread: preparing clean lock-screen PIN field...");
        for (int i = 0; i < 4; i++)
        {
            FastSendKey(VK_BACK);
        }
        Sleep(20);
    }

    // Step 2: Type the complete PIN once with a rapid, crisp cadence.
    LogMsg(L"PinSimulationThread: typing %d characters swiftly...", (int)wcslen(params->pin));
    for (size_t i = 0; i < wcslen(params->pin); i++)
    {
        WCHAR ch = params->pin[i];
        if (ch >= L'0' && ch <= L'9')
        {
            WORD vk = (WORD)('0' + (ch - L'0'));
            BYTE scan = (BYTE)MapVirtualKeyW(vk, MAPVK_VK_TO_VSC);
            keybd_event((BYTE)vk, scan, 0, 0);
            Sleep(8);
            keybd_event((BYTE)vk, scan, KEYEVENTF_KEYUP, 0);
            Sleep(8);
        }
        else
        {
            FastSendChar(ch);
            Sleep(10);
        }
    }

    Sleep(30);
    BYTE enterScan = (BYTE)MapVirtualKeyW(VK_RETURN, MAPVK_VK_TO_VSC);
    keybd_event(VK_RETURN, enterScan, 0, 0);
    Sleep(10);
    keybd_event(VK_RETURN, enterScan, KEYEVENTF_KEYUP, 0);
    LogMsg(L"PinSimulationThread: credentials entered and submitted.");

    if (hInputDesk)
    {
        CloseDesktop(hInputDesk);
    }

    delete params;
    return 0;
}

static void SimulatePinInput(LPCWSTR pszPin, bool bIsCredUI)
{
    if (!pszPin || wcslen(pszPin) == 0) return;

    LogMsg(L"SimulatePinInput: spawning dedicated worker thread for %d characters (bIsCredUI=%d)...", (int)wcslen(pszPin), bIsCredUI);
    PinSimParams* params = new PinSimParams();
    StringCchCopyW(params->pin, ARRAYSIZE(params->pin), pszPin);
    params->bIsCredUI = bIsCredUI;

    HANDLE hThread = CreateThread(NULL, 0, PinSimulationThread, params, 0, NULL);
    if (hThread)
    {
        WaitForSingleObject(hThread, 3500);
        CloseHandle(hThread);
    }
}

static const WCHAR* kPipeName = L"\\\\.\\pipe\\HazeUnlockPipe";

// The face service runs per user (started at sign-in by the Haze Unlock app). LogonUI never
// launches it: starting a Python interpreter as SYSTEM from a user-writable folder would let
// any local user run code as SYSTEM.
static bool FaceServiceAvailable(DWORD waitMs)
{
    return WaitNamedPipeW(kPipeName, waitMs) != FALSE;
}

static const char* ScenarioName(CREDENTIAL_PROVIDER_USAGE_SCENARIO cpus)
{
    if (cpus == CPUS_CREDUI) return "credui";
    if (cpus == CPUS_LOGON) return "logon";
    return "unlock";
}

// One overlapped read or write that gives up at the deadline or when the credential stops.
static bool PipeIo(HANDLE hPipe, bool write, void* buffer, DWORD cb, DWORD* done, ULONGLONG deadline,
                   const volatile BOOL* stop, DWORD* error)
{
    *done = 0;
    *error = ERROR_SUCCESS;
    OVERLAPPED ov = {0};
    ov.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!ov.hEvent) { *error = GetLastError(); return false; }
    BOOL ok = write ? WriteFile(hPipe, buffer, cb, NULL, &ov) : ReadFile(hPipe, buffer, cb, NULL, &ov);
    DWORD err = ok ? ERROR_SUCCESS : GetLastError();
    if (!ok && err != ERROR_IO_PENDING)
    {
        CloseHandle(ov.hEvent);
        *error = err;
        return false;
    }
    while (!ok)
    {
        if (*stop || GetTickCount64() >= deadline)
        {
            CancelIoEx(hPipe, &ov);
            GetOverlappedResult(hPipe, &ov, done, TRUE);
            CloseHandle(ov.hEvent);
            *error = ERROR_OPERATION_ABORTED;
            return false;
        }
        if (WaitForSingleObject(ov.hEvent, 100) == WAIT_OBJECT_0) break;
    }
    BOOL result = GetOverlappedResult(hPipe, &ov, done, FALSE);
    *error = result ? ERROR_SUCCESS : GetLastError();  // ERROR_MORE_DATA: oversized message
    CloseHandle(ov.hEvent);
    return result != FALSE;
}

FaceCredential::VerifyOutcome FaceCredential::RequestVerification(VerifyReply* reply)
{
    ZeroMemory(reply, sizeof(*reply));
    if (!m_pszUserSid) return VO_ERROR;

    HANDLE hPipe = INVALID_HANDLE_VALUE;
    for (int retry = 0; !m_bStopThread && retry < 10; retry++)
    {
        hPipe = CreateFileW(kPipeName, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING,
                            FILE_FLAG_OVERLAPPED | SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, NULL);
        if (hPipe != INVALID_HANDLE_VALUE) break;
        if (GetLastError() == ERROR_PIPE_BUSY) WaitNamedPipeW(kPipeName, 300);
        else Sleep(80);
    }
    if (hPipe == INVALID_HANDLE_VALUE) return VO_UNAVAILABLE;

    DWORD mode = PIPE_READMODE_MESSAGE;
    if (!SetNamedPipeHandleState(hPipe, &mode, NULL, NULL) || !HazeIpc::VerifyPipeServer(hPipe, m_pszUserSid))
    {
        LogMsg(L"RequestVerification: pipe server is not the signed-in user's face service; ignoring it.");
        CloseHandle(hPipe);
        return VO_ERROR;
    }

    char nonce[33] = {0};
    char request[512] = {0};
    if (!HazeIpc::GenerateNonce(nonce) ||
        !HazeIpc::BuildVerifyRequest(nonce, m_pszUserSid, ScenarioName(m_cpus), request, sizeof(request)))
    {
        CloseHandle(hPipe);
        return VO_ERROR;
    }

    // Generous upper bound: one attempt (3.5 s) plus a challenge extension (5 s) plus camera start.
    ULONGLONG deadline = GetTickCount64() + 20000;
    DWORD done = 0, err = 0;
    if (!PipeIo(hPipe, true, request, (DWORD)strlen(request), &done, deadline, &m_bStopThread, &err) ||
        done != strlen(request))
    {
        CloseHandle(hPipe);
        return VO_UNAVAILABLE;
    }

    VerifyOutcome outcome = VO_ERROR;
    char buffer[HazeIpc::kMaxMessage + 1];
    while (!m_bStopThread)
    {
        ZeroMemory(buffer, sizeof(buffer));
        if (!PipeIo(hPipe, false, buffer, HazeIpc::kMaxMessage, &done, deadline, &m_bStopThread, &err) || done == 0)
        {
            LogMsg(L"RequestVerification: read ended (err=%lu).", err);
            outcome = err == ERROR_OPERATION_ABORTED ? VO_ERROR : VO_UNAVAILABLE;
            break;
        }
        buffer[done] = '\0';
        HazeIpc::ReplyKind kind = HazeIpc::Classify(buffer, nonce);
        if (kind == HazeIpc::REPLY_PROGRESS)
        {
            m_overlay.ResumeScanning();  // the camera is on: show the eye, not an old message
            WCHAR text[160] = {0};
            bool low = false;
            if (HazeIpc::JsonGetBool(buffer, "low_light", &low)) m_overlay.SetLowLight(low);
            bool fill = false;
            if (m_cpus != CPUS_CREDUI && HazeIpc::JsonGetBool(buffer, "fill_light", &fill)) m_overlay.SetFillLight(fill);
            if (HazeIpc::JsonGetString(buffer, "prompt", text, ARRAYSIZE(text)))
                m_overlay.SetPrompt(text);
            else if (HazeIpc::JsonGetString(buffer, "status", text, ARRAYSIZE(text)))
                m_overlay.SetPrompt(text);
            continue;
        }
        if (kind != HazeIpc::REPLY_RESULT)
        {
            LogMsg(L"RequestVerification: malformed or unbound reply rejected.");
            outcome = VO_ERROR;
            break;
        }

        char status[24] = {0};
        HazeIpc::JsonGetAscii(buffer, "status", status, sizeof(status));
        HazeIpc::JsonGetString(buffer, "status_text", reply->statusText, ARRAYSIZE(reply->statusText));
        HazeIpc::JsonGetBool(buffer, "low_light", &reply->lowLight);
        HazeIpc::JsonGetBool(buffer, "fill_light", &reply->fillLight);
        if (strcmp(status, "verified") == 0)
        {
            if (!HazeIpc::ValidateVerifiedResult(buffer, nonce, m_pszUserSid, GetTickCount64()))
            {
                LogMsg(L"RequestVerification: verified reply failed binding or freshness checks; rejected.");
                outcome = VO_ERROR;
                break;
            }
            HazeIpc::JsonGetString(buffer, "username", reply->username, ARRAYSIZE(reply->username));
            HazeIpc::JsonGetString(buffer, "domain", reply->domain, ARRAYSIZE(reply->domain));
            HazeIpc::JsonGetString(buffer, "sound", reply->sound, ARRAYSIZE(reply->sound));
            if (HazeIpc::JsonGetString(buffer, "pin", reply->secret, ARRAYSIZE(reply->secret)) && reply->secret[0])
                reply->isPin = true;
            else
                HazeIpc::JsonGetString(buffer, "password", reply->secret, ARRAYSIZE(reply->secret));
            outcome = VO_VERIFIED;
        }
        else if (strcmp(status, "failed") == 0) outcome = VO_FAILED;
        else if (strcmp(status, "no_face") == 0) outcome = VO_NO_FACE;
        else if (strcmp(status, "locked_out") == 0)
        {
            ULONGLONG after = 0;
            if (HazeIpc::JsonGetUInt64(buffer, "retry_after_s", &after))
            {
                reply->retryAfterS = after;
                outcome = VO_LOCKED_OUT;
            }
            else
            {
                outcome = VO_SIGNIN_REQUIRED;  // retry_after_s is null: a Windows sign-in is required
            }
        }
        else outcome = VO_ERROR;
        break;
    }
    HazeIpc::SecureZero(buffer, sizeof(buffer));
    CloseHandle(hPipe);
    return outcome;
}

// Waits for a wake trigger (mouse, keys) or minMs/periodic re-scan. Returns false when stopping.
bool FaceCredential::Standby(DWORD minMs, DWORD periodicMs, bool credUI, LONG generation)
{
    POINT lastCursor = {0, 0};
    GetCursorPos(&lastCursor);
    ULONGLONG start = GetTickCount64();
    while (KeepScanning(generation, credUI) && !m_bVerified)
    {
        Sleep(30);
        if (credUI && !IsCredUIDialogOpen()) return true;
        ULONGLONG elapsed = GetTickCount64() - start;
        if (elapsed < minMs) continue;
        POINT ptNow = {0, 0};
        GetCursorPos(&ptNow);
        bool mouseMoved = (abs(ptNow.x - lastCursor.x) > 3 || abs(ptNow.y - lastCursor.y) > 3);
        if (mouseMoved) lastCursor = ptNow;
        bool mouseClicked = ((GetAsyncKeyState(VK_LBUTTON) & 0x8000) != 0) ||
                            ((GetAsyncKeyState(VK_RBUTTON) & 0x8000) != 0);
        bool keyPressed = ((GetAsyncKeyState(VK_SPACE) & 0x8000) != 0) ||
                          ((GetAsyncKeyState(VK_RETURN) & 0x8000) != 0) ||
                          ((GetAsyncKeyState(VK_ESCAPE) & 0x8000) != 0) ||
                          ((GetAsyncKeyState(VK_UP) & 0x8000) != 0) ||
                          ((GetAsyncKeyState(VK_DOWN) & 0x8000) != 0);
        if (mouseMoved || mouseClicked || keyPressed || elapsed >= periodicMs) return true;
    }
    return false;
}

// ---------------------------------------------------------------------------------------------
// Clock page -> PIN page
// ---------------------------------------------------------------------------------------------
// The lock screen opens on its clock page, and Windows returns to it whenever the display turns
// off. Three seconds after the lock screen appears, and three seconds after each display wake,
// move to the PIN page so the saved PIN can go in the moment the face matches. The face check
// runs on its own thread and carries on throughout.

static volatile LONGLONG g_lastClockLift = 0;  // GetTickCount64 of the last lift in this LogonUI
static volatile LONG g_clockGeneration = 0;    // one watcher at a time: the newest credential's

DWORD WINAPI FaceCredential::ClockPageThread(LPVOID lpParam)
{
    void** params = static_cast<void**>(lpParam);
    FaceCredential* pThis = static_cast<FaceCredential*>(params[0]);
    HMODULE self = static_cast<HMODULE>(params[1]);
    delete[] params;
    pThis->WatchClockPage();
    pThis->Release();
    if (self) FreeLibraryAndExitThread(self, 0);
    return 0;
}

void FaceCredential::WatchClockPage()
{
    const ULONGLONG kDelayMs = 3000;
    const LONG kSettleMs = 1000;        // input this soon after arming is Win+L or the wake itself
    const ULONGLONG kOnceMs = 10000;    // never lift twice in a row if LogonUI rebuilds this credential
    const ULONGLONG kGoneMs = 3000;     // unlocked this long: the watcher is done

    const LONG generation = InterlockedIncrement(&g_clockGeneration);
    LONG wakes = g_displayWakes;
    bool armed = true;
    ULONGLONG armedAt = GetTickCount64();
    DWORD armedInput = GetTickCount();  // GetLastInputInfo uses the 32-bit tick count
    ULONGLONG awaySince = 0;
    LogMsg(L"Clock page: moving to the PIN page in 3 s unless the face matches first.");

    // LogonUI may release this credential when it returns to the clock page; the watcher keeps
    // going until the PC is unlocked or a newer credential's watcher takes over.
    while (generation == g_clockGeneration)
    {
        Sleep(100);
        ULONGLONG now = GetTickCount64();
        if (!OnLockScreen())
        {
            if (!awaySince) awaySince = now;
            if (now - awaySince >= kGoneMs) break;
            continue;
        }
        awaySince = 0;
        if (g_pinEntryFailed) break;  // face sign-in is over for this lock

        LONG currentWakes = g_displayWakes;
        if (currentWakes != wakes)
        {
            wakes = currentWakes;
            armed = true;
            armedAt = now;
            armedInput = GetTickCount();
            LogMsg(L"Clock page: display woke; moving to the PIN page in 3 s unless the face matches first.");
        }
        if (!armed || now - armedAt < kDelayMs) continue;
        armed = false;

        LONG display = g_displayState;
        if (display == 0 || display == 2)
        {
            LogMsg(L"Clock page: display is off or dimmed; not waking it.");
            continue;
        }
        if ((LONG)(LastInputTick() - armedInput) > kSettleMs)
        {
            LogMsg(L"Clock page: keyboard or mouse in use; leaving the screen to you.");
            continue;
        }
        if (g_lastClockLift && now - (ULONGLONG)g_lastClockLift < kOnceMs)
        {
            continue;
        }
        if (m_bVerified) continue;  // the PIN entry lifts the clock page itself
        g_lastClockLift = (LONGLONG)now;
        LogMsg(L"Clock page: no face match yet; moving to the PIN page. Face check continues.");
        SendKeyToInputDesktop(VK_UP);  // lifts the clock page without typing into the PIN box
    }
}

void FaceCredential::DoVerification(LONG generation)
{
    const bool credUI = (m_cpus == CPUS_CREDUI);
    if (credUI && !HazeIpc::CredentialDialogsAllowed())
    {
        LogMsg(L"DoVerification: credential dialogs are not enabled for face sign-in; staying idle.");
        return;
    }
    if (!m_pszUserSid)
    {
        LogMsg(L"DoVerification: no user SID for this screen; face sign-in unavailable.");
        return;
    }
    LogMsg(L"DoVerification: entering verification loop (scenario=%d).", m_cpus);
    bool credUiFieldCleared = false;
    bool resting = false;
    bool signinRequiredLogged = false;
    bool holdMessage = false;  // "paused" messages stay until the camera is actually scanning again

    // On the lock screen this loop runs for as long as the PC stays locked: it only rests the
    // camera while the display is off. It ends on unlock, when a newer sign-in screen takes over,
    // or when the saved PIN itself was refused.
    while (KeepScanning(generation, credUI))
    {
        if (credUI && !IsCredUIDialogOpen())
        {
            Sleep(80);
            continue;
        }
        if (credUI && !credUiFieldCleared)
        {
            credUiFieldCleared = true;
            HWND hwndDlg = FindWindowW(L"Credential Dialog Xaml Host", L"Windows Security");
            if (hwndDlg && IsWindowVisible(hwndDlg))
            {
                SetForegroundWindow(hwndDlg);
                Sleep(20);
                for (int i = 0; i < 15; i++) FastSendKey(VK_BACK);
            }
        }

        if (!credUI && g_pinEntryFailed)
        {
            m_overlay.SetState(OVERLAY_FAILED, L"Saved PIN did not unlock. Use your PIN.", true);
            LogMsg(L"DoVerification: the saved PIN did not unlock this PC; face sign-in stops until you sign in.");
            break;
        }
        if (!credUI && g_displayState == 0)
        {
            if (!resting) LogMsg(L"DoVerification: display off; camera resting until the screen wakes.");
            resting = true;
            Sleep(250);
            continue;
        }
        if (resting) LogMsg(L"DoVerification: display on; face check resumed.");
        resting = false;

        if (!FaceServiceAvailable(200))
        {
            // Not signed in yet (first sign-in after a restart) or the service is stopped: PIN only.
            if (!Standby(3000, 5000, credUI, generation)) break;
            continue;
        }

        EnterCriticalSection(&m_cs);
        m_bVerified = FALSE;
        StringCchCopyW(m_statusText, ARRAYSIZE(m_statusText), L"Scanning face");
        if (!holdMessage) m_overlay.SetState(OVERLAY_SCANNING, L"Scanning face");
        m_overlay.SetPrompt(nullptr);
        LeaveCriticalSection(&m_cs);

        VerifyReply reply;
        VerifyOutcome outcome = RequestVerification(&reply);
        if (generation != g_scanGeneration)
        {
            // A newer sign-in screen started its own check meanwhile; only one may type.
            HazeIpc::SecureZero(&reply, sizeof(reply));
            break;
        }
        m_overlay.SetLowLight(reply.lowLight);
        m_overlay.SetFillLight(!credUI && reply.fillLight);
        m_overlay.SetPrompt(nullptr);
        DWORD pauseMs = 0;

        switch (outcome)
        {
        case VO_VERIFIED:
            break;
        case VO_FAILED:
            m_overlay.SetState(OVERLAY_FAILED, reply.statusText[0] ? reply.statusText : L"Verification unsuccessful");
            pauseMs = 2500;
            break;
        case VO_LOCKED_OUT:
            m_overlay.SetState(OVERLAY_FAILED, L"Face unlock paused. Use your PIN.", true);
            pauseMs = (DWORD)(reply.retryAfterS < 300 ? reply.retryAfterS : 300) * 1000;
            break;
        case VO_SIGNIN_REQUIRED:
            // The face service has stopped accepting faces until Windows confirms a sign-in. Keep
            // asking, quietly, so face unlock resumes the moment it is allowed again.
            m_overlay.SetState(OVERLAY_FAILED, L"Use your PIN or password to sign in", true);
            if (!signinRequiredLogged)
                LogMsg(L"DoVerification: too many unsuccessful attempts; the face service wants a Windows sign-in. Asking again every 15 s.");
            signinRequiredLogged = true;
            pauseMs = 15000;
            break;
        case VO_NO_FACE:
            break;
        default:
            pauseMs = 3000;
            break;
        }

        holdMessage = (outcome == VO_LOCKED_OUT || outcome == VO_SIGNIN_REQUIRED);

        if (outcome != VO_VERIFIED)
        {
            HazeIpc::SecureZero(&reply, sizeof(reply));
            if (!Standby(pauseMs, pauseMs > 1000 ? pauseMs : 1000, credUI, generation)) break;
            continue;
        }
        signinRequiredLogged = false;

        LogMsg(L"Face verified by the face service (bound, fresh reply).");
        if (reply.sound[0]) m_overlay.SetSound(reply.sound);
        EnterCriticalSection(&m_cs);
        if (reply.username[0]) StringCchCopyW(m_username, ARRAYSIZE(m_username), reply.username);
        StringCchCopyW(m_domain, ARRAYSIZE(m_domain), reply.domain);
        m_bVerified = TRUE;
        // Windows has not unlocked yet: say what is known, never "Welcome".
        StringCchCopyW(m_statusText, ARRAYSIZE(m_statusText), L"Face verified");
        m_overlay.SetState(OVERLAY_VERIFIED, L"Face verified");
        // Tell LogonUI only while it still holds this credential.
        FaceCredentialProvider* provider = (!credUI && !m_bStopThread) ? m_pProvider : nullptr;
        if (provider) provider->AddRef();
        LeaveCriticalSection(&m_cs);
        if (provider)
        {
            provider->OnFaceVerified();
            provider->Release();
        }

        if (!reply.secret[0])
        {
            HazeIpc::SecureZero(&reply, sizeof(reply));
            break;  // no saved PIN: nothing more face sign-in can do
        }

        // Type only into the surface this request was for: the locked session's PIN box, or
        // (opt-in) the credential dialog that is open right now. From the clock page, lift it first.
        bool target = credUI ? IsCredUIDialogOpen() : BringUpPinPage(3000);
        if (!target)
        {
            HazeIpc::SecureZero(&reply, sizeof(reply));
            if (credUI)
            {
                LogMsg(L"Face verified, but the credential dialog closed; nothing typed.");
                break;
            }
            LogMsg(L"Face verified, but the PIN page did not appear; nothing typed. Scanning again.");
            EnterCriticalSection(&m_cs);
            m_bVerified = FALSE;
            LeaveCriticalSection(&m_cs);
            if (!Standby(500, 1000, credUI, generation)) break;
            continue;
        }

        SimulatePinInput(reply.secret, credUI);
        DWORD startTime = GetTickCount();
        bool lockScreenRetrySent = false;
        bool unlocked = false;
        while (GetTickCount() - startTime < 8000)
        {
            Sleep(60);
            if (credUI)
            {
                if (m_bStopThread) break;
                if (!IsCredUIDialogOpen())
                {
                    m_overlay.Hide(true);
                    break;
                }
                continue;
            }
            if (!SessionLocked() && !IsLockScreenDesktop())
            {
                LogMsg(L"Monitor: Windows switched away from the lock screen.");
                unlocked = true;
                break;
            }
            if (!lockScreenRetrySent && (GetTickCount() - startTime >= 1400) && SessionLocked() && IsLockScreenDesktop())
            {
                // LogonUI can consume the first input while moving focus to the PIN field.
                lockScreenRetrySent = true;
                LogMsg(L"Monitor: lock screen still active; retrying PIN entry once.");
                SimulatePinInput(reply.secret, false);
            }
        }
        HazeIpc::SecureZero(&reply, sizeof(reply));
        if (credUI || unlocked) break;

        // Still locked after two entries: the saved PIN is likely out of date. Typing it again
        // would count against Windows' own PIN attempts, so this lock is left to you.
        InterlockedExchange(&g_pinEntryFailed, 1);
        m_overlay.SetState(OVERLAY_FAILED, L"Saved PIN did not unlock. Use your PIN.", true);
        LogMsg(L"Monitor: still locked after entering the saved PIN twice; not typing it again on this lock.");
        break;
    }

    LogMsg(L"DoVerification exited (m_bVerified=%d, m_bStopThread=%d)", m_bVerified, m_bStopThread);
}

HRESULT FaceCredential::SetSelected(BOOL* pbAutoLogon)
{
    LogMsg(L"FaceCredential::SetSelected called (m_bVerified = %d)", m_bVerified);
    if (pbAutoLogon) *pbAutoLogon = m_bVerified;
    if (!m_bVerified)
    {
        StartVerification();
    }
    return S_OK;
}

HRESULT FaceCredential::SetDeselected()
{
    LogMsg(L"FaceCredential::SetDeselected called");
    m_bStopThread = TRUE;  // the thread closes its own handle when it ends
    m_overlay.Hide();
    return S_OK;
}

HRESULT FaceCredential::GetFieldState(DWORD dwFieldID,
                                      CREDENTIAL_PROVIDER_FIELD_STATE* pcpfs,
                                      CREDENTIAL_PROVIDER_FIELD_INTERACTIVE_STATE* pcpfis)
{
    if (!pcpfs || !pcpfis) return E_POINTER;

    switch (dwFieldID)
    {
    case FPF_LOGO:
        *pcpfs = CPFS_DISPLAY_IN_BOTH;
        *pcpfis = CPFIS_NONE;
        break;
    case FPF_STATUS_TEXT:
        *pcpfs = CPFS_DISPLAY_IN_BOTH;
        *pcpfis = CPFIS_NONE;
        break;
    case FPF_SUBMIT_BUTTON:
        *pcpfs = m_bVerified ? CPFS_DISPLAY_IN_SELECTED_TILE : CPFS_HIDDEN;
        *pcpfis = CPFIS_FOCUSED;
        break;
    default:
        *pcpfs = CPFS_HIDDEN;
        *pcpfis = CPFIS_NONE;
        break;
    }
    return S_OK;
}

HRESULT FaceCredential::GetStringValue(DWORD dwFieldID, LPWSTR* ppsz)
{
    if (!ppsz) return E_POINTER;
    *ppsz = nullptr;

    if (dwFieldID == FPF_STATUS_TEXT)
    {
        // Return blank string so Windows CredUI/LogonUI does not render native text
        // blocks underneath our custom FaceOverlay!
        return SHStrDupW(L" ", ppsz);
    }
    return E_INVALIDARG;
}

HRESULT FaceCredential::GetBitmapValue(DWORD dwFieldID, HBITMAP* phbmp)
{
    LogMsg(L"FaceCredential::GetBitmapValue called for fieldID=%d", dwFieldID);
    if (!phbmp) return E_POINTER;
    *phbmp = NULL;

    if (dwFieldID == FPF_LOGO)
    {
        *phbmp = LoadAssetBitmap(m_bVerified ? L"hello_wink.bmp" : L"hello_normal.bmp");
        return S_OK;
    }
    return S_OK;
}

HRESULT FaceCredential::GetBitmapBufferValue(DWORD dwFieldID, DWORD* pImageBufferSize, BYTE** ppImageBuffer)
{
    LogMsg(L"FaceCredential::GetBitmapBufferValue called for fieldID=%d", dwFieldID);
    if (!pImageBufferSize || !ppImageBuffer) return E_POINTER;
    *pImageBufferSize = 0;
    *ppImageBuffer = nullptr;

    if (dwFieldID == FPF_LOGO)
    {
        return GetAssetBitmapBuffer(m_bVerified ? L"hello_wink.bmp" : L"hello_normal.bmp", pImageBufferSize, ppImageBuffer);
    }
    return E_INVALIDARG;
}

HRESULT FaceCredential::GetCheckboxValue(DWORD dwFieldID, BOOL* pbChecked, LPWSTR* ppszLabel)
{
    return E_NOTIMPL;
}

HRESULT FaceCredential::GetSubmitButtonValue(DWORD dwFieldID, DWORD* pdwAdjacentTo)
{
    if (!pdwAdjacentTo) return E_POINTER;
    if (dwFieldID == FPF_SUBMIT_BUTTON)
    {
        *pdwAdjacentTo = FPF_STATUS_TEXT;
        return S_OK;
    }
    return E_INVALIDARG;
}

HRESULT FaceCredential::GetComboBoxValueCount(DWORD dwFieldID, DWORD* pcItems, DWORD* pdwSelectedItem) { return E_NOTIMPL; }
HRESULT FaceCredential::GetComboBoxValueAt(DWORD dwFieldID, DWORD dwItem, LPWSTR* ppszItem) { return E_NOTIMPL; }
HRESULT FaceCredential::SetStringValue(DWORD dwFieldID, LPCWSTR psz) { return E_NOTIMPL; }
HRESULT FaceCredential::SetCheckboxValue(DWORD dwFieldID, BOOL bChecked) { return E_NOTIMPL; }
HRESULT FaceCredential::SetComboBoxSelectedValue(DWORD dwFieldID, DWORD dwSelectedItem) { return E_NOTIMPL; }
HRESULT FaceCredential::CommandLinkClicked(DWORD dwFieldID)
{
    LogMsg(L"CommandLinkClicked: fieldID=%d", dwFieldID);
    if (!m_bVerified)
    {
        EnterCriticalSection(&m_cs);
        StringCchCopyW(m_statusText, ARRAYSIZE(m_statusText), L"Scanning face");
        m_overlay.SetState(OVERLAY_SCANNING);
        LeaveCriticalSection(&m_cs);
        if (m_pEvents)
        {
            m_pEvents->SetFieldString(this, FPF_STATUS_TEXT, L" ");
        }
        StartVerification();
    }
    return S_OK;
}

HRESULT FaceCredential::GetSerialization(CREDENTIAL_PROVIDER_GET_SERIALIZATION_RESPONSE* pcpgsr,
                                        CREDENTIAL_PROVIDER_CREDENTIAL_SERIALIZATION* pcpcs,
                                        LPWSTR* ppszOptionalStatusText,
                                        CREDENTIAL_PROVIDER_STATUS_ICON* pcpsiOptionalStatusIcon)
{
    LogMsg(L"FaceCredential::GetSerialization called (m_bVerified=%d, scenario=%d)", m_bVerified, m_cpus);
    if (!pcpgsr || !pcpcs) return E_POINTER;

    // Both Lock Screen and CredUI scenarios use ambient biometric verification and
    // direct hardware-level PIN input (SimulatePinInput).
    // Always return CPGSR_NO_CREDENTIAL_FINISHED so LSA never receives an invalid NTLM buffer
    // and never throws "The username or password is incorrect".
    *pcpgsr = CPGSR_NO_CREDENTIAL_FINISHED;
    return S_OK;
}

HRESULT FaceCredential::ReportResult(NTSTATUS ntsStatus, NTSTATUS ntsSubstatus,
                                     LPWSTR* ppszOptionalStatusText,
                                     CREDENTIAL_PROVIDER_STATUS_ICON* pcpsiOptionalStatusIcon)
{
    LogMsg(L"FaceCredential::ReportResult: status=0x%08X, substatus=0x%08X", ntsStatus, ntsSubstatus);
    return S_OK;
}

HRESULT FaceCredential::GetUserSid(LPWSTR* ppszSid)
{
    if (!ppszSid) return E_POINTER;
    if (m_pszUserSid)
    {
        return SHStrDupW(m_pszUserSid, ppszSid);
    }
    LPWSTR activeSid = QueryActiveSessionUserSid();
    if (activeSid)
    {
        *ppszSid = activeSid;
        return S_OK;
    }
    *ppszSid = nullptr;
    return S_OK;
}
