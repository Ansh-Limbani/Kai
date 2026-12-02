namespace Kai.Core;

public static class PermissionGate
{
    public static string? DenialReason(KaiAction action, PermissionProfile permissions)
    {
        return action.Kind switch
        {
            ActionKind.CopyFile when !permissions.AllowFileOperations => "File operations are disabled in KAI permissions.",
            ActionKind.LaunchApplication or ActionKind.ControlWindow when !permissions.AllowApplicationLaunch => "Application and window control is disabled in KAI permissions.",
            ActionKind.OpenUrl or ActionKind.OpenChatGpt when !permissions.AllowBrowserOpen => "Browser actions are disabled in KAI permissions.",
            ActionKind.SendToAntigravity or ActionKind.TypeInChatGpt when !permissions.AllowExternalActions => "External integrations are disabled in KAI permissions.",
            ActionKind.WhatsAppCall when !permissions.AllowExternalActions => "External integrations are disabled in KAI permissions.",
            ActionKind.RunShellCommand when !permissions.AllowShellCommands => "System command execution is disabled in KAI permissions.",
            ActionKind.RunElevatedCommand when !permissions.AllowElevatedOperations => "Elevated operations are disabled in KAI permissions.",
            _ => null
        };
    }
}
