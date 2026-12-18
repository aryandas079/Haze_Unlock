# Getting help

| I want to... | Go to |
|---|---|
| Install or set up Haze Unlock | [README](README.md#quick-start) and [docs/MIGRATION.md](docs/MIGRATION.md) for upgrades and recovery |
| Understand how it works | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/HAZEPAD.md](docs/HAZEPAD.md) |
| Report a bug | [Bug report](https://github.com/aryandas079/Haze_Unlock/issues/new?template=bug_report.md) |
| Suggest a feature | [Feature request](https://github.com/aryandas079/Haze_Unlock/issues/new?template=feature_request.md) |
| Report a vulnerability | Privately, see [SECURITY.md](SECURITY.md). Not in a public issue |
| Ask about data handling | [PRIVACY.md](PRIVACY.md) |

## Locked out?

Haze Unlock never replaces your Windows sign-in. Choose **Sign-in options** on the lock screen and use your PIN or password. If the lock screen misbehaves after installing the provider, sign in with your PIN, password or another admin account and open **Settings → Advanced → Credential provider → Deregister**. The recovery table, is in [docs/MIGRATION.md](docs/MIGRATION.md#recovery).

## Before you file an issue

- Check the log: `Get-Content C:\Users\Public\HazeUnlock.log -Tail 50`.
- Include your Windows build, camera model, and what Settings → Security and liveness shows.
- Remove PINs, usernames, paths and any face data before posting.


## Launcher problems

Run the launcher from a writable checkout with the .NET 10 SDK installed. If the app already has a window, use its navigation rail. For removal, expand **Advanced** in Settings and confirm **Uninstall**. See the [removal checklist](README.md#removal) for files that remain.
