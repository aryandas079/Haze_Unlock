# Contributing to Haze Unlock

Thank you for helping. This project touches Windows sign-in and biometrics, so changes are reviewed carefully. Please read this page and the [code of conduct](CODE_OF_CONDUCT.md) first.

## Ground rules

- **Fail closed.** Missing evidence, a missing model or an error must never become a pass.
- **No personal data.** Never include passwords, PINs, face images, embeddings, camera recordings, `data\` files or full logs in issues, commits or pull requests.
- **No generated binaries or secrets** in commits. SFace uses Git LFS. YuNet and MiniFASNet are regular Git files. Run `git lfs fsck` after changing model files.
- **No accuracy claims without measurements.** Error rates must come from physical trials ([docs/BENCHMARKS.md](docs/BENCHMARKS.md)).
- Security issues go through [SECURITY.md](SECURITY.md), not public issues.

## Project layout

See the directory tree in the [README](README.md#directory-structure) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). In short: `engine/` (recognition, HazePAD, decisions), `service/` (face service and pipe protocol), `credential_provider/` (C++ LogonUI provider), `Desktop/` (WinUI app), `tests/`, `tools/`, `training/`.

## Development setup

Requirements: Windows 10/11 64-bit for the full stack; Python 3.12; Git with LFS and the .NET 10 SDK. The Python engine and its tests also run on Linux/macOS.

```powershell
git clone https://github.com/aryandas079/Haze_Unlock.git
cd Haze_Unlock
git lfs pull
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
.\.venv\Scripts\python.exe -m pytest tests
dotnet build Desktop/HazeUnlock.csproj -c Release
dotnet run --project tests/SetupTests.csproj
```

- **Credential provider:** build with `credential_provider\build.bat` (MSVC x64). Test a new DLL in a **disposable virtual machine**, never first on a machine you depend on.
- **Desktop app:** `Desktop/HazeUnlock.csproj` (.NET, Windows App SDK).
- **Native protocol tests:** `tests/native/test_secure_ipc.cpp` builds with MinGW.

## Making a change

1. Open or find an issue for anything non-trivial so the approach can be agreed.
2. Branch from `main` (or from the branch you are building on): `feature/short-name` or `fix/short-name`.
3. Keep the change focused. Match existing style; keep thresholds in `engine/hazepad_config.py` with safe bounds.
4. Add or update tests. Run `pytest tests` and re-run only the failing tests while you fix them.
5. Update docs when behaviour changes (README, `docs/`, and the privacy statement if data handling changes).
6. Add a [CHANGELOG.md](CHANGELOG.md) entry under *Unreleased*.
7. Open a pull request using the template and describe what you validated.

## Commit messages

Short imperative subject (under about 72 characters), then a body explaining *why*. Example: `Reject frames from known virtual cameras`.

## Anti-spoofing contributions

Wanted: stronger RGB defences against phone-screen replays and prints. Include physical results recorded with `tools/pad_trial.py` and evaluated with `training/evaluate.py` (APCER, BPCER, FMR with confidence intervals) where you can. Trial files contain private research data, so do not commit them.

## Reviews

A maintainer reviews every pull request. Expect questions about threat model impact. Please be patient and kind; see the [code of conduct](CODE_OF_CONDUCT.md).

## License

By contributing you agree your work is licensed under the [Apache License 2.0](LICENSE).
