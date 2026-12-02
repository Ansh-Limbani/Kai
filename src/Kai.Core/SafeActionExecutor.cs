using System.Diagnostics;
using System.ComponentModel;

namespace Kai.Core;

public sealed class SafeActionExecutor : IActionExecutor
{
    private readonly IExternalWorkflowAdapter? _externalAdapter;
    private readonly Func<string, string?, bool> _processStarter;

    public SafeActionExecutor(IExternalWorkflowAdapter? externalAdapter = null, Func<string, string?, bool>? processStarter = null)
    {
        _externalAdapter = externalAdapter;
        _processStarter = processStarter ?? TryStartProcess;
    }

    public PermissionProfile Permissions { get; private set; } = new();
    public void UpdatePermissions(PermissionProfile permissions) => Permissions = permissions;

    public async Task<ActionResult> ExecuteAsync(KaiAction action, CancellationToken cancellationToken = default)
    {
        if (action.Risk == RiskLevel.Blocked) return new(false, action.Description);
        var denial = PermissionGate.DenialReason(action, Permissions);
        if (denial is not null) return new(false, denial);
        try
        {
            switch (action.Kind)
            {
                case ActionKind.Help:
                    return new(true, "You can ask me to open apps or URLs, copy files, control windows, run confirmed system commands, create Antigravity prompts, type into ChatGPT, or prepare a WhatsApp call. You can also ask for status, say show yourself, or say cancel.");
                case ActionKind.Status:
                    return new(true, "KAI is running in the background and ready for Hey Kai.");
                case ActionKind.ShowAssistant:
                    return new(true, "KAI is ready. Showing the assistant panel.");
                case ActionKind.CopyFile:
                    if (string.IsNullOrWhiteSpace(action.Source) || string.IsNullOrWhiteSpace(action.Target)) return new(false, "Source and destination are required.");
                    if (!File.Exists(action.Source)) return new(false, "The source file does not exist.", action.Source);
                    var destination = Directory.Exists(action.Target) ? Path.Combine(action.Target, Path.GetFileName(action.Source)) : action.Target;
                    if (string.Equals(Path.GetFullPath(action.Source), Path.GetFullPath(destination), StringComparison.OrdinalIgnoreCase)) return new(false, "Source and destination are the same file.");
                    var parent = Path.GetDirectoryName(destination);
                    if (!string.IsNullOrWhiteSpace(parent)) Directory.CreateDirectory(parent);
                    File.Copy(action.Source, destination, overwrite: false);
                    return new(true, "File copied successfully.", destination);
                case ActionKind.OpenUrl:
                    return _processStarter(action.Target!, null)
                        ? new(true, "Opened the URL.")
                        : new(false, "Windows could not open that URL.");
                case ActionKind.LaunchApplication:
                    return LaunchApplication(action.Target!)
                        ? new(true, "Launched the application.")
                        : new(false, $"I couldn't find an installed application named {action.Target}.");
                case ActionKind.OpenChatGpt:
                    return _processStarter("https://chatgpt.com/", null)
                        ? new(true, "Opened ChatGPT. Typing and submission require an explicit browser integration.")
                        : new(false, "Windows could not open ChatGPT.");
                case ActionKind.SendToAntigravity:
                    return _externalAdapter is null
                        ? LaunchApplication("antigravity")
                            ? new(false, "Antigravity was opened, but no prompt was sent because an editor adapter is not configured yet.")
                            : new(false, "I couldn't find Antigravity in the installed applications.")
                        : await _externalAdapter.SendToAntigravityAsync(action, cancellationToken);
                case ActionKind.TypeInChatGpt:
                    return _externalAdapter is null
                        ? new(false, "ChatGPT typing is not configured, so no text was entered.")
                        : await _externalAdapter.TypeInChatGptAsync(action, cancellationToken);
                case ActionKind.WhatsAppCall:
                    return _externalAdapter is null
                        ? LaunchApplication("whatsapp")
                            ? new(false, "WhatsApp was opened. Automatic contact calling is not enabled, so no call was placed.")
                            : new(false, "I couldn't find WhatsApp in the installed applications.")
                        : await _externalAdapter.CallWhatsAppContactAsync(action, cancellationToken);
                case ActionKind.ControlWindow:
                    return WindowController.Execute(action.Target ?? string.Empty, action.Payload ?? string.Empty);
                case ActionKind.RunShellCommand:
                    return await RunShellCommandAsync(action.Payload ?? string.Empty, cancellationToken);
                case ActionKind.RunElevatedCommand:
                    return RunElevatedCommand(action.Payload ?? string.Empty);
                default: return new(false, action.Description);
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidOperationException or Win32Exception or ArgumentException)
        { return new(false, "The action could not be completed.", ex.Message); }
    }

    private bool LaunchApplication(string target)
    {
        target = target.Trim().Trim('"');
        if (target.StartsWith("the ", StringComparison.OrdinalIgnoreCase)) target = target[4..].Trim();
        if (target.EndsWith(" app", StringComparison.OrdinalIgnoreCase)) target = target[..^4].TrimEnd();
        if (target.Equals("whatsapp", StringComparison.OrdinalIgnoreCase)) target = "whatsapp:";
        if (target.Equals("chatgpt", StringComparison.OrdinalIgnoreCase)) target = "https://chatgpt.com/";
        if (target.Equals("calculator", StringComparison.OrdinalIgnoreCase)) target = "calculator:";
        if (target.Equals("antigravity", StringComparison.OrdinalIgnoreCase))
        {
            return _processStarter("explorer.exe", "shell:AppsFolder\\Google.AntigravityIDE");
        }
        try
        {
            if (Uri.TryCreate(target, UriKind.Absolute, out var uri) && uri.Scheme is "http" or "https" or "whatsapp")
            {
                if (_processStarter(target, null)) return true;
                var appId = WindowsAppResolver.FindKnownAppUserModelId(target);
                appId ??= WindowsAppResolver.FindInstalledAppUserModelId(target);
                return appId is not null && _processStarter("explorer.exe", $"shell:AppsFolder\\{appId}");
            }
            if (File.Exists(target) || Directory.Exists(target)) return _processStarter(target, null);
            var shortcut = WindowsAppResolver.FindStartMenuShortcut(target);
            if (shortcut is not null && _processStarter(shortcut, null)) return true;
            if (_processStarter(target, null)) return true;
            var knownAppId = WindowsAppResolver.FindKnownAppUserModelId(target);
            knownAppId ??= WindowsAppResolver.FindInstalledAppUserModelId(target);
            return knownAppId is not null && _processStarter("explorer.exe", $"shell:AppsFolder\\{knownAppId}");
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or FileNotFoundException) { return false; }
    }

    private static bool TryStartProcess(string fileName, string? arguments = null)
    {
        try { return Process.Start(new ProcessStartInfo(fileName, arguments ?? "") { UseShellExecute = true }) is not null; }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or FileNotFoundException) { return false; }
    }

