using System.Text.RegularExpressions;

namespace Kai.Core;

public sealed class CommandPlanner : IPlanner
{
    private static readonly Regex Copy = new(@"^(?:copy|duplicate)\s+(?<source>.+?)\s+(?:to|into)\s+(?<target>.+)$", RegexOptions.IgnoreCase | RegexOptions.Compiled);
    private static readonly Regex Open = new(@"^(?:open|launch|start|run|go to)\s+(?<target>.+)$", RegexOptions.IgnoreCase | RegexOptions.Compiled);
    private static readonly Regex Window = new(@"^(?<operation>close|minimize|maximize|restore|show)\s+(?:the\s+)?(?<target>.+)$", RegexOptions.IgnoreCase | RegexOptions.Compiled);
    private static readonly Regex Shell = new(@"^(?:run command|execute command)\s+(?<command>.+)$", RegexOptions.IgnoreCase | RegexOptions.Compiled);
    private static readonly Regex Elevated = new(@"^(?:run as administrator|run elevated|elevated command)\s+(?<command>.+)$", RegexOptions.IgnoreCase | RegexOptions.Compiled);

    public Task<KaiAction> PlanAsync(string command, CancellationToken cancellationToken = default)
    {
        command = Regex.Replace(command.Trim(), @"^(?:(?:please|can you|could you|would you)\s+)+", string.Empty, RegexOptions.IgnoreCase);
        command = Regex.Replace(command, "^(open|launch|start)\\s+up\\s+", "$1 ", RegexOptions.IgnoreCase);
        if (command.Equals("help", StringComparison.OrdinalIgnoreCase)
            || command.Equals("what can you do", StringComparison.OrdinalIgnoreCase)
            || command.Equals("list commands", StringComparison.OrdinalIgnoreCase)
            || command.Equals("show commands", StringComparison.OrdinalIgnoreCase))
            return Task.FromResult(new KaiAction(ActionKind.Help, "Show KAI voice commands", RiskLevel.Safe));
        if (command.Equals("status", StringComparison.OrdinalIgnoreCase)
            || command.Equals("what is your status", StringComparison.OrdinalIgnoreCase)
            || command.Equals("are you listening", StringComparison.OrdinalIgnoreCase)
            || command.Equals("are you there", StringComparison.OrdinalIgnoreCase))
            return Task.FromResult(new KaiAction(ActionKind.Status, "Report KAI listening status", RiskLevel.Safe));
        if (command.Equals("show yourself", StringComparison.OrdinalIgnoreCase)
            || command.Equals("show workspace", StringComparison.OrdinalIgnoreCase)
            || command.Equals("show kai", StringComparison.OrdinalIgnoreCase))
            return Task.FromResult(new KaiAction(ActionKind.ShowAssistant, "Show the KAI assistant panel", RiskLevel.Safe));
        var match = Copy.Match(command);
        if (match.Success)
        {
            var source = NormalizePath(match.Groups["source"].Value);
            var target = NormalizePath(match.Groups["target"].Value);
            return Task.FromResult(new KaiAction(ActionKind.CopyFile, $"Copy {source} to {target}", RiskLevel.Confirm, source, target));
        }

        var shellMatch = Shell.Match(command);
        if (shellMatch.Success)
        {
            var payload = shellMatch.Groups["command"].Value.Trim();
            return Task.FromResult(CommandSafety.IsBlocked(payload)
                ? new KaiAction(ActionKind.None, "That system command is blocked for safety.", RiskLevel.Blocked, Payload: payload)
                : new KaiAction(ActionKind.RunShellCommand, $"Run system command: {payload}", RiskLevel.Confirm, Payload: payload));
        }

        var elevatedMatch = Elevated.Match(command);
        if (elevatedMatch.Success)
        {
            var payload = elevatedMatch.Groups["command"].Value.Trim();
            return Task.FromResult(CommandSafety.IsBlocked(payload)
                ? new KaiAction(ActionKind.None, "That elevated command is blocked for safety.", RiskLevel.Blocked, Payload: payload)
                : new KaiAction(ActionKind.RunElevatedCommand, $"Run as administrator: {payload}", RiskLevel.Confirm, Payload: payload));
        }

        var windowMatch = Window.Match(command);
        if (windowMatch.Success)
        {
            var operation = windowMatch.Groups["operation"].Value.ToLowerInvariant();
            var target = windowMatch.Groups["target"].Value.Trim();
            var risk = operation == "close" ? RiskLevel.Confirm : RiskLevel.Safe;
            return Task.FromResult(new KaiAction(ActionKind.ControlWindow, $"{operation} the {target} window", risk, Target: target, Payload: operation));
        }

        if (command.Contains("whatsapp", StringComparison.OrdinalIgnoreCase) && (command.Contains("call", StringComparison.OrdinalIgnoreCase) || command.Contains("dial", StringComparison.OrdinalIgnoreCase)))
            return Task.FromResult(new KaiAction(ActionKind.WhatsAppCall, "Open WhatsApp for the requested call", RiskLevel.Confirm, Target: "whatsapp:", Payload: command));

        if (command.Contains("chatgpt", StringComparison.OrdinalIgnoreCase) && !command.Contains("://", StringComparison.Ordinal))
        {
            var asksToType = command.Contains("type", StringComparison.OrdinalIgnoreCase)
                || command.Contains("write", StringComparison.OrdinalIgnoreCase)
                || command.Contains("prompt", StringComparison.OrdinalIgnoreCase)
                || command.Contains("enter", StringComparison.OrdinalIgnoreCase);
            if (asksToType)
                return Task.FromResult(new KaiAction(ActionKind.TypeInChatGpt, "Place the requested text into ChatGPT without submitting it", RiskLevel.Confirm, Payload: command));
            return Task.FromResult(new KaiAction(ActionKind.OpenChatGpt, "Open ChatGPT in a new browser tab", RiskLevel.Safe, Payload: command));
        }

        if (command.Contains("antigravity", StringComparison.OrdinalIgnoreCase)
            && (command.Contains("send", StringComparison.OrdinalIgnoreCase)
                || command.Contains("prompt", StringComparison.OrdinalIgnoreCase)
                || command.Contains("type", StringComparison.OrdinalIgnoreCase)
                || command.Contains("write", StringComparison.OrdinalIgnoreCase)
                || command.Contains("make", StringComparison.OrdinalIgnoreCase)
                || command.Contains("give", StringComparison.OrdinalIgnoreCase)
                || command.Contains("generate", StringComparison.OrdinalIgnoreCase)))
            return Task.FromResult(new KaiAction(ActionKind.SendToAntigravity, "Send the requested prompt to Antigravity", RiskLevel.Confirm, Payload: command));

        var openMatch = Open.Match(command);
        if (openMatch.Success)
        {
            var target = NormalizeTarget(openMatch.Groups["target"].Value);
            if (Uri.TryCreate(target, UriKind.Absolute, out var uri) && uri.Scheme is "http" or "https")
                return Task.FromResult(new KaiAction(ActionKind.OpenUrl, $"Open {target}", RiskLevel.Safe, Target: target));
            return Task.FromResult(new KaiAction(ActionKind.LaunchApplication, $"Open {target}", RiskLevel.Safe, Target: target));
        }

        if (command.Contains("whatsapp", StringComparison.OrdinalIgnoreCase))
            return Task.FromResult(new KaiAction(ActionKind.LaunchApplication, "Open WhatsApp", RiskLevel.Safe, Target: "whatsapp:"));

        return Task.FromResult(new KaiAction(ActionKind.None, "I do not have a safe, verified action for that command yet.", RiskLevel.Blocked, Payload: command));
    }

    private static string NormalizePath(string value) => value.Trim().Trim('"');
    private static string NormalizeTarget(string value) => value.Trim().Trim('"').TrimEnd('.', '!', '?').Trim();
}
