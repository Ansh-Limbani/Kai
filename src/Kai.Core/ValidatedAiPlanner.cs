using System.Text.Json;
using System.Runtime.Versioning;

namespace Kai.Core;

public static class PlanJsonParser
{
    public static KaiAction Parse(string json, string originalCommand)
    {
        try
        {
            json = ExtractJsonObject(json);
            using var document = JsonDocument.Parse(json);
            var root = document.RootElement;
            var action = root.GetProperty("action").GetString()?.ToLowerInvariant();
            var source = root.TryGetProperty("source", out var s) ? s.GetString() : null;
            var target = root.TryGetProperty("target", out var t) ? t.GetString() : null;
            var payload = root.TryGetProperty("payload", out var p) ? p.GetString() : originalCommand;
            return action switch
            {
                "copy_file" when !string.IsNullOrWhiteSpace(source) && !string.IsNullOrWhiteSpace(target) => new(ActionKind.CopyFile, $"Copy {source} to {target}", RiskLevel.Confirm, source, target, payload),
                "open_url" when Uri.TryCreate(target, UriKind.Absolute, out var uri) && uri.Scheme is "http" or "https" => new(ActionKind.OpenUrl, $"Open {target}", RiskLevel.Safe, Target: target, Payload: payload),
                "launch_application" when !string.IsNullOrWhiteSpace(target) => new(ActionKind.LaunchApplication, $"Open {target}", RiskLevel.Safe, Target: target, Payload: payload),
                "send_to_antigravity" => new(ActionKind.SendToAntigravity, "Send the requested prompt to Antigravity", RiskLevel.Confirm, Payload: payload),
                "open_chatgpt" => new(ActionKind.OpenChatGpt, "Open ChatGPT in a new browser tab", RiskLevel.Safe, Payload: payload),
                "type_in_chatgpt" => new(ActionKind.TypeInChatGpt, "Place the requested text into ChatGPT without submitting it", RiskLevel.Confirm, Payload: payload),
                "control_window" when !string.IsNullOrWhiteSpace(target) && payload is "close" or "minimize" or "maximize" or "restore" or "show" => new(ActionKind.ControlWindow, $"{payload} the {target} window", payload == "close" ? RiskLevel.Confirm : RiskLevel.Safe, Target: target, Payload: payload),
                _ => new(ActionKind.None, "The provider returned an unsupported action, so KAI did not run it.", RiskLevel.Blocked, Payload: originalCommand)
            };
        }
        catch (JsonException) { return new(ActionKind.None, "The provider response was not a valid action plan.", RiskLevel.Blocked, Payload: originalCommand); }
        catch (KeyNotFoundException) { return new(ActionKind.None, "The provider response was incomplete, so KAI did not run it.", RiskLevel.Blocked, Payload: originalCommand); }
    }

    private static string ExtractJsonObject(string response)
    {
        var text = response.Trim();
        if (text.StartsWith("```", StringComparison.Ordinal))
        {
            var firstLine = text.IndexOf('\n');
            if (firstLine >= 0) text = text[(firstLine + 1)..];
            if (text.EndsWith("```", StringComparison.Ordinal)) text = text[..^3];
        }

        var start = text.IndexOf('{');
        var end = text.LastIndexOf('}');
        return start >= 0 && end > start ? text[start..(end + 1)] : text.Trim();
    }
}

[SupportedOSPlatform("windows")]
public sealed class ValidatedAiPlanner : IPlanner
{
    private readonly CommandPlanner _local = new();
    private readonly SettingsStore _settings;
    private readonly Func<string, ProviderSettings, CancellationToken, Task<string>> _complete;

    public ValidatedAiPlanner(ProviderClient client, SettingsStore settings) : this(settings, client.CompleteAsync) { }
    public ValidatedAiPlanner(SettingsStore settings, Func<string, ProviderSettings, CancellationToken, Task<string>> complete) { _settings = settings; _complete = complete; }

    public async Task<KaiAction> PlanAsync(string command, CancellationToken cancellationToken = default)
    {
        var local = await _local.PlanAsync(command, cancellationToken);
        var settings = await _settings.LoadAsync();
        if (local.Kind == ActionKind.SendToAntigravity && !string.IsNullOrWhiteSpace(settings.ApiKey))
        {
            try
            {
                const string promptPolicy = "Create only the final implementation prompt for an IDE agent. Preserve the user's requested product, files, constraints, and acceptance criteria. Do not claim to perform actions. Return plain prompt text with no preamble.";
                var generated = (await _complete($"{promptPolicy}\nUser request: {command}", settings, cancellationToken)).Trim();
                if (generated.Length > 0) return local with { Payload = generated };
            }
            catch
            {
                // Keep the original command as a truthful fallback when the provider is unavailable.
            }
            return local;
        }
        if (local.Kind != ActionKind.None) return local;
        if (string.IsNullOrWhiteSpace(settings.ApiKey)) return local;
        const string policy = "Return JSON only with action one of: copy_file, open_url, launch_application, send_to_antigravity, open_chatgpt, type_in_chatgpt, control_window, none. Fields: source, target, payload. Never invent a path. Never delete, overwrite, send messages, or upload data.";
        var response = await _complete($"{policy}\nUser command: {command}", settings, cancellationToken);
        return PlanJsonParser.Parse(response, command);
    }
}
