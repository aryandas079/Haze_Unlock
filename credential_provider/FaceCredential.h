#pragma once

#include "common.h"
#include "FaceOverlay.h"

class FaceCredentialProvider;

class FaceCredential : public ICredentialProviderCredential3
{
public:
    FaceCredential();
    virtual ~FaceCredential();

    // IUnknown
    IFACEMETHODIMP QueryInterface(REFIID riid, void** ppv);
    IFACEMETHODIMP_(ULONG) AddRef();
    IFACEMETHODIMP_(ULONG) Release();

    // ICredentialProviderCredential
    IFACEMETHODIMP Advise(ICredentialProviderCredentialEvents* pcpce);
    IFACEMETHODIMP UnAdvise();
    IFACEMETHODIMP SetSelected(BOOL* pbAutoLogon);
    IFACEMETHODIMP SetDeselected();
    IFACEMETHODIMP GetFieldState(DWORD dwFieldID, CREDENTIAL_PROVIDER_FIELD_STATE* pcpfs, CREDENTIAL_PROVIDER_FIELD_INTERACTIVE_STATE* pcpfis);
    IFACEMETHODIMP GetStringValue(DWORD dwFieldID, LPWSTR* ppsz);
    IFACEMETHODIMP GetBitmapValue(DWORD dwFieldID, HBITMAP* phbmp);
    IFACEMETHODIMP GetCheckboxValue(DWORD dwFieldID, BOOL* pbChecked, LPWSTR* ppszLabel);
    IFACEMETHODIMP GetSubmitButtonValue(DWORD dwFieldID, DWORD* pdwAdjacentTo);
    IFACEMETHODIMP GetComboBoxValueCount(DWORD dwFieldID, DWORD* pcItems, DWORD* pdwSelectedItem);
    IFACEMETHODIMP GetComboBoxValueAt(DWORD dwFieldID, DWORD dwItem, LPWSTR* ppszItem);
    IFACEMETHODIMP SetStringValue(DWORD dwFieldID, LPCWSTR psz);
    IFACEMETHODIMP SetCheckboxValue(DWORD dwFieldID, BOOL bChecked);
    IFACEMETHODIMP SetComboBoxSelectedValue(DWORD dwFieldID, DWORD dwSelectedItem);
    IFACEMETHODIMP CommandLinkClicked(DWORD dwFieldID);
    IFACEMETHODIMP GetSerialization(CREDENTIAL_PROVIDER_GET_SERIALIZATION_RESPONSE* pcpgsr,
                                    CREDENTIAL_PROVIDER_CREDENTIAL_SERIALIZATION* pcpcs,
                                    LPWSTR* ppszOptionalStatusText,
                                    CREDENTIAL_PROVIDER_STATUS_ICON* pcpsiOptionalStatusIcon);
    IFACEMETHODIMP ReportResult(NTSTATUS ntsStatus, NTSTATUS ntsSubstatus,
                                LPWSTR* ppszOptionalStatusText,
                                CREDENTIAL_PROVIDER_STATUS_ICON* pcpsiOptionalStatusIcon);

    // ICredentialProviderCredential2
    IFACEMETHODIMP GetUserSid(LPWSTR* ppszSid);

    // ICredentialProviderCredential3 (Modern Windows 10/11 Direct Bitmap Buffer)
    IFACEMETHODIMP GetBitmapBufferValue(DWORD dwFieldID, DWORD* pImageBufferSize, BYTE** ppImageBuffer);

    void Initialize(CREDENTIAL_PROVIDER_USAGE_SCENARIO cpus, FaceCredentialProvider* pProvider, LPCWSTR pszUserSid);
    void StartVerification();
    void DetachProvider();  // the provider is going away; this credential may live on briefly
    BOOL IsVerified() const { return m_bVerified; }
    BOOL HasValidPassword() const { return m_hasPassword; }
    BOOL HasPin() const { return wcslen(m_pin) > 0; }

private:
    enum VerifyOutcome { VO_VERIFIED, VO_FAILED, VO_NO_FACE, VO_LOCKED_OUT, VO_SIGNIN_REQUIRED, VO_UNAVAILABLE, VO_ERROR };
    struct VerifyReply
    {
        WCHAR username[128];
        WCHAR domain[128];
        WCHAR secret[128];
        WCHAR statusText[128];
        WCHAR sound[MAX_PATH];
        bool isPin;
        bool lowLight;
        bool fillLight;  // Auto-brighten: light the lock screen
        ULONGLONG retryAfterS;
    };

    static DWORD WINAPI VerificationThread(LPVOID lpParam);
    static DWORD WINAPI ClockPageThread(LPVOID lpParam);
    void DoVerification(LONG generation);
    bool KeepScanning(LONG generation, bool credUI);
    void WatchClockPage();
    VerifyOutcome RequestVerification(VerifyReply* reply);
    bool Standby(DWORD minMs, DWORD periodicMs, bool credUI, LONG generation);

    long m_cRef;
    CREDENTIAL_PROVIDER_USAGE_SCENARIO m_cpus;
    FaceCredentialProvider* m_pProvider;
    ICredentialProviderCredentialEvents* m_pEvents;
    LPWSTR m_pszUserSid;
    WCHAR m_username[128];
    WCHAR m_domain[128];
    WCHAR m_password[128];
    WCHAR m_pin[64];
    BOOL m_hasPassword;
    WCHAR m_statusText[256];
    BOOL m_bVerified;
    HANDLE m_hThread;
    BOOL m_bStopThread;
    BOOL m_clockWatchStarted;  // once per credential; LogonUI creates one each time the lock screen appears
    CRITICAL_SECTION m_cs;
    FaceOverlay m_overlay;
};
