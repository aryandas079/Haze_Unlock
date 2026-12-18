#pragma once

#include <windows.h>
#include <gdiplus.h>

enum OVERLAY_STATE
{
    OVERLAY_HIDDEN = 0,
    OVERLAY_SCANNING,
    OVERLAY_VERIFIED,
    OVERLAY_FAILED
};

class FaceOverlay
{
public:
    FaceOverlay();
    ~FaceOverlay();

    void Show(const WCHAR* username = L"Aryan", int scenario = 1);
    // hold keeps a FAILED message on screen instead of fading it after 2 s.
    void SetState(OVERLAY_STATE state, const WCHAR* customText = nullptr, bool hold = false);
    void ResumeScanning();  // a held message gives way to the eye once the camera is scanning again
    void SetLowLight(bool bLowLight);
    void SetFillLight(bool bOn);  // Auto-brighten: glow along the screen edges to light a face
    void SetPrompt(const WCHAR* prompt);  // status or challenge text under the scanning animation
    void SetSound(const WCHAR* soundChoice);
    void Hide(bool bForce = false);

private:
    static DWORD WINAPI AnimationThread(LPVOID lpParam);
    static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam);

    void RunAnimation();
    void RenderFrame(Gdiplus::Graphics& g, int width, int height);

    HWND m_hwnd;
    HANDLE m_hThread;
    BOOL m_bRunning;
    OVERLAY_STATE m_state;
    int m_scenario;
    WCHAR m_username[128];
    WCHAR m_statusText[256];
    WCHAR m_promptText[160];
    CRITICAL_SECTION m_cs;

    DWORD m_startTime;
    DWORD m_verifiedTime;
    DWORD m_failedTime;
    bool m_bPlayedWinkSound;
    bool m_bLowLight;
    bool m_bHoldMessage;
    bool m_bFillLight;
    DWORD m_fillLightTick;  // when the service last asked for the light
    float m_lightAlpha;     // 0.0 to 1.0, fades toward the request
    WCHAR m_soundChoice[MAX_PATH];
    float m_spinProgress;   // 0.0 to 1.0 during spin
    float m_winkProgress;   // 0.0 to 1.0 during wink
    float m_fadeAlpha;      // 0.0 to 1.0
};
