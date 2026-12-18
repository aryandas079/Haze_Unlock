# Security Policy

## Supported versions

Security fixes are applied to the latest maintained version on the default branch. Older releases may not receive fixes.

## Reporting a vulnerability

Please do not disclose exploitable vulnerabilities in a public issue. Report them privately through GitHub's private vulnerability reporting feature if it is enabled for this repository, or contact the maintainers through the repository profile.

Include:

- A clear description of the vulnerability.
- Affected files, versions, and configuration.
- Reproduction steps or a proof of concept that does not expose real credentials or biometric data.
- The potential impact and any suggested mitigation.

Allow maintainers reasonable time to investigate and release a fix before public disclosure.

## Privacy and credential safety

Never attach PINs, passwords, face images, embeddings, camera captures, DPAPI-protected files, or full production logs to a report. Redact usernames, paths, tokens, and other personal information before sharing diagnostics.

## Security model in short

Haze Unlock is a convenience sign-in, not a certified biometric system and not Windows Hello. A face decision only lets the lock-screen provider type your saved PIN; Windows still checks it.

- Every check fails closed: missing evidence, a missing model or an error is never a pass.
- The face service runs as you, releases the saved secret only to Windows sign-in (SYSTEM) for a locked session, and binds every reply to a random nonce, your SID and a 3-second expiry.
- Profiles and the saved PIN use current-user DPAPI, are bound to your SID and contain no photos.
- Credential dialogs such as User Account Control are never filled in unless an administrator turns that on.
- Face unlock pauses after repeated failures and needs a normal Windows sign-in after repeated pauses.

Known limits are listed in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md): code running as you can read what you can read, RGB cameras cannot rule out every mask or replay, and video injection through a compromised driver is out of scope. No anti-spoofing error rate is claimed until measured with the protocol in [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

Test the credential provider in a disposable virtual machine before using it on a machine you depend on.
