using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using static HazeUnlock.Project;

namespace HazeUnlock;

// Settings > Security and liveness: a read-only view of what HazePAD checks and how recent attempts went.
// Everything comes from the face service's DIAGNOSTICS reply. Thresholds and raw scores are never shown
// or editable here: they stay inside the service, which is the only place that decides.
public sealed partial class MainWindow
{
    static readonly Dictionary<string, string> SecurityModelNames = new()
    {
        ["face_detector"] = "face detection",
        ["face_recognizer"] = "face recognition",
        ["pad_minifasnet_v2"] = "anti-spoofing model 1",
        ["pad_minifasnet_v1se"] = "anti-spoofing model 2",
        ["face_landmarker"] = "face landmarks",
    };

    static bool JsonFlag(JsonNode? node) => node is JsonValue v && v.TryGetValue<bool>(out var b) && b;

    static string JsonText(JsonNode? node) => node is JsonValue v && v.TryGetValue<string>(out var s) ? s : "";

    static double? JsonNumber(JsonNode? node) => node is JsonValue v && v.TryGetValue<double>(out var d) ? d : null;

    static readonly Windows.UI.Color SecurityGrey = Windows.UI.Color.FromArgb(255, 170, 174, 178);
    static readonly Windows.UI.Color SecurityAmber = Windows.UI.Color.FromArgb(255, 214, 140, 30);

    // One plain sentence for a verification outcome. Never a percentage: the service reports evidence, not odds.
    static string DescribeOutcome(string state, string reason)
    {
        if (state == "VERIFIED") return "Face verified";
        if (reason.StartsWith("presentation_attack") || reason.StartsWith("virtual_camera") || reason.StartsWith("camera_integrity"))
            return "Presentation attack suspected";
        return reason switch
        {
            "identity_mismatch" => "Face not recognised",
            "identity_not_confirmed" => "Face not confirmed",
            "liveness_not_confirmed" or "passive_and_temporal" => "Liveness not confirmed",
            "challenge_failed" or "challenge_expired" => "Additional verification not completed",
            "no_face" or "no_usable_face" => "No usable face seen",
            "camera_busy" or "camera_unavailable" => "Camera unavailable",
            "client_disconnected" => "Cancelled",
            _ => state == "TIMEOUT" ? "Timed out" : "Verification unsuccessful",
        };
    }

    static JsonNode? Field(JsonNode? node, string key) => node is JsonObject obj ? obj[key] : null;

    static string DescribeEvent(JsonNode? item)
    {
        string kind = JsonText(Field(item, "event"));
        string detail = JsonText(Field(item, "detail"));
        string when = JsonText(Field(item, "time"));
        string text;
        if (kind == "verification")
        {
            int split = detail.IndexOf(':');
            string state = split < 0 ? detail : detail[..split];
            string reason = split < 0 ? "" : detail[(split + 1)..];
            text = DescribeOutcome(state, reason);
            var latency = JsonNumber(Field(item, "latency_ms"));
            if (latency != null) text += $" ({latency:0} ms)";
        }
        else if (kind == "windows_unlocked")
            text = detail == "face" ? "Windows confirmed the sign-in after face verification" : "Windows signed in with another method";
        else
            text = kind.Replace('_', ' ');
        return when.Length > 0 ? $"{when}   {text}" : text;
    }

    StackPanel SecuritySection()
    {
        Grid Row(string title, TextBlock description, TextBlock value, Border? dot = null)
        {
            FrameworkElement control = dot == null ? value : Actions(dot, value);
            return SettingsRow(title, description, control);
        }

        var modelsText = Muted("Checking…");
        var modelsValue = Label("", 13);
        var modelsDot = StatusDot();

        var livenessText = Muted("Every unlock needs several frames of your face, agreement from two anti-spoofing models and natural " +
            "movement such as a blink. A short head turn or blink is asked for only when the evidence is uncertain. " +
            "If the evidence is missing or unclear, face unlock says no and Windows asks for your PIN or password.");
        var livenessValue = Label("", 13);

        var cameraText = Muted("Checking…");
        var cameraValue = Label("", 13);
        var cameraDot = StatusDot();

        var profileText = Muted("Checking…");
        var profileValue = Label("", 13);

        var attemptsText = Muted("Checking…");
        var attemptsValue = Label("", 13);
        var attemptsDot = StatusDot();

        var lastText = Muted("No attempts since the face service started.");

        var dialogsText = Muted("Face unlock fills in your PIN only on the lock screen. It never types into User Account Control " +
            "or other Windows Security prompts unless an administrator turns this on.");
        var dialogsValue = Label("", 13);

        var legacyText = Muted("The sign-in provider from Haze Unlock 1.x. After you rebuild and reinstall the provider, " +
            "set allow_legacy_provider to false in hazepad_config.json.");
        var legacyValue = Label("", 13);

        var history = new StackPanel { Spacing = 4, Padding = new Thickness(0, 4, 0, 8) };
        var historyBox = new Expander
        {
            Header = Label("Recent activity", 14, true), Content = history, IsExpanded = false,
            HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent), BorderThickness = new Thickness(0),
            Margin = new Thickness(-12, 6, -12, 6)
        };

