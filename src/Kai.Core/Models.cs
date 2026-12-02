namespace Kai.Core;

public enum ActionKind { None, Help, Status, ShowAssistant, CopyFile, LaunchApplication, OpenUrl, SendToAntigravity, OpenChatGpt, TypeInChatGpt, WhatsAppCall, ControlWindow, RunShellCommand, RunElevatedCommand }
public enum RiskLevel { Safe, Confirm, Blocked }

public sealed record KaiAction(ActionKind Kind, string Description, RiskLevel Risk, string? Source = null, string? Target = null, string? Payload = null);
public sealed record ActionResult(bool Succeeded, string Message, string? Detail = null);
public sealed record ProviderSettings(string Provider, string Model, string ApiKey);
public sealed record PermissionProfile(
    bool AllowApplicationLaunch = true,
    bool AllowFileOperations = true,
    bool AllowBrowserOpen = true,
    bool AllowExternalActions = false,
    bool AllowShellCommands = false,
    bool AllowElevatedOperations = false);
public sealed record KaiSettings(ProviderSettings Provider, PermissionProfile Permissions);
public sealed record TaskRecord(DateTimeOffset Time, string Command, string Outcome, bool Succeeded);

public interface IActionExecutor
{
    Task<ActionResult> ExecuteAsync(KaiAction action, CancellationToken cancellationToken = default);
}

public interface IExternalWorkflowAdapter
{
    Task<ActionResult> SendToAntigravityAsync(KaiAction action, CancellationToken cancellationToken = default);
    Task<ActionResult> TypeInChatGptAsync(KaiAction action, CancellationToken cancellationToken = default);
    Task<ActionResult> CallWhatsAppContactAsync(KaiAction action, CancellationToken cancellationToken = default);
}

public interface IPlanner
{
    Task<KaiAction> PlanAsync(string command, CancellationToken cancellationToken = default);
}