    private static async Task<ActionResult> RunShellCommandAsync(string command, CancellationToken cancellationToken)
    {
        if (CommandSafety.IsBlocked(command)) return new(false, "That system command is blocked for safety.");
        using var process = new Process { StartInfo = new ProcessStartInfo("cmd.exe", $"/d /c {command}") { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true } };
        process.Start();
        var outputTask = process.StandardOutput.ReadToEndAsync(cancellationToken);
        var errorTask = process.StandardError.ReadToEndAsync(cancellationToken);
        await process.WaitForExitAsync(cancellationToken);
        var output = (await outputTask).Trim();
        var error = (await errorTask).Trim();
        var detail = string.IsNullOrWhiteSpace(output) ? error : output;
        if (detail.Length > 1200) detail = detail[..1200] + "…";
        return process.ExitCode == 0 ? new(true, "Command completed.", detail) : new(false, "Command failed.", detail);
    }

    private static ActionResult RunElevatedCommand(string command)
    {
        if (CommandSafety.IsBlocked(command)) return new(false, "That elevated command is blocked for safety.");
        try
        {
            Process.Start(new ProcessStartInfo("cmd.exe", $"/d /c {command}") { UseShellExecute = true, Verb = "runas" });
            return new(true, "Windows UAC was requested. Complete or cancel the Windows prompt yourself.");
        }
        catch (Win32Exception ex) when (ex.NativeErrorCode == 1223) { return new(false, "The Windows elevation prompt was cancelled."); }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException) { return new(false, "Windows could not start the elevated command.", ex.Message); }
    }
}