        void Dot(Border dot, Windows.UI.Color color) => dot.Background = new SolidColorBrush(color);

        void ShowOffline()
        {
            foreach (var value in new[] { modelsValue, livenessValue, cameraValue, profileValue, attemptsValue, dialogsValue, legacyValue })
                value.Text = "";
            modelsText.Text = "The face service is not running, so its checks cannot be shown. Face unlock is off until it starts.";
            modelsValue.Text = "Service offline";
            Dot(modelsDot, SecurityGrey);
            cameraText.Text = profileText.Text = attemptsText.Text = "Unknown while the face service is off.";
            Dot(cameraDot, SecurityGrey);
            Dot(attemptsDot, SecurityGrey);
            history.Children.Clear();
        }

        void Show(JsonObject diag)
        {
            // Models: every model must be present and match its recorded checksum, or face unlock stays off.
            var problems = new List<string>();
            int total = 0;
            if (diag["models"] is JsonObject models)
            {
                foreach (var (key, entry) in models)
                {
                    if (key == "manifest") { problems.Add("the model list"); continue; }
                    total++;
                    if (!JsonFlag(Field(entry, "ok"))) problems.Add(SecurityModelNames.GetValueOrDefault(key, key));
                }
            }
            string engineError = JsonText(diag["engine_error"]);
            if (problems.Count == 0 && total > 0 && engineError.Length == 0)
            {
                modelsText.Text = $"All {total} models are present and match their recorded checksums. Nothing is sent online.";
                modelsValue.Text = "Verified";
                Dot(modelsDot, Palette.Accent);
            }
            else
            {
                modelsText.Text = problems.Count > 0
                    ? $"Missing or changed: {string.Join(", ", problems)}. Face unlock stays off until the files are restored."
                    : "The models could not be loaded. Face unlock stays off until this is fixed.";
                modelsValue.Text = "Needs attention";
                Dot(modelsDot, SecurityAmber);
            }

            var settings = diag["settings"] as JsonObject;
            bool challenges = JsonFlag(settings?["challenge_enabled"]);
            livenessValue.Text = challenges ? "Challenges on" : "Challenges off";

            // Camera integrity: a virtual camera is refused; an unverified one needs extra evidence.
            var integrity = Field(diag["camera"], "integrity") as JsonObject;
            string trust = JsonText(integrity?["status"]);
            string name = JsonText(integrity?["name"]);
            switch (trust)
            {
                case "trusted":
                    cameraValue.Text = "Hardware camera";
                    cameraText.Text = (name.Length > 0 ? name + ". " : "") +
                        "Checked as a physical device. This cannot rule out every injection attack.";
                    Dot(cameraDot, Palette.Accent);
                    break;
                case "virtual":
                    cameraValue.Text = "Virtual camera";
                    cameraText.Text = (name.Length > 0 ? name + " is " : "This camera is ") +
                        "a software camera. Face unlock refuses it.";
                    Dot(cameraDot, SecurityAmber);
                    break;
                case "unverified":
                    cameraValue.Text = "Not verified";
                    cameraText.Text = "The camera could not be confirmed as a physical device, so face unlock asks for extra verification.";
                    Dot(cameraDot, SecurityAmber);
                    break;
                default:
                    cameraValue.Text = "Not checked yet";
                    cameraText.Text = "The camera is checked at the start of each face verification.";
                    Dot(cameraDot, SecurityGrey);
                    break;
            }

            // Profile: templates only, encrypted for your Windows account. No photos are kept.
            if (diag["profile"] is JsonObject profile)
            {
                var count = JsonNumber(profile["templates"]);
                string created = JsonText(profile["created"]);
                bool current = profile["model_current"] == null || JsonFlag(profile["model_current"]);
                bool migrated = JsonFlag(profile["migrated"]);
                profileText.Text = $"{count ?? 0:0} face templates" + (created.Length > 0 ? $", set up {created}" : "") +
                    ". Encrypted for your Windows account. No photos are stored." +
                    (!current ? " It was made with older models, so set up your face again."
                     : migrated ? " It was converted from Haze Unlock 1.x, which did not check liveness during setup, so set up your face again." : "");
                profileValue.Text = current && !migrated ? "Current" : "Set up again";
            }
            else
            {
                profileText.Text = "No face is set up yet. Face unlock stays off until you set it up.";
                profileValue.Text = "Not set up";
            }

            // Attempts: failed attempts pause face unlock, and repeated pauses need a Windows sign-in.
            var retry = diag["retry"] as JsonObject;
            var maxFailures = JsonNumber(settings?["max_failures"]);
            string limits = $"After {maxFailures ?? 5:0} unsuccessful attempts face unlock pauses, and each pause is longer. " +
                "After repeated pauses, sign in with your PIN or password to turn it back on.";
            string retryReason = JsonText(retry?["reason"]);
            if (JsonFlag(retry?["allowed"]))
            {
                attemptsValue.Text = "Available";
                attemptsText.Text = limits;
                Dot(attemptsDot, Palette.Accent);
            }
            else if (retryReason == "windows_signin_required")
            {
                attemptsValue.Text = "Windows sign-in required";
                attemptsText.Text = "Too many unsuccessful attempts. Sign in with your PIN or password once to turn face unlock back on.";
                Dot(attemptsDot, SecurityAmber);
            }
            else
            {
                var wait = JsonNumber(retry?["retry_after_s"]);
                attemptsValue.Text = wait == null ? "Paused" : $"Paused for {Math.Ceiling(wait.Value):0} s";
                attemptsText.Text = limits;
                Dot(attemptsDot, SecurityAmber);
            }

            // Last result: what happened, how long it took, and when. Windows confirms sign-in separately.
            if (diag["last_result"] is JsonObject last)
            {
                string state = JsonText(last["state"]);
                string outcome = DescribeOutcome(state, JsonText(last["reason"]));
                var latency = JsonNumber(last["latency_ms"]);
                string when = JsonText(last["time"]);
                lastText.Text = outcome + (latency != null ? $" in {latency:0} ms" : "") + (when.Length > 0 ? $", {when}" : "") + "." +
                    (state == "VERIFIED" ? " Windows decides whether the sign-in succeeds." : "");
            }
            else lastText.Text = "No attempts since the face service started.";

            bool dialogs = JsonFlag(settings?["credential_dialogs_allowed"]);
            dialogsValue.Text = dialogs ? "On" : "Off";

            bool legacyAllowed = JsonFlag(settings?["legacy_provider_allowed"]);
            bool legacySeen = JsonFlag(diag["legacy_provider_seen"]);
            legacyValue.Text = legacyAllowed ? (legacySeen ? "In use" : "Allowed") : "Off";
            if (legacySeen)
                legacyText.Text = "The old sign-in provider is still calling the face service. It cannot check which session asked, " +
                    "so rebuild and reinstall the provider, then set allow_legacy_provider to false in hazepad_config.json.";

            history.Children.Clear();
            if (diag["events"] is JsonArray events && events.Count > 0)
            {
                foreach (var item in events.Reverse().Take(15))
                    history.Children.Add(Muted(DescribeEvent(item), 12));
            }
            else history.Children.Add(Muted("Nothing yet.", 12));
        }

        async Task Refresh()
        {
            var diag = await SendCommand("DIAGNOSTICS", 2500);
            if (diag == null || JsonText(diag["status"]) != "ok") { ShowOffline(); return; }
            try { Show(diag); }
            catch (Exception)
            {
                // A reply from an older or newer service that this page does not understand: say so, show nothing stale.
                ShowOffline();
                modelsText.Text = "The face service replied in a format this app does not recognise. Update both together.";
                modelsValue.Text = "Unknown";
            }
        }

        var refresh = ButtonFor("Refresh", Refresh);
        var accessibility = SettingsRow("Accessibility",
            Muted("If a head turn or blink is hard for you, use your PIN or password instead. Face unlock is a convenience " +
                  "and never replaces your Windows sign-in."),
            Link("Sign-in options", "ms-settings:signinoptions"));

        var section = SettingsSection("SECURITY AND LIVENESS",
            Row("Security models", modelsText, modelsValue, modelsDot),
            Row("Liveness checks", livenessText, livenessValue),
            Row("Camera", cameraText, cameraValue, cameraDot),
            Row("Face profile", profileText, profileValue),
            Row("Attempts", attemptsText, attemptsValue, attemptsDot),
            SettingsRow("Last result", lastText, refresh),
            Row("Credential dialogs", dialogsText, dialogsValue),
            Row("Older sign-in provider", legacyText, legacyValue),
            accessibility,
            historyBox);
        _ = Refresh();
        return section;
    }
}
